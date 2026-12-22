from contextlib import redirect_stdout
from datetime import date
import io
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch

from psycopg import sql

from backend import reports, requests
from backend.schemas import Period, RequestFilters
from scripts import measure_indexes


ROOT = Path(__file__).resolve().parent.parent


class MeasureIndexesTests(unittest.TestCase):
    def cases(self):
        conn = Mock()
        conn.execute.return_value.fetchone.side_effect = [
            {"employee_id": 7, "full_name": "Техник"},
            {"first_day": date(2026, 1, 1), "last_day": date(2026, 12, 31)},
            {"month_start": date(2026, 12, 1), "cnt": 100},
        ]
        return measure_indexes.build_cases(conn)

    def measurement(self, count=1, page=1):
        plan = {"Execution Time": 2, "Plan": {"Node Type": "Seq Scan", "Shared Hit Blocks": 10}}
        return {
            "time_ms": count + page, "count_time_ms": count, "page_time_ms": page,
            "plans": {"count": plan, "page": plan},
        }

    def test_explain_measures_pairs_and_uses_median_of_totals(self):
        conn = Mock()
        durations = [(4, 10), (1, 9), (8, 3), (2, 4), (6, 8)]
        plans = [
            {"Execution Time": value, "Plan": {"Node Type": "Seq Scan"}}
            for pair in durations for value in pair
        ]
        conn.execute.return_value.fetchone.side_effect = [{"QUERY PLAN": [plan]} for plan in plans]
        queries = {
            "count": (sql.SQL("SELECT count(*) FROM example"), {"kind": "count"}),
            "page": (sql.SQL("SELECT * FROM example LIMIT %(limit)s"), {"limit": 20}),
        }
        result = measure_indexes.explain(conn, queries)
        self.assertEqual(result["time_ms"], 11)
        self.assertEqual(result["count_time_ms"], 4)
        self.assertEqual(result["page_time_ms"], 8)
        self.assertEqual(result["plans"], {"count": plans[-2], "page": plans[-1]})
        self.assertEqual(conn.execute.call_count, measure_indexes.RUNS * 2)
        for index, call in enumerate(conn.execute.call_args_list):
            self.assertIn("ANALYZE, BUFFERS", call.args[0].as_string())
            self.assertIn("FORMAT JSON", call.args[0].as_string())
            name = "count" if index % 2 == 0 else "page"
            self.assertEqual(call.args[1], queries[name][1])

    def test_report_contains_components_controls_sql_and_json_plans(self):
        case = self.cases()[0]
        case.update(before=self.measurement(8, 2), after=self.measurement(1, 1), total=100, page_rows=20)
        report = measure_indexes.build_report(
            "PostgreSQL 18", [case], 100, 125,
            [("test_index", "8 kB")], {"repair_requests": 100000},
        )
        self.assertIn("| Q1 | 10.00 | 2.00 | ×5.0 |", report)
        self.assertIn("| Q1 | 8.00 | 1.00 | 2.00 | 1.00 | 100 / 20 |", report)
        self.assertIn("+25.0%", report)
        self.assertIn("| test_index | 8 kB |", report)
        self.assertIn("repair_requests: 100000", report)
        self.assertIn("GET /dispatch/queue", report)
        self.assertIn("SELECT count(*) AS total FROM", report)
        self.assertIn("COUNT и получение страницы", report)
        plans = report.split("## Планы до индексов")[1].split("```json\n")
        self.assertEqual(json.loads(plans[1].split("\n```")[0]), case["before"]["plans"]["count"])

    def test_help_runs_without_frontend_db_module_or_database(self):
        result = subprocess.run(
            [sys.executable, "scripts/measure_indexes.py", "--help"],
            cwd=ROOT, capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--output", result.stdout)

    def test_cases_execute_exact_queries_used_by_current_handlers(self):
        cases = self.cases()
        self.assertEqual([case["key"] for case in cases], ["Q1", "Q5 (месяц)", "Q5 (весь период)", "Q2+"])
        employee = SimpleNamespace(employee_id=7, can_assign=True, can_repair=True)
        filters = RequestFilters()
        handlers = [
            lambda conn: requests.dispatch_queue(conn, employee, filters),
            lambda conn: reports.workload(conn, Period(date_from=date(2026, 12, 1), date_to=date(2026, 12, 31))),
            lambda conn: reports.workload(conn, Period(date_from=date(2026, 1, 1), date_to=date(2026, 12, 31))),
            lambda conn: requests.list_repairs(conn, employee, filters),
        ]
        for case, handler in zip(cases, handlers):
            with self.subTest(case=case["key"]):
                conn = Mock()
                conn.execute.return_value.fetchone.return_value = {"total": 0}
                conn.execute.return_value.fetchall.return_value = []
                handler(conn)
                actual = [
                    (" ".join(call.args[0].as_string().split()), call.args[1])
                    for call in conn.execute.call_args_list
                ]
                expected = [
                    (" ".join(statement.as_string().split()), params)
                    for statement, params in case["queries"].values()
                ]
                self.assertEqual(actual, expected)
                self.assertEqual(len(actual), 2)
                page_sql, params = case["queries"]["page"]
                self.assertIn("LIMIT %(page_limit)s OFFSET %(page_offset)s", page_sql.as_string())
                self.assertEqual(params["page_limit"], 20)
                self.assertEqual(params["page_offset"], 0)
        self.assertIn("v_request_card", cases[0]["queries"]["page"][0].as_string())
        self.assertIn("technician_id = %(employee_id)s", cases[3]["queries"]["page"][0].as_string())
        self.assertEqual(cases[3]["queries"]["page"][1]["employee_id"], 7)

    def test_empty_dataset_has_clear_error(self):
        conn = Mock()
        conn.execute.return_value.fetchone.side_effect = [
            None, {"first_day": None, "last_day": None}, None,
        ]
        with self.assertRaisesRegex(RuntimeError, "подготовленный набор"):
            measure_indexes.build_cases(conn)

    def test_main_compares_migration_versions_and_checks_results_and_counts(self):
        events = []
        conn = MagicMock()
        conn.execute.return_value.fetchone.return_value = {"size": "8 kB", "version": "PostgreSQL 18"}
        cases = self.cases()

        def read_result(connection, queries):
            self.assertIs(connection, conn)
            events.append("control")
            return {"count": [{"total": 100000}], "page": []}

        def explain(connection, queries):
            self.assertIs(connection, conn)
            events.append("explain")
            return self.measurement()

        def counts(connection):
            self.assertIs(connection, conn)
            events.append("counts")
            return {"repair_requests": 100000}

        with (
            patch.object(measure_indexes, "admin_connection") as connect,
            patch.object(measure_indexes, "current_version", return_value=1),
            patch.object(measure_indexes, "migrate", side_effect=lambda connection, target: events.append(("migrate", target))),
            patch.object(measure_indexes, "build_cases", return_value=cases),
            patch.object(measure_indexes, "table_counts", side_effect=counts),
            patch.object(measure_indexes, "read_result", side_effect=read_result),
            patch.object(measure_indexes, "explain", side_effect=explain),
            patch.object(measure_indexes, "bulk_write", side_effect=lambda connection: events.append("write") or 10),
            patch.object(Path, "write_text") as write_text,
            redirect_stdout(io.StringIO()),
        ):
            connect.return_value.__enter__.return_value = conn
            measure_indexes.main(["--output", "measurements.md"])
        self.assertEqual(events, [
            "counts", *(["control", "explain"] * 4), "write", "counts", ("migrate", 2),
            *(["control", "explain"] * 4), "counts",
            "write", "counts",
        ])
        self.assertIsNone(conn.prepare_threshold)
        self.assertEqual(write_text.call_count, 1)
        report = write_text.call_args.args[0]
        self.assertIn("Планы до индексов", report)
        self.assertIn("Планы после индексов", report)

    def test_changed_result_aborts_before_second_write_phase_and_report(self):
        conn = MagicMock()
        conn.execute.return_value.fetchone.return_value = {"size": "8 kB"}
        baseline = {"count": [{"total": 100}], "page": [{"request_id": 1}]}
        changed = {"count": [{"total": 100}], "page": [{"request_id": 2}]}
        with (
            patch.object(measure_indexes, "admin_connection") as connect,
            patch.object(measure_indexes, "current_version", return_value=1),
            patch.object(measure_indexes, "migrate"),
            patch.object(measure_indexes, "build_cases", return_value=self.cases()),
            patch.object(measure_indexes, "table_counts", return_value={"repair_requests": 100000}),
            patch.object(measure_indexes, "read_result", side_effect=[baseline] * 4 + [changed]),
            patch.object(measure_indexes, "explain", return_value=self.measurement()),
            patch.object(measure_indexes, "bulk_write", return_value=10) as write,
            patch.object(Path, "write_text") as report,
        ):
            connect.return_value.__enter__.return_value = conn
            with self.assertRaisesRegex(RuntimeError, "результаты COUNT или страницы"):
                measure_indexes.main([])
            write.assert_called_once_with(conn)
            report.assert_not_called()

    def test_latest_schema_is_rejected_before_measurements(self):
        with (
            patch.object(measure_indexes, "admin_connection"),
            patch.object(measure_indexes, "current_version", return_value=2),
            patch.object(measure_indexes, "build_cases") as cases,
            patch.object(measure_indexes, "migrate") as migrate,
        ):
            with self.assertRaisesRegex(ValueError, "--target 1"):
                measure_indexes.main([])
            cases.assert_not_called()
            migrate.assert_not_called()

    def test_read_result_executes_both_parameterized_queries(self):
        conn = Mock()
        conn.execute.return_value.fetchall.side_effect = [[{"total": 2}], [{"request_id": 7}]]
        queries = self.cases()[0]["queries"]
        self.assertEqual(measure_indexes.read_result(conn, queries), {
            "count": [{"total": 2}], "page": [{"request_id": 7}],
        })
        self.assertEqual(conn.execute.call_count, 2)
        for call, expected in zip(conn.execute.call_args_list, queries.values()):
            self.assertEqual(call.args, expected)

    def test_bulk_write_uses_rollback_and_rejects_incomplete_insert(self):
        conn = MagicMock()
        conn.execute.return_value.rowcount = measure_indexes.WRITE_ROWS
        self.assertGreaterEqual(measure_indexes.bulk_write(conn), 0)
        self.assertEqual(conn.transaction.call_count, measure_indexes.RUNS)
        for call in conn.transaction.call_args_list:
            self.assertEqual(call.kwargs, {"force_rollback": True})
        conn.execute.return_value.rowcount = measure_indexes.WRITE_ROWS - 1
        with self.assertRaises(RuntimeError):
            measure_indexes.bulk_write(conn)
        self.assertIsNotNone(conn.transaction.return_value.__exit__.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
