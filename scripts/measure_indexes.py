"""Замер чтения и записи до/после индексов на отдельной БД с benchmark-набором."""

import argparse
import json
import os
import statistics
import sys
import time
from calendar import monthrange
from datetime import date
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg import sql
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.reports_sql import WORKLOAD_PERIOD  # noqa: E402

INDEXES = (
    "idx_requests_active_created_at",
    "idx_repair_works_request_id",
    "idx_request_participants_employee_id",
)
INDEX_MIGRATION = ROOT / "sql" / "updates" / "analytics_indexes.sql"
COUNTED_TABLES = ("repair_requests", "repair_works", "request_participants",
                  "repair_results", "equipment", "employees", "departments",
                  "rooms", "equipment_types", "fault_categories",
                  "request_status_history", "audit_log")
RUNS = 5
WRITE_ROWS = 8000
PAGE = 20

# SQL прежних замеров сохраняется для сопоставимости результатов.
REQUEST_DETAILS = """
    SELECT r.request_id, r.status, r.priority, r.description, r.created_at,
           e.inventory_number, e.model_name, c.name AS category,
           rm.building, rm.room_number,
           technician.full_name AS technician, result.outcome, result.conclusion
    FROM repair_requests r
    JOIN equipment e ON e.equipment_id = r.equipment_id
    JOIN rooms rm ON rm.room_id = e.room_id
    JOIN fault_categories c ON c.fault_category_id = r.fault_category_id
    LEFT JOIN request_participants assigned
        ON assigned.request_id = r.request_id AND assigned.role_in_request = 'TECHNICIAN'
    LEFT JOIN employees technician ON technician.employee_id = assigned.employee_id
    LEFT JOIN repair_results result ON result.request_id = r.request_id
"""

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
        host=os.getenv("POSTGRES_HOST", "localhost"), port=int(os.getenv("POSTGRES_PORT", "5432")),
        dbname=os.environ["POSTGRES_DB"], user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"], connect_timeout=5, row_factory=dict_row,
    )


def drop_indexes(conn):
    for name in INDEXES:
        conn.execute(sql.SQL("DROP INDEX public.{}").format(sql.Identifier(name)))


def explain(conn, statement, params):
    times = []
    for _ in range(RUNS):
        plan = conn.execute(
            "EXPLAIN (ANALYZE, BUFFERS, TIMING OFF, FORMAT JSON) " + statement,
            params,
        ).fetchone()["QUERY PLAN"][0]
        times.append(plan["Execution Time"])
    return statistics.median(times), plan


