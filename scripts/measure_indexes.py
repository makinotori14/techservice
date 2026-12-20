import argparse
import json
import statistics
import sys
import time
from calendar import monthrange
from datetime import date
from pathlib import Path

from psycopg import sql
from psycopg.rows import dict_row

if __package__:
    from .db import ROOT, admin_connection
else:
    from db import ROOT, admin_connection
    sys.path.insert(0, str(ROOT))

from backend.db import pagination_queries
from backend.reports import WORKLOAD_ORDER
from backend.reports_sql import WORKLOAD_PERIOD
from backend.requests import QUEUE_SQL, REPAIRS_SQL, request_order
from backend.schemas import Period, RequestFilters

INDEXES = (
    "idx_requests_active_created_at",
    "idx_repair_works_request_id",
    "idx_request_participants_employee_id",
)
INDEX_MIGRATION = ROOT / "sql" / "updates" / "analytics_indexes.sql"
COUNTED_TABLES = ("repair_requests", "repair_works", "request_participants",
                  "repair_results", "equipment", "employees", "departments",
                  "rooms", "equipment_types", "fault_categories",
                  "request_status_history", "audit_log", "auth_sessions")
RUNS = 5
WRITE_ROWS = 8000
PAGE = 20

SQL_DIR = ROOT / "sql" / "benchmarks"
INSERT_WORKS = (SQL_DIR / "insert_works.sql").read_text(encoding="utf-8")
TOP_TECHNICIAN = (SQL_DIR / "top_technician.sql").read_text(encoding="utf-8")
BUSIEST_MONTH = (SQL_DIR / "busiest_month.sql").read_text(encoding="utf-8")


def drop_indexes(conn):
    for name in INDEXES:
        conn.execute(sql.SQL("DROP INDEX public.{}").format(sql.Identifier(name)))


def table_counts(conn):
    return {
        table: conn.execute(
            sql.SQL("SELECT count(*) AS total FROM {}").format(sql.Identifier("public", table))
        ).fetchone()["total"]
        for table in COUNTED_TABLES
    }


def read_result(conn, queries):
    return {name: conn.execute(statement, params).fetchall() for name, (statement, params) in queries.items()}


def explain(conn, queries):
    times = {"count": [], "page": [], "total": []}
    plans = {}
    for _ in range(RUNS):
        total = 0
        for name, (statement, params) in queries.items():
            plan = conn.execute(
                sql.SQL("EXPLAIN (ANALYZE, BUFFERS, TIMING OFF, FORMAT JSON) {}").format(statement),
                params,
            ).fetchone()["QUERY PLAN"][0]
            times[name].append(plan["Execution Time"])
            total += plan["Execution Time"]
            plans[name] = plan
        times["total"].append(total)
    return {
        "time_ms": statistics.median(times["total"]),
        "count_time_ms": statistics.median(times["count"]),
        "page_time_ms": statistics.median(times["page"]),
        "plans": plans,
    }


