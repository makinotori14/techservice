import sys
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock, patch

from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

from api_client import ApiError, ApiPage, BearerCredentials  # noqa: E402
from navigation import PageSpec  # noqa: E402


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

    def upload(self, path, content, *, filename="requests.csv", params=None):
        return self._handle(path, {"content": content, "filename": filename, "params": params})

    def download(self, path):
        return self._handle(path, {})

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        pass


@contextmanager
def running_page(name, api, employee=None, authenticated=True, **extra_state):
    auth = Mock()
    auth.authentication_controller.authentication_model.credentials = {"usernames": {}}
    with (
        patch("session.api_client", return_value=api),
        patch("session.init_authenticator", return_value=auth),
        patch("session.restore"),
        patch("navigation.available_pages", return_value=[PageSpec(f"views/{name}.py", name, default=True)]),
        patch("streamlit.page_link"),
        patch("requests.sessions.Session.request") as http,
    ):
        page = AppTest.from_file(str(ROOT / "app" / "main.py"), default_timeout=20)
        page.session_state["employee"] = employee or EMPLOYEE
        page.session_state["_authenticator"] = auth
        if authenticated:
            page.session_state["api_credentials"] = BearerCredentials("a" * 64)
        for key, value in extra_state.items():
            page.session_state[key] = value
        page.run()
        yield page, http


def run_page(name, api, employee=None, **extra_state):
    with running_page(name, api, employee, **extra_state) as result:
        return result


