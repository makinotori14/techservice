"""Замер Q1, Q5 и выборки участий сотрудника до и после индексов.

Скрипт воспроизводит ровно те запросы, которые приложение отправляет в БД:
Q1 - очередь диспетчера (app/db.py REQUEST_DETAILS + фильтры + SQL-пагинация),
Q5 - трудозатраты периода (app/reports_sql.py WORKLOAD_PERIOD, узкий месяц и
весь период), участия сотрудника - «Мои заявки» (db.get_employee_requests,
страница LIMIT 20). Каждая выборка выполняется пять раз командой
EXPLAIN (ANALYZE, BUFFERS, TIMING OFF, SUMMARY ON), берётся медиана времени.

Фазы: без индексов (индексы удаляются, если созданы) и с индексами из
sql/updates/analytics_indexes.sql. Дополнительно измеряется стоимость записи
(один INSERT на 8 000 строк repair_works, затем удаление тех же строк) и
объём индексов. Результаты и условия замера сохраняются в
docs/index_measurements.md.

Запуск - по большой выборке (scripts/big.py --requests 100000) от имени
администратора БД; планы определяются данными и схемой, поэтому совпадают
с планами роли приложения. Повторный запуск безопасен: индексы в конце
остаются созданными, временные строки удаляются.

    python scripts/measure_indexes.py [--output docs/index_measurements.md]
"""

import argparse
import re
import statistics
import sys
import time
from datetime import date
from pathlib import Path
from uuid import uuid4

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.db import REQUEST_DETAILS  # noqa: E402
from app.reports_sql import WORKLOAD_PERIOD  # noqa: E402

import os  # noqa: E402

INDEXES = (
    ("idx_requests_active_created_at",
     "CREATE INDEX IF NOT EXISTS idx_requests_active_created_at ON repair_requests (created_at DESC)"
     " WHERE status IN ('NEW', 'ASSIGNED', 'IN_PROGRESS')"),
    ("idx_repair_works_request_id",
     "CREATE INDEX IF NOT EXISTS idx_repair_works_request_id ON repair_works (request_id)"),
    ("idx_request_participants_employee_id",
     "CREATE INDEX IF NOT EXISTS idx_request_participants_employee_id ON request_participants (employee_id)"),
)
COUNTED_TABLES = ("repair_requests", "repair_works", "request_participants",
                  "request_status_history", "audit_log")
RUNS = 5
WRITE_ROWS = 8000
PAGE = 20

QUEUE_PAGE = """
    SELECT * FROM (
        """ + REQUEST_DETAILS + """
        WHERE r.status IN ('NEW', 'ASSIGNED', 'IN_PROGRESS')
          AND (%(status)s::text IS NULL OR r.status = %(status)s)
          AND (%(priority)s::text IS NULL OR r.priority = %(priority)s)
          AND strpos(lower(e.inventory_number), lower(%(inventory)s)) > 0
    ) AS filtered
    ORDER BY created_at DESC, request_id DESC
    LIMIT %(limit)s OFFSET %(offset)s
"""
PARTICIPATIONS_PAGE = """
    SELECT * FROM (
        """ + REQUEST_DETAILS + """
        WHERE EXISTS (
            SELECT 1 FROM request_participants p
            WHERE p.request_id = r.request_id AND p.employee_id = %(employee_id)s
              AND p.role_in_request = %(role)s
        )
          AND (%(status)s::text IS NULL OR r.status = %(status)s)
          AND (%(date_from)s::date IS NULL OR r.created_at >= %(date_from)s::date)
          AND (%(date_to)s::date IS NULL OR r.created_at < %(date_to)s::date + 1)
    ) AS filtered
    ORDER BY created_at DESC, request_id DESC
    LIMIT %(limit)s OFFSET %(offset)s
"""


def admin_connection():
    load_dotenv(ROOT / ".env")
    return psycopg.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=int(os.environ["POSTGRES_PORT"]),
        dbname=os.environ["POSTGRES_DB"],
        user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        connect_timeout=5,
        row_factory=dict_row,
    )