def bulk_write(conn):
    times = []
    for _ in range(RUNS):
        with conn.transaction(force_rollback=True):
            started = time.perf_counter()
            inserted = conn.execute(INSERT_WORKS, (WRITE_ROWS // 2,))
            times.append((time.perf_counter() - started) * 1000.0)
            if inserted.rowcount != WRITE_ROWS:
                raise RuntimeError(f"Ожидалось {WRITE_ROWS} тестовых вставок, получено {inserted.rowcount}")
    return statistics.median(times)


def build_cases(conn):
    top_technician = conn.execute(TOP_TECHNICIAN).fetchone()
    bounds = conn.execute(
        "SELECT min(created_at)::date AS first_day, max(created_at)::date AS last_day FROM repair_requests"
    ).fetchone()
    busiest = conn.execute(BUSIEST_MONTH).fetchone()
    if not top_technician or not busiest:
        raise RuntimeError("Для замеров нужен подготовленный набор заявок с назначенными техниками.")
    first_day = busiest["month_start"]
    full_period = {"date_from": bounds["first_day"], "date_to": bounds["last_day"]}
    month_period = {"date_from": first_day, "date_to": first_day.replace(day=monthrange(first_day.year, first_day.month)[1])}

    filters = RequestFilters(page_size=PAGE)
    month = Period(**month_period, page_size=PAGE)
    full = Period(**full_period, page_size=PAGE)
    cases = [
        {
            "key": "Q1", "title": "Очередь диспетчера", "endpoint": "GET /dispatch/queue",
            "queries": pagination_queries(QUEUE_SQL, filters.model_dump(), filters, request_order(filters)),
        },
        {
            "key": "Q5 (месяц)", "title": f"Трудозатраты за {first_day:%Y-%m}",
            "endpoint": "GET /reports/workload",
            "queries": pagination_queries(WORKLOAD_PERIOD, month.model_dump(), month, WORKLOAD_ORDER),
        },
        {
            "key": "Q5 (весь период)", "title": f"Трудозатраты за {bounds['first_day']}..{bounds['last_day']}",
            "endpoint": "GET /reports/workload",
            "queries": pagination_queries(WORKLOAD_PERIOD, full.model_dump(), full, WORKLOAD_ORDER),
        },
        {
            "key": "Q2+", "title": f"Мои ремонты: {top_technician['full_name']}",
            "endpoint": "GET /repairs",
            "queries": pagination_queries(
                REPAIRS_SQL, dict(filters.model_dump(), employee_id=top_technician["employee_id"]),
                filters, request_order(filters),
            ),
        },
    ]
    return cases


def build_report(version, cases, write_before, write_after, index_sizes, counts):
    volume = ", ".join(f"{table}: {count}" for table, count in counts.items())
    lines = [f"""# Замеры индексов на текущих SQL-запросах backend

{date.today():%d.%m.%Y} · {version}

Объём данных: {volume}.

## Методика

- SQL очереди и ремонтов импортируется из `backend/requests.py`, отчёта трудозатрат — из `backend/reports_sql.py`.
- COUNT и страница формируются общей с API функцией `backend.db.pagination_queries`; размер страницы — {PAGE}, номер — 1, сортировка соответствует параметрам маршрута по умолчанию.
- Измеряется SQL-часть списка: COUNT и получение страницы. Авторизация, HTTP, передача строк и сериализация ответа в эти значения не входят.
- Для каждой фазы сначала выполняются контрольные COUNT и выборка страницы. Полные результаты этих запросов до и после индексов сравниваются.
- EXPLAIN (ANALYZE, BUFFERS, TIMING OFF, FORMAT JSON): {RUNS} последовательных пар COUNT + страница. Итог — медиана суммы Execution Time внутри каждой пары; отдельно приведены медианы частей.
- Все чтения выполняются в одном снимке REPEATABLE READ до тестовых вставок, часовой пояс — UTC. Автоматическая подготовка запросов psycopg отключена.
- В фазе «до» временно удаляются три исследуемых индекса; остальные индексы и ограничения сохраняются. Удаление откатывается перед фазой «после».
- Стоимость INSERT измеряется отдельно, без времени COMMIT и отката. Каждая проба из {WRITE_ROWS} работ откатывается. Количество строк таблиц сверяется после чтения и после пробных записей.
- Ниже сохранены планы последних прогонов. Стенд должен быть отдельной БД с большим набором; подключение — административное.

## Сводка (медиана, мс)

| Запрос | До | После | Ускорение |
|---|---:|---:|---:|"""]
    for case in cases:
        t_before = case["before"]["time_ms"]
        t_after = case["after"]["time_ms"]
        speedup = t_before / t_after if t_after else 0.0
        lines.append(f"| {case['key']} | {t_before:.2f} | {t_after:.2f} | ×{speedup:.1f} |")
    lines += ["""
## COUNT и страница (медиана, мс)

| Запрос | COUNT до | COUNT после | Страница до | Страница после | Строк всего / на странице |
|---|---:|---:|---:|---:|---:|"""]
    for case in cases:
        before, after = case["before"], case["after"]
        lines.append(
            f"| {case['key']} | {before['count_time_ms']:.2f} | {after['count_time_ms']:.2f} | "
            f"{before['page_time_ms']:.2f} | {after['page_time_ms']:.2f} | "
            f"{case['total']} / {case['page_rows']} |"
        )
    overhead = (write_after / write_before - 1.0) * 100.0 if write_before else 0.0
    lines += [f"""
Стоимость записи (INSERT {WRITE_ROWS} строк repair_works): до {write_before:.1f} мс,
после {write_after:.1f} мс (накладные расходы индексов {overhead:+.1f}%).

## Объём индексов

| Индекс | Размер |
|---|---:|"""]
    lines += [f"| {name} | {size} |" for name, size in index_sizes]
    lines += ["", "## SQL и параметры", ""]
    for case in cases:
        lines += [f"### {case['key']}: {case['endpoint']} — {case['title']}", ""]
        for name, (statement, params) in case["queries"].items():
            lines += [f"#### {name}", "", "```sql", statement.as_string(), "```", "",
                      "```json", json.dumps(params, ensure_ascii=False, default=str, indent=2), "```", ""]
    for heading, phase in (("Планы до индексов", "before"), ("Планы после индексов", "after")):
        lines += [f"## {heading}", ""]
        for case in cases:
            lines += [f"### {case['key']}: {case['title']}", ""]
            for name, plan in case[phase]["plans"].items():
                lines += [f"#### {name}", "", "```json",
                          json.dumps(plan, ensure_ascii=False, indent=2), "```", ""]
    return "\n".join(lines).rstrip() + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default=str(ROOT / "docs" / "index_measurements.md"))
    args = parser.parse_args(argv)

    with admin_connection(row_factory=dict_row) as conn:
        conn.prepare_threshold = None
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        conn.execute("SET LOCAL TIME ZONE 'UTC'")
        counts = table_counts(conn)
        cases = build_cases(conn)
        conn.execute(INDEX_MIGRATION.read_text(encoding="utf-8-sig"))
        for table in ("repair_requests", "repair_works", "request_participants"):
            conn.execute(sql.SQL("ANALYZE {}").format(sql.Identifier(table)))
        index_sizes = [
            (name, conn.execute(
                "SELECT pg_size_pretty(pg_relation_size(%s::regclass)) AS size", (name,)
            ).fetchone()["size"])
            for name in INDEXES
        ]

        with conn.transaction(force_rollback=True):
            drop_indexes(conn)
            for case in cases:
                case["result"] = read_result(conn, case["queries"])
                case["total"] = case["result"]["count"][0]["total"]
                case["page_rows"] = len(case["result"]["page"])
                case["before"] = explain(conn, case["queries"])
        for case in cases:
            if read_result(conn, case["queries"]) != case.pop("result"):
                raise RuntimeError(f"{case['key']}: результаты COUNT или страницы изменились после создания индексов.")
            case["after"] = explain(conn, case["queries"])
        if table_counts(conn) != counts:
            raise RuntimeError("После фазы чтения изменилось количество строк таблиц.")

        with conn.transaction(force_rollback=True):
            drop_indexes(conn)
            write_before = bulk_write(conn)
        write_after = bulk_write(conn)
        if table_counts(conn) != counts:
            raise RuntimeError("Пробные вставки не были полностью отменены.")
        version = conn.execute("SELECT version()").fetchone()["version"]
        report_text = build_report(version, cases, write_before, write_after, index_sizes, counts)

    Path(args.output).write_text(report_text, encoding="utf-8")
    print(f"Результаты сохранены: {args.output}")
    print(report_text.split("## Планы до индексов")[0])


if __name__ == "__main__":
    main()
