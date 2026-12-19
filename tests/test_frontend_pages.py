"""Существующие страницы не меняют поведение во время подготовки HTTP-клиента."""

from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

from streamlit.testing.v1 import AppTest


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
import db
import ui


class FrontendPagesTests(unittest.TestCase):
    def test_existing_lists_render_without_backend_calls(self):
        for name in ("equipment", "requests", "dispatch", "repairs", "reports"):
            with (
                self.subTest(page=name),
                patch.object(db, "query_db", return_value=[]),
                patch.object(db, "query_page", return_value=[]),
                patch.object(db, "get_employee_requests", return_value=[]),
                # Изолированная страница не регистрирует навигацию главного файла.
                patch("streamlit.page_link"),
                patch("requests.sessions.Session.request") as http,
            ):
                page = AppTest.from_file(str(ROOT / "app" / "pages" / f"{name}.py"), default_timeout=15)
                page.session_state["employee"] = {
                    "employee_id": 1, "full_name": "Тест", "can_assign": True, "can_repair": True,
                }
                page.run()
                self.assertFalse(page.exception)
                self.assertTrue(page.title)
                http.assert_not_called()

    def test_sql_sort_helper_preserves_old_order(self):
        with patch.object(ui.st, "columns") as columns:
            field, direction = columns.return_value = (Mock(), Mock())
            field.selectbox.return_value = "Номер"
            direction.checkbox.return_value = False
            self.assertEqual(ui.list_order({"Номер": "request_id"}, "request_id"), "request_id DESC")
            field.selectbox.return_value = "Дата"
            direction.checkbox.return_value = True
            self.assertEqual(ui.list_order({"Дата": "created_at"}, "request_id"), "created_at ASC, request_id ASC")

    def test_sort_selection_can_be_passed_to_api(self):
        with patch.object(ui.st, "columns") as columns:
            field, direction = columns.return_value = (Mock(), Mock())
            field.selectbox.return_value = "Приоритет"
            direction.checkbox.return_value = False
            self.assertEqual(ui.select_sort({"Приоритет": "priority"}), ("priority", "desc"))


if __name__ == "__main__":
    unittest.main()