def explain(conn, statement, params):
    """Медиана Execution Time по RUNS прогонам и текст последнего плана."""
    times, plan_text = [], ""
    for _ in range(RUNS):
        rows = conn.execute(
            "EXPLAIN (ANALYZE, BUFFERS, TIMING OFF, SUMMARY ON, FORMAT TEXT) " + statement,
            params,
        ).fetchall()
        plan_text = "\n".join(row["QUERY PLAN"] for row in rows)
        times.append(float(re.search(r"Execution Time: ([\d.]+) ms", plan_text).group(1)))
    return statistics.median(times), plan_text


def bulk_write(conn, marker):
    """Вставка WRITE_ROWS работ одним оператором; время в мс с фиксацией."""
    started = time.perf_counter()
    conn.execute(
        """
        INSERT INTO repair_works (request_id, work_kind, description, duration_minutes, recorded_at)
        SELECT r.request_id,
               (ARRAY['DIAGNOSTICS', 'REPAIR', 'TEST'])[1 + g %% 3],
               %(marker)s, 15, r.created_at + interval '1 hour'
        FROM (SELECT request_id, created_at FROM repair_requests ORDER BY request_id LIMIT 4000) r
        CROSS JOIN generate_series(1, 2) g
        """,
        {"marker": marker},
    )
    conn.commit()
    return (time.perf_counter() - started) * 1000.0


def build_cases(conn):
    top_technician = conn.execute(
        """
        SELECT p.employee_id, e.full_name
        FROM request_participants p
        JOIN employees e ON e.employee_id = p.employee_id
        WHERE p.role_in_request = 'TECHNICIAN'
        GROUP BY p.employee_id, e.full_name
        ORDER BY count(*) DESC, p.employee_id
        LIMIT 1
        """
    ).fetchone()
    bounds = conn.execute(
        "SELECT min(created_at)::date AS first_day, max(created_at)::date AS last_day FROM repair_requests"
    ).fetchone()
    busiest = conn.execute(
        """
        SELECT date_trunc('month', created_at)::date AS month_start, count(*) AS cnt
        FROM repair_requests GROUP BY 1 ORDER BY cnt DESC LIMIT 1
        """
    ).fetchone()
    first_day = busiest["month_start"]
    next_month_first = date(first_day.year + (first_day.month == 12), first_day.month % 12 + 1, 1)
    month_last_day = date.fromordinal(next_month_first.toordinal() - 1)
    full_period = {"date_from": bounds["first_day"], "date_to": bounds["last_day"]}
    month_period = {"date_from": first_day, "date_to": month_last_day}
    top_name = top_technician["full_name"]

    return [
        ("Q1", "Очередь диспетчера, первая страница (JOIN, фильтры, ORDER BY, LIMIT 20)",
         QUEUE_PAGE,
         {"status": None, "priority": None, "inventory": "", "limit": PAGE, "offset": 0}),
        ("Q5", f"Трудозатраты за самый загруженный месяц {first_day} (VIEW v_request_workload)",
         WORKLOAD_PERIOD, dict(month_period)),
        ("Q5", f"Трудозатраты за весь период набора {bounds['first_day']}..{bounds['last_day']} (VIEW v_request_workload)",
         WORKLOAD_PERIOD, dict(full_period)),
        ("Q2+", f"Выборка участий сотрудника «{top_name}», первая страница (EXISTS, ORDER BY, LIMIT 20)",
         PARTICIPATIONS_PAGE,
         {"employee_id": top_technician["employee_id"], "role": "TECHNICIAN", "status": None,
          "date_from": None, "date_to": None, "limit": PAGE, "offset": 0}),
    ], full_period