def bulk_write(conn):
    times = []
    for _ in range(RUNS):
        with conn.transaction(force_rollback=True):
            started = time.perf_counter()
            inserted = conn.execute(
                """
                INSERT INTO repair_works (request_id, work_kind, description, duration_minutes, recorded_at)
                SELECT r.request_id,
                       (ARRAY['DIAGNOSTICS', 'REPAIR', 'TEST'])[1 + g %% 3],
                       'Замер стоимости записи', 15, r.created_at + interval '1 hour'
                FROM (SELECT request_id, created_at FROM repair_requests ORDER BY request_id LIMIT %s) r
                CROSS JOIN generate_series(1, 2) g
                """,
                (WRITE_ROWS // 2,),
            )
            times.append((time.perf_counter() - started) * 1000.0)
            if inserted.rowcount != WRITE_ROWS:
                raise RuntimeError(f"Ожидалось {WRITE_ROWS} тестовых вставок, получено {inserted.rowcount}")
    return statistics.median(times)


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
        FROM repair_requests GROUP BY 1 ORDER BY cnt DESC, month_start LIMIT 1
        """
    ).fetchone()
    first_day = busiest["month_start"]
    full_period = {"date_from": bounds["first_day"], "date_to": bounds["last_day"]}
    month_period = {"date_from": first_day, "date_to": first_day.replace(day=monthrange(first_day.year, first_day.month)[1])}

    return [
        ("Q1", "Очередь диспетчера",
         QUEUE_PAGE,
         {"status": None, "priority": None, "inventory": "", "limit": PAGE, "offset": 0}),
        ("Q5 (месяц)", f"Трудозатраты за {first_day:%Y-%m}", WORKLOAD_PERIOD, month_period),
        ("Q5 (весь период)", f"Трудозатраты за {bounds['first_day']}..{bounds['last_day']}", WORKLOAD_PERIOD, full_period),
        ("Q2+", f"Мои ремонты: {top_technician['full_name']}",
         PARTICIPATIONS_PAGE,
         {"employee_id": top_technician["employee_id"], "role": "TECHNICIAN", "status": None,
          "date_from": None, "date_to": None, "limit": PAGE, "offset": 0}),
    ]


def build_report(conn, cases, before, after, write_before, write_after, index_sizes, counts):
    version = conn.execute("SELECT version()").fetchone()["version"]
    volume = ", ".join(f"{table}: {count}" for table, count in counts.items())
    lines = [f"""# Замеры индексов

{date.today():%d.%m.%Y} · {version}

Объём данных: {volume}.

EXPLAIN (ANALYZE, BUFFERS, TIMING OFF, FORMAT JSON), {RUNS} прогонов, медиана Execution Time.
Чтение — в REPEATABLE READ до тестовых вставок. Запись — без COMMIT и отката.
Вставки и удаление индексов откатываются. Ниже — планы последних прогонов.

## Сводка (медиана, мс)

| Запрос | До | После | Ускорение |
|---|---:|---:|---:|"""]
    for (key, _, _, _), (t_before, _), (t_after, _) in zip(cases, before, after):
        speedup = t_before / t_after if t_after else 0.0
        lines.append(f"| {key} | {t_before:.2f} | {t_after:.2f} | ×{speedup:.1f} |")
    overhead = (write_after / write_before - 1.0) * 100.0 if write_before else 0.0
    lines += [f"""
Стоимость записи (INSERT {WRITE_ROWS} строк repair_works): до {write_before:.1f} мс,
после {write_after:.1f} мс (накладные расходы индексов {overhead:+.1f}%).

## Объём индексов

| Индекс | Размер |
|---|---:|"""]
    lines += [f"| {name} | {size} |" for name, size in index_sizes]
    lines.append("")
    for heading, results in (("Планы до индексов", before), ("Планы после индексов", after)):
        lines += [f"## {heading}", ""]
        for (key, title, _, _), (_, plan) in zip(cases, results):
            lines += [f"### {key}: {title}", "", "```json", json.dumps(plan, ensure_ascii=False, indent=2), "```", ""]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", default=str(ROOT / "docs" / "index_measurements.md"))
    args = parser.parse_args()

    with admin_connection() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        conn.execute("SET LOCAL TIME ZONE 'UTC'")
        counts = {
            table: conn.execute(f"SELECT count(*) AS total FROM public.{table}").fetchone()["total"]
            for table in COUNTED_TABLES
        }
        cases = build_cases(conn)
        conn.execute(INDEX_MIGRATION.read_text(encoding="utf-8-sig"))
        for table in ("repair_requests", "repair_works", "request_participants"):
            conn.execute(f"ANALYZE {table}")
        index_sizes = [
            (name, conn.execute(
                "SELECT pg_size_pretty(pg_relation_size(%s::regclass)) AS size", (name,)
            ).fetchone()["size"])
            for name in INDEXES
        ]

        with conn.transaction(force_rollback=True):
            drop_indexes(conn)
            before = [explain(conn, statement, params) for _, _, statement, params in cases]
        after = [explain(conn, statement, params) for _, _, statement, params in cases]

        with conn.transaction(force_rollback=True):
            drop_indexes(conn)
            write_before = bulk_write(conn)
        write_after = bulk_write(conn)
        report_text = build_report(conn, cases, before, after, write_before, write_after, index_sizes, counts)

    Path(args.output).write_text(report_text, encoding="utf-8")
    print(f"Результаты сохранены: {args.output}")
    print(report_text.split("## Планы до индексов")[0])


if __name__ == "__main__":
    main()
