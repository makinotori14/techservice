"""Проверки запуска стенда замеров без подключения к БД и изменения индексов."""

from datetime import date
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock

from app.reports_sql import WORKLOAD_PERIOD
from scripts import measure_indexes


ROOT = Path(__file__).resolve().parent.parent


class MeasureIndexesTests(unittest.TestCase):
    def test_explain_uses_json_and_returns_median_and_last_plan(self):
        conn = Mock()
        plans = [{"Execution Time": value, "Plan": {"Node Type": "Seq Scan"}} for value in (4, 1, 8, 2, 6)]
        conn.execute.return_value.fetchone.side_effect = [{"QUERY PLAN": [plan]} for plan in plans]
        elapsed, plan = measure_indexes.explain(conn, "SELECT %(value)s", {"value": 1})
        self.assertEqual(elapsed, 4)
        self.assertEqual(plan, plans[-1])
        self.assertEqual(conn.execute.call_count, measure_indexes.RUNS)
        for call in conn.execute.call_args_list:
            self.assertIn("ANALYZE, BUFFERS", call.args[0])
            self.assertIn("FORMAT JSON", call.args[0])
            self.assertEqual(call.args[1], {"value": 1})

    def test_report_contains_comparisons_and_json_plans(self):
        conn = Mock()
        conn.execute.return_value.fetchone.return_value = {"version": "PostgreSQL 18"}
        plan = {"Execution Time": 2, "Plan": {"Node Type": "Seq Scan", "Shared Hit Blocks": 10}}
        report = measure_indexes.build_report(
            conn, [("Q1", "Очередь", "SELECT 1", {})], [(10, plan)], [(2, plan)],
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
        self.assertEqual([case[0] for case in cases], ["Q1", "Q5 (месяц)", "Q5 (весь период)", "Q2+"])
        self.assertEqual(cases[0][2], measure_indexes.QUEUE_PAGE)
        self.assertEqual(cases[1][2], WORKLOAD_PERIOD)
        self.assertEqual(cases[1][3], {"date_from": date(2026, 12, 1), "date_to": date(2026, 12, 31)})
        self.assertEqual(cases[3][2], measure_indexes.PARTICIPATIONS_PAGE)
        self.assertEqual(cases[3][3]["employee_id"], 7)
        self.assertEqual(cases[3][3]["role"], "TECHNICIAN")
        for case in (cases[0], cases[3]):
            self.assertIn(measure_indexes.REQUEST_DETAILS, case[2])
            self.assertEqual(case[3]["limit"], 20)
            self.assertEqual(case[3]["offset"], 0)


if __name__ == "__main__":
    unittest.main()