def build_report(conn, cases, before, after, write_before, write_after, index_sizes):
    version = conn.execute("SELECT version()").fetchone()["version"]
    counts = {
        table: conn.execute(f"SELECT count(*) AS total FROM {table}").fetchone()["total"]
        for table in COUNTED_TABLES
    }
    volume = ", ".join(f"{table} {counts[table]:,}".replace(",", " ") for table in COUNTED_TABLES)
    lines = [
        "# Замер Q1, Q5 и выборки участий сотрудника до и после индексов",
        "",
        "## Условия замера",
        "",
        f"- Запуск: {date.today():%d.%m.%Y}; {version}",
        "- Соединение: администратор БД; планы определяются данными и схемой, поэтому совпадают с ролью приложения",
        f"- Объём данных: {volume}",
        f"- Метод: EXPLAIN (ANALYZE, BUFFERS, TIMING OFF, SUMMARY ON), {RUNS} прогонов, медиана Execution Time",
        "- Запросы совпадают с текстами приложения: app/db.py (REQUEST_DETAILS + SQL-пагинация), app/reports_sql.py (WORKLOAD_PERIOD)",
        "- Фазы: «до» - без индексов (скрипт удаляет их перед замером), «после» - индексы из sql/updates/analytics_indexes.sql",
        f"- Стоимость записи: один оператор INSERT на {WRITE_ROWS} строк repair_works (затем те же строки удаляются и таблица вакуумируется)",
        "",
        "## Сводка (медиана, мс)",
        "",
        "| Запрос | До | После | Ускорение |",
        "|---|---:|---:|---:|",
    ]
    for (key, title, _, _), (t_before, _), (t_after, _) in zip(cases, before, after):
        speedup = t_before / t_after if t_after else 0.0
        lines.append(f"| {key} | {t_before:.2f} | {t_after:.2f} | ×{speedup:.1f} |")
    overhead = (write_after / write_before - 1.0) * 100.0 if write_before else 0.0
    lines += [
        "",
        f"Стоимость записи (INSERT {WRITE_ROWS} строк repair_works): "
        f"до {write_before:.1f} мс, после {write_after:.1f} мс "
        f"(накладные расходы индексов {overhead:+.1f}%).",
        "",
        "## Объём индексов после создания",
        "",
        "| Индекс | Размер |",
        "|---|---:|",
    ]
    lines += [f"| {name} | {size} |" for name, size in index_sizes]
    lines.append("")
    for heading, results in (("Планы до индексов", before), ("Планы после индексов", after)):
        lines += [f"## {heading}", ""]
        for (key, title, _, _), (_, plan) in zip(cases, results):
            lines += [f"### {key}: {title}", "", "```", plan, "```", ""]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", default=str(ROOT / "docs" / "index_measurements.md"))
    args = parser.parse_args()

    conn = admin_connection()
    try:
        conn.execute("SET TIME ZONE 'UTC'")
        total = conn.execute("SELECT count(*) AS total FROM repair_requests").fetchone()["total"]
        if total < 10000:
            raise SystemExit(
                f"В repair_requests только {total} строк - замер не показательен. "
                "Загрузите большой набор: python scripts/big.py --requests 100000"
            )
        cases, _ = build_cases(conn)
        conn.execute("ANALYZE repair_requests")
        conn.execute("ANALYZE repair_works")
        conn.execute("ANALYZE request_participants")
        conn.commit()

        # Фаза «до»: индексов нет
        for name, _ in INDEXES:
            conn.execute(f"DROP INDEX IF EXISTS {name}")
        conn.commit()
        before = [explain(conn, statement, params) for _, _, statement, params in cases]
        write_before = bulk_write(conn, marker := f"Замер стоимости записи {uuid4().hex}")

        # Фаза «после»: индексы из sql/updates/analytics_indexes.sql
        for _, create in INDEXES:
            conn.execute(create)
        conn.commit()
        after = [explain(conn, statement, params) for _, _, statement, params in cases]
        write_after = bulk_write(conn, marker)

        # Очистка временных строк и точный объём индексов
        conn.execute("DELETE FROM repair_works WHERE description = %s", (marker,))
        conn.commit()
        conn.autocommit = True
        conn.execute("VACUUM ANALYZE repair_works")
        index_sizes = [
            (name, conn.execute(
                "SELECT pg_size_pretty(pg_relation_size(%s::regclass)) AS size", (name,)
            ).fetchone()["size"])
            for name, _ in INDEXES
        ]
        report_text = build_report(conn, cases, before, after, write_before, write_after, index_sizes)
    finally:
        conn.close()

    Path(args.output).write_text(report_text, encoding="utf-8")
    print(f"Результаты сохранены: {args.output}")
    print(report_text.split("## Планы до индексов")[0])


if __name__ == "__main__":
    main()
