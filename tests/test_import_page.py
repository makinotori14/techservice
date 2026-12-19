"""Импорт в UI: доступ, ошибки и отсутствие повторной записи при листании."""

import sys
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "app" / "pages" / "import_requests.py"
sys.path.insert(0, str(ROOT / "app"))

from api_client import ApiError  # noqa: E402


TEMPLATE = (ROOT / "data" / "requests_example.csv").read_bytes()
EMPLOYEE = {"employee_id": 1, "department_id": 1, "full_name": "Тестовый сотрудник",
            "email": "test@example.com", "can_assign": True, "can_repair": False,
            "is_active": True}
PREVIEW = {
    "total": 2,
    "rows": [
        {"line": 2, "data": {"inventory_number": "DEMO-00004", "category": "Питание",
                             "reporter_email": "employee6@demo.example",
                             "description": "Не включается", "priority": "HIGH"}, "error": None},
        {"line": 3, "data": {"inventory_number": "DEMO-00005", "category": "Экран",
                             "reporter_email": "employee7@demo.example",
                             "description": "Трещина", "priority": None}, "error": None},
    ],
}


class FakeApi:
    def __init__(self, **handlers):
        self.handlers = handlers
        self.calls = []

    def _handle(self, path, kwargs):
        self.calls.append((path, kwargs))
        handler = self.handlers.get(path)
        if handler is None:
            raise AssertionError(f"Неожиданный запрос {path}")
        return handler(**kwargs) if callable(handler) else handler

    def upload(self, path, content, *, filename="requests.csv", params=None):
        return self._handle(path, {"content": content, "filename": filename, "params": params})

    def download(self, path):
        return self._handle(path, {})

    def close(self):
        pass


class FakeApiError:
    def __init__(self, error):
        self.error = error

    def __call__(self, **kwargs):
        raise self.error


@contextmanager
def running_page(api, employee=None, content=None):
    """Страница выполняется с подставным клиентом, включая клики по кнопкам."""
    def client():
        return api

    with patch("session.get_client", side_effect=client), patch("requests.sessions.Session.request") as http:
        page = AppTest.from_file(str(PAGE), default_timeout=20)
        if employee is not None:
            page.session_state["employee"] = employee
        page.run()
        if content is not None:
            page.file_uploader[0].set_value([("requests_example.csv", content, "text/csv")])
            page.run()
        yield page, api, http


class ImportPageTests(unittest.TestCase):
    def test_requires_dispatcher(self):
        with running_page(FakeApi(), employee=dict(EMPLOYEE, can_assign=False)) as (page, api, http):
            self.assertFalse(page.exception)
            self.assertEqual(len(page.error), 1)
            self.assertFalse(page.get("download_button"))
            self.assertFalse(api.calls)
            http.assert_not_called()

    def test_backend_rejection_is_shown_in_expander(self):
        api = FakeApi(**{
            "/imports/requests/template": TEMPLATE,
            "/imports/requests/preview": FakeApiError(
                ApiError("Неверные заголовки файла.", status_code=422)
            ),
        })
        with running_page(api, employee=EMPLOYEE, content=TEMPLATE) as (page, api, http):
            self.assertFalse(page.exception)
            self.assertFalse(page.button)
            self.assertFalse(page.expander[0].proto.expanded)
            self.assertIn("Неверные заголовки", page.expander[0].error[0].value)
            http.assert_not_called()

    def test_unknown_write_outcome_warns_before_retry(self):
        api = FakeApi(**{
            "/imports/requests/template": TEMPLATE,
            "/imports/requests/preview": PREVIEW,
            "/imports/requests": FakeApiError(
                ApiError("Не удалось дождаться ответа backend.", outcome_unknown=True)
            ),
        })
        with running_page(api, employee=EMPLOYEE, content=TEMPLATE) as (page, api, http):
            page.button[0].click().run()
            self.assertFalse(page.exception)
            self.assertFalse(page.success)
            self.assertIn("проверьте список заявок", page.expander[0].error[0].value)
            http.assert_not_called()

    def test_preview_results_and_errors_page_without_repeating_import(self):
        rows = [
            {"line": i + 1, "data": {"inventory_number": f"TEST-{i:03}"}, "error": None}
            for i in range(1, 152)
        ]

        def preview(content, filename, params=None):
            params = params or {"page": 1, "page_size": 20}
            start = (params["page"] - 1) * params["page_size"]
            return {"total": len(rows), "rows": rows[start:start + params["page_size"]]}

        result = {
            "accepted": [{"line": i + 1, "inventory_number": f"TEST-{i:03}", "request_id": i} for i in range(1, 152)],
            "rejected": [{"line": i + 152, "inventory_number": "BAD", "reason": f"Ошибка {i}"} for i in range(1, 152)],
        }
        api = FakeApi(**{
            "/imports/requests/template": TEMPLATE,
            "/imports/requests/preview": preview,
            "/imports/requests": result,
        })
        with running_page(api, employee=EMPLOYEE, content=TEMPLATE) as (page, api, http):
            page.number_input(key="import_preview_jump").set_value(8).run()
            self.assertFalse(page.exception)
            self.assertEqual(page.dataframe[0].value.iloc[0]["Строка"], 142)
            self.assertFalse(any(path == "/imports/requests" for path, _ in api.calls))
            preview_calls = len([path for path, _ in api.calls if path == "/imports/requests/preview"])
            page.number_input(key="import_preview_jump").set_value(1).run()
            self.assertEqual(len([path for path, _ in api.calls if path == "/imports/requests/preview"]), preview_calls)
            page.button(key="request_import_submit").click().run()
            self.assertFalse(page.exception)
            page.number_input(key="import_accepted_jump").set_value(8).run()
            self.assertEqual(page.dataframe[1].value.iloc[0]["request_id"], 141)
            page.number_input(key="import_errors_jump").set_value(8).run()
            self.assertIn("Ошибка 141", page.expander[0].error[0].value)
            self.assertTrue(page.button(key="request_import_submit").disabled)
            self.assertEqual(len([path for path, _ in api.calls if path == "/imports/requests"]), 1)
            page.run()
            self.assertEqual(len([path for path, _ in api.calls if path == "/imports/requests"]), 1)
            self.assertEqual(len([path for path, _ in api.calls if path == "/imports/requests/preview"]), preview_calls)
            # Новый файл сбрасывает страницы и снимок результата, но не запускает импорт.
            page.file_uploader[0].set_value([("other.csv", TEMPLATE + b"\n", "text/csv")])
            page.run()
            self.assertFalse(page.exception)
            self.assertEqual(page.session_state["import_preview_page"], 1)
            self.assertFalse(page.button(key="request_import_submit").disabled)
            self.assertEqual(len([path for path, _ in api.calls if path == "/imports/requests"]), 1)
            http.assert_not_called()


if __name__ == "__main__":
    unittest.main()