class FrontendPagesTests(unittest.TestCase):
    def test_reports_render_without_query_labels(self):
        api = FakeApi(**{
            "/reports/" + name: page_of([])
            for name in (
                "request-cards", "employees", "categories", "equipment", "workload",
                "technicians", "monthly", "closed-durations", "category-summary",
            )
        })
        page, http = run_page("reports", api)
        self.assertFalse(page.exception)
        self.assertEqual(len(page.subheader), 9)
        for caption in page.caption:
            self.assertNotRegex(caption.value, r"\bQ_?\d+\b")
        http.assert_not_called()

    def test_page_reports_api_error_without_http(self):
        api = FakeApi(**{"/dispatch/queue": FakeApiError()})
        page, http = run_page("dispatch", api)
        self.assertFalse(page.exception)
        self.assertTrue(page.error)
        http.assert_not_called()

    def test_employees_tab_renders_department_names_and_creation_form(self):
        api = FakeApi(**{
            "/employees": page_of([dict(EMPLOYEE, department="ИТ")]),
            "/references/departments": page_of([{"id": 2, "name": "ИТ"}]),
        })
        page, http = run_page("references", api, reference_tabs="Сотрудники")
        self.assertFalse(page.exception)
        self.assertEqual(page.dataframe[0].value["department"].tolist(), ["ИТ"])
        self.assertEqual(page.expander[0].label, "Новый сотрудник")
        department = page.selectbox(key="employee_add_department_selection")
        self.assertIn("ИТ", department.options)
        self.assertFalse(any(path.startswith("/references/departments/") for path, _ in api.calls))
        http.assert_not_called()

    def test_empty_employee_list_keeps_creation_available_when_departments_exist(self):
        api = FakeApi(**{
            "/employees": page_of([]),
            "/references/departments": page_of([{"id": 2, "name": "ИТ"}]),
        })
        page, http = run_page("references", api, reference_tabs="Сотрудники")
        self.assertFalse(page.exception)
        self.assertEqual(page.expander[0].label, "Новый сотрудник")
        self.assertIn("ИТ", page.selectbox(key="employee_add_department_selection").options)
        http.assert_not_called()

    def test_employee_creation_requires_existing_department(self):
        api = FakeApi(**{
            "/employees": page_of([]),
            "/references/departments": page_of([]),
        })
        page, http = run_page("references", api, reference_tabs="Сотрудники")
        self.assertFalse(page.exception)
        self.assertEqual(page.info[0].value, "Сначала добавьте подразделение.")
        self.assertFalse(page.expander)
        http.assert_not_called()

    def test_expired_session_returns_to_login_without_repeating_request(self):
        def expired(**kwargs):
            raise ApiError("Вход недействителен. Войдите заново.", status_code=401)

        api = FakeApi(**{"/dispatch/queue": expired})
        with running_page("dispatch", api) as (page, http):
            self.assertFalse(page.exception)
            self.assertEqual(page.error[0].value, "Вход недействителен. Войдите заново.")
            self.assertEqual([field.label for field in page.text_input], ["Почта", "Пароль"])
            self.assertNotIn("api_credentials", page.session_state)
            self.assertEqual(len(api.calls), 1)
            http.assert_not_called()

    def test_wrong_password_is_shown_by_main_entrypoint(self):
        with (
            patch("session.login", side_effect=ApiError("Неверная почта или пароль.", status_code=401)) as login,
            running_page("auth", FakeApi(), authenticated=False) as (page, http),
        ):
            page.text_input[0].set_value("person@test.example")
            page.text_input[1].set_value("wrong")
            next(button for button in page.button if button.label == "Войти").click().run()
            self.assertFalse(page.exception)
            self.assertEqual(page.error[0].value, "Неверная почта или пароль.")
            self.assertNotIn("api_credentials", page.session_state)
            login.assert_called_once()
            http.assert_not_called()

    def test_failed_write_does_not_show_success_or_retry_on_rerun(self):
        def requests(**kwargs):
            if "json" in kwargs:
                raise ApiError("Не удалось отправить запрос к backend.", outcome_unknown=True)
            return page_of([])

        api = FakeApi(**{
            "/equipment": page_of([{"equipment_id": 1, "inventory_number": "TEST-1", "model_name": "Модель"}]),
            "/references/fault-categories": page_of([{"id": 2, "name": "Поломка"}]),
            "/requests": requests,
        })
        with running_page("requests", api) as (page, http):
            page.selectbox(key="request_equipment_selection").set_value(1).run()
            page.selectbox(key="request_category_selection").set_value(2).run()
            page.text_area[0].set_value("Не включается")
            next(button for button in page.button if button.label == "Зарегистрировать заявку").click().run()
            self.assertFalse(page.exception)
            self.assertEqual(page.error[0].value, "Не удалось отправить запрос к backend.")
            self.assertTrue(page.warning)
            self.assertFalse(page.success)
            page.run()
            self.assertFalse(page.exception)
            writes = [params for path, params in api.calls if path == "/requests" and "json" in params]
            self.assertEqual(len(writes), 1)
            http.assert_not_called()

    def test_real_navigation_keeps_main_error_handler_after_page_switch(self):
        auth = Mock()
        api = FakeApi(**{
            "/health/db": {"status": "ok"},
            "/equipment": page_of([]),
            "/references/equipment-types": page_of([]),
            "/references/rooms": page_of([]),
            "/dispatch/queue": FakeApiError(),
        })
        with (
            patch("session.api_client", return_value=api),
            patch("session.init_authenticator", return_value=auth),
            patch("session.restore"),
            patch("requests.sessions.Session.request") as http,
        ):
            page = AppTest.from_file(str(ROOT / "app" / "main.py"), default_timeout=20)
            page.session_state["employee"] = dict(EMPLOYEE)
            page.session_state["api_credentials"] = BearerCredentials("a" * 64)
            page.run()
            self.assertFalse(page.exception)
            self.assertTrue(page.success)
            page.switch_page("views/equipment.py").run()
            self.assertFalse(page.exception)
            self.assertEqual(page.title[0].value, "Оборудование")
            page.switch_page("views/dispatch.py").run()
            self.assertFalse(page.exception)
            self.assertEqual(page.error[0].value, "Backend или база данных временно недоступны.")
            http.assert_not_called()


class FakeApiError:
    def __call__(self, **kwargs):
        raise ApiError("Backend или база данных временно недоступны.", status_code=503)


if __name__ == "__main__":
    unittest.main()
