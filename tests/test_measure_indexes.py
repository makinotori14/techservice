from contextlib import contextmanager, redirect_stdout
from datetime import date
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import MagicMock, Mock, patch

from backend.reports_sql import WORKLOAD_PERIOD
from scripts import measure_indexes


ROOT = Path(__file__).resolve().parent.parent


class MeasureIndexesTests(unittest.TestCase):
    def test_explain_uses_json_and_returns_median_and_last_plan(self):
        conn = Mock()
        plans = [{"Execution Time": value, "Plan": {"Node Type": "Seq Scan"}} for value in (4, 1, 8, 2, 6)]
        conn.execute.return_value.fetchone.side_effect = [{"QUERY PLAN": [plan]} for plan in plans]
        result = measure_indexes.explain(conn, "SELECT %(value)s", {"value": 1})
        self.assertEqual(result["time_ms"], 4)
        self.assertEqual(result["plan"], plans[-1])
        self.assertEqual(conn.execute.call_count, measure_indexes.RUNS)
        for call in conn.execute.call_args_list:
            self.assertIn("ANALYZE, BUFFERS", call.args[0])
            self.assertIn("FORMAT JSON", call.args[0])
            self.assertEqual(call.args[1], {"value": 1})

    def test_report_contains_comparisons_and_json_plans(self):
        plan = {"Execution Time": 2, "Plan": {"Node Type": "Seq Scan", "Shared Hit Blocks": 10}}
        report = measure_indexes.build_report(
            "PostgreSQL 18", [{
                "key": "Q1", "title": "Очередь",
                "before": {"time_ms": 10, "plan": plan},
                "after": {"time_ms": 2, "plan": plan},
            }],
            100, 125, [("test_index", "8 kB")], {"repair_requests": 100000},
        )
        self.assertIn("| Q1 | 10.00 | 2.00 | ×5.0 |", report)
        self.assertIn("+25.0%", report)
        self.assertIn("| test_index | 8 kB |", report)
        self.assertIn("repair_requests: 100000", report)
        self.assertEqual(json.loads(report.split("```json\n")[1].split("\n```")[0]), plan)

    def test_help_runs_without_frontend_db_module_or_database(self):
        result = subprocess.run(
            [sys.executable, "scripts/measure_indexes.py", "--help"],
            cwd=ROOT, capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--output", result.stdout)

    def test_cases_keep_original_queries_and_parameters(self):
        conn = Mock()
        conn.execute.return_value.fetchone.side_effect = [
            {"employee_id": 7, "full_name": "Техник"},
            {"first_day": date(2026, 1, 1), "last_day": date(2026, 12, 31)},
            {"month_start": date(2026, 12, 1), "cnt": 100},
        ]
        cases = measure_indexes.build_cases(conn)
        self.assertEqual([case["key"] for case in cases], ["Q1", "Q5 (месяц)", "Q5 (весь период)", "Q2+"])
        self.assertEqual(cases[0]["statement"], measure_indexes.QUEUE_PAGE)
        self.assertEqual(cases[1]["statement"], WORKLOAD_PERIOD)
        self.assertEqual(cases[1]["params"], {"date_from": date(2026, 12, 1), "date_to": date(2026, 12, 31)})
        self.assertEqual(cases[3]["statement"], measure_indexes.PARTICIPATIONS_PAGE)
        self.assertEqual(cases[3]["params"]["employee_id"], 7)
        self.assertEqual(cases[3]["params"]["role"], "TECHNICIAN")
        for case in (cases[0], cases[3]):
            self.assertIn("technician.full_name AS technician", case["statement"])
            self.assertIn("result.outcome, result.conclusion", case["statement"])
            self.assertEqual(case["params"]["limit"], 20)
            self.assertEqual(case["params"]["offset"], 0)

    def test_main_reads_both_phases_before_writes_and_rolls_back_index_removal(self):
        events = []
        conn = MagicMock()
        conn.execute.return_value.fetchone.return_value = {"total": 100000, "size": "8 kB", "version": "PostgreSQL 18"}
        cases = [{"key": f"Q{i}", "title": "Запрос", "statement": f"SELECT {i}", "params": {}} for i in range(1, 4)]

        @contextmanager
        def transaction(*, force_rollback):
            self.assertTrue(force_rollback)
            events.append("begin")
            try:
                yield
            finally:
                events.append("rollback")

        def explain(connection, statement, params):
            self.assertIs(connection, conn)
            events.append(statement)
            return {"time_ms": 1, "plan": {"Execution Time": 1}}

        conn.transaction.side_effect = transaction
        with (
            patch.object(measure_indexes, "admin_connection") as connect,
            patch.object(measure_indexes, "build_cases", return_value=cases),
            patch.object(measure_indexes, "drop_indexes", side_effect=lambda connection: events.append("drop")),
            patch.object(measure_indexes, "explain", side_effect=explain),
            patch.object(measure_indexes, "bulk_write", side_effect=lambda connection: events.append("write") or 10),
            patch.object(Path, "write_text") as write_text,
            redirect_stdout(io.StringIO()),
        ):
            connect.return_value.__enter__.return_value = conn
            measure_indexes.main(["--output", "measurements.md"])
        self.assertEqual(events, [
            "begin", "drop", "SELECT 1", "SELECT 2", "SELECT 3", "rollback",
            "SELECT 1", "SELECT 2", "SELECT 3",
            "begin", "drop", "write", "rollback", "write",
        ])
        self.assertEqual(write_text.call_count, 1)
        report = write_text.call_args.args[0]
        self.assertIn("Планы до индексов", report)
        self.assertIn("Планы после индексов", report)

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
