"""Проверки запуска стенда замеров без подключения к БД и изменения индексов."""

from datetime import date
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock

from app.reports_sql import WORKLOAD_PERIOD
from scripts import measure_indexes


ROOT = Path(__file__).resolve().parent.parent


class MeasureIndexesTests(unittest.TestCase):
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
