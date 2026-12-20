import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

from api_client import ApiError, ApiPage  # noqa: E402


EMPLOYEE = {"employee_id": 7, "department_id": 2, "full_name": "Тест Тестов",
            "email": "person@test.example", "can_assign": True, "can_repair": True,
            "is_active": True}


def page_of(items, total=None):
    return ApiPage(items=items, total=total if total is not None else len(items),
                   page=1, page_size=max(len(items), 1))


class FakeApi:
    def __init__(self, **handlers):
        self.handlers = handlers
        self.calls = []

    def _handle(self, path, kwargs):
        self.calls.append((path, kwargs))
        handler = self.handlers.get(path)
        if handler is None:
            raise AssertionError(f"Страница unexpectedly запросила {path}")
        return handler(**kwargs) if callable(handler) else handler

    def get(self, path, params=None):
        return self._handle(path, {"params": params})

    def get_page(self, path, *, params=None, page=1, page_size=20):
        return self._handle(path, dict(params or {}, page=page, page_size=page_size))

    def post(self, path, json=None):
        return self._handle(path, {"json": json})

    def put(self, path, json=None):
        return self._handle(path, {"json": json})

    def delete(self, path):
        return self._handle(path, {})

    def close(self):
        pass


def run_page(name, api, employee=None, **extra_state):
    def client():
        return api

    with (
        patch("session.get_client", side_effect=client),
        # Страницы ссылаются друг на друга через page_link; автономный запуск
        # их не регистрирует, ссылки не влияют на проверяемый рендеринг.
        patch("streamlit.page_link"),
        patch("requests.sessions.Session.request") as http,
    ):
        page = AppTest.from_file(str(ROOT / "app" / "pages" / f"{name}.py"), default_timeout=20)
        page.session_state["employee"] = employee or EMPLOYEE
        for key, value in extra_state.items():
            page.session_state[key] = value
        page.run()
        return page, http


class FrontendPagesTests(unittest.TestCase):
    def test_page_reports_api_error_without_http(self):
        api = FakeApi(**{"/dispatch/queue": FakeApiError()})
        page, http = run_page("dispatch", api)
        self.assertFalse(page.exception)
        self.assertTrue(page.error)
        http.assert_not_called()

    def test_employees_tab_renders_department_names_and_creation_form(self):
        api = FakeApi(**{
            "/employees": page_of([dict(EMPLOYEE)]),
            "/references/departments": page_of([{"id": 2, "name": "ИТ"}]),
        })
        page, http = run_page("references", api, reference_tabs="Сотрудники")
        self.assertFalse(page.exception)
        self.assertEqual(page.dataframe[0].value["department"].tolist(), ["ИТ"])
        self.assertEqual(page.expander[0].label, "Новый сотрудник")
        department = page.selectbox(key="employee_add_department_selection")
        self.assertIn("ИТ", department.options)
        http.assert_not_called()


class FakeApiError:
    def __call__(self, **kwargs):
        raise ApiError("Backend или база данных временно недоступны.", status_code=503)


if __name__ == "__main__":
    unittest.main()
