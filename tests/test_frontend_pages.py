"""Страницы Streamlit работают только через HTTP API, без PostgreSQL.

Каждая страница выполняется через AppTest с подставным клиентом
(session.get_client): проверяются рендеринг, отсутствие реальных HTTP-запросов
и отсутствие обращения к БД.
"""

import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

import session  # noqa: E402
from api_client import ApiError, ApiPage  # noqa: E402
from ui import select_sort, works_rows  # noqa: E402


EMPLOYEE = {"employee_id": 7, "department_id": 2, "full_name": "Тест Тестов",
            "email": "person@test.example", "can_assign": True, "can_repair": True,
            "is_active": True}


def page_of(items, total=None):
    return ApiPage(items=items, total=total if total is not None else len(items),
                   page=1, page_size=max(len(items), 1))


class FakeApi:
    """Подмена HTTP-клиента: path -> значение или функция(**kwargs)."""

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

    def upload(self, path, content, *, filename="requests.csv"):
        return self._handle(path, {"content": content, "filename": filename})

    def download(self, path):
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
    def test_pages_render_through_api_without_http_or_db(self):
        requests_card = {
            "request_id": 4, "status": "NEW", "priority": "HIGH", "description": "Не работает",
            "created_at": "2026-12-01T10:00:00", "inventory_number": "PRJ-001", "model_name": "Проектор",
            "equipment_type": "Проектор", "building": "Главное", "room_number": "101",
            "category": "Питание", "reporter_id": 7, "reporter": "Тест Тестов",
            "dispatcher_id": None, "dispatcher": None, "technician_id": None, "technician": None,
            "outcome": None, "conclusion": None, "completed_at": None, "close_hours": None,
        }
        work = {"work_id": 1, "request_id": 4, "work_kind": "DIAGNOSTICS",
                "description": "Осмотр", "duration_minutes": 30, "recorded_at": "2026-12-02T11:00:00"}
        handlers = {
            "/equipment": page_of([{"equipment_id": 1, "inventory_number": "PRJ-001",
                                    "model_name": "Проектор", "equipment_type_id": 1,
                                    "room_id": 1, "is_active": True, "equipment_type": "Проектор",
                                    "building": "Главное", "room_number": "101"}]),
            "/requests": page_of([requests_card]),
            "/requests/4/works": page_of([work]),
            "/repairs": page_of([dict(requests_card, status="ASSIGNED")]),
            "/dispatch/queue": page_of([requests_card]),
            "/dispatch/technicians": page_of([{"employee_id": 9, "full_name": "Техник Т",
                                               "email": "tech@example.com"}]),
            "/references/equipment-types": page_of([{"id": 1, "name": "Проектор"}]),
            "/references/rooms": page_of([{"room_id": 1, "building": "Главное", "room_number": "101"}]),
            "/references/departments": page_of([{"id": 2, "name": "ИТ"}]),
            "/references/fault-categories": page_of([{"id": 3, "name": "Питание"}]),
            "/employees": page_of([{"employee_id": 7, "full_name": "Тест Тестов",
                                    "email": "person@test.example", "department_id": 2,
                                    "can_assign": True, "can_repair": True, "is_active": True}]),
            "/reports/request-cards": page_of([requests_card]),
            "/reports/employees": page_of([{"employee_id": 7, "full_name": "Тест Тестов",
                                            "email": "person@test.example"}]),
            "/reports/employee-requests": page_of([requests_card]),
            "/reports/categories": page_of([{"category": "Питание", "requests_cnt": 3}]),
            "/reports/equipment": page_of([{"inventory_number": "PRJ-001", "model_name": "Проектор",
                                            "equipment_type": "Проектор", "building": "Главное",
                                            "room_number": "101"}]),
            "/reports/workload": page_of([{"request_id": 4, "status": "NEW", "priority": "HIGH",
                                           "category": "Питание", "technician": None,
                                           "works_count": 1, "total_minutes": 30,
                                           "first_work_at": "2026-12-02T11:00:00",
                                           "last_work_at": "2026-12-02T11:00:00",
                                           "share_percent": 100.0}]),
            "/reports/technicians": page_of([{"full_name": "Техник Т", "assigned_cnt": 1,
                                              "closed_cnt": 0, "active_cnt": 1,
                                              "work_minutes": 30, "avg_close_hours": None,
                                              "rank_closed": 1, "rank_assigned": 1}]),
            "/reports/monthly": page_of([{"month": "2026-12-01", "created_cnt": 1, "closed_cnt": 0,
                                          "cancelled_cnt": 0, "month_delta": 1, "backlog_end": 1,
                                          "unknown_cancellations": 0, "prev_created_cnt": None,
                                          "created_change_percent": None, "avg_close_hours": None}]),
            "/reports/closed-durations": page_of([{"priority": "HIGH", "closed_cnt": 1,
                                                   "avg_close_hours": 2.5, "median_close_hours": 2.5,
                                                   "max_close_hours": 2.5, "on_time_cnt": 1,
                                                   "on_time_percent": 100.0}]),
            "/reports/category-summary": page_of([{"category": "Питание", "requests_total": 3,
                                                   "requests_active": 1, "requests_closed": 2,
                                                   "requests_cancelled": 0, "repairs_failed": 0,
                                                   "avg_work_minutes": 30.0, "avg_close_hours": 2.5,
                                                   "refreshed_at": "2026-12-18T10:00:00"}]),
            "/health/db": {"status": "ok"},
        }
        for name in ("equipment", "requests", "dispatch", "repairs", "references", "reports", "home"):
            with self.subTest(page=name):
                api = FakeApi(**handlers)
                page, http = run_page(name, api)
                self.assertFalse(page.exception)
                self.assertTrue(page.title)
                http.assert_not_called()
                self.assertTrue(api.calls, f"{name}: ни одного вызова API")

    def test_page_reports_api_error_without_http(self):
        api = FakeApi(**{"/dispatch/queue": FakeApiError()})
        page, http = run_page("dispatch", api)
        self.assertFalse(page.exception)
        self.assertTrue(page.error)
        http.assert_not_called()

    def test_employee_from_session_is_used_in_filters(self):
        api = FakeApi(
            **{
                "/equipment": page_of([]),
                "/references/fault-categories": page_of([]),
                "/requests": page_of([]),
            }
        )
        run_page("requests", api, employee=dict(EMPLOYEE, can_assign=False, can_repair=False))
        path, kwargs = api.calls[-1]
        self.assertEqual(path, "/requests")
        self.assertEqual(kwargs["scope"], "mine")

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

    def test_employees_tab_handles_empty_departments(self):
        api = FakeApi(**{
            "/employees": page_of([]),
            "/references/departments": page_of([]),
        })
        page, http = run_page("references", api, reference_tabs="Сотрудники")
        self.assertFalse(page.exception)
        self.assertEqual(page.info[0].value, "Сначала добавьте подразделение.")
        self.assertFalse(page.expander)
        http.assert_not_called()

    def test_employees_tab_reports_department_loading_error(self):
        api = FakeApi(**{
            "/employees": page_of([]),
            "/references/departments": FakeApiError(),
        })
        page, http = run_page("references", api, reference_tabs="Сотрудники")
        self.assertFalse(page.exception)
        self.assertTrue(page.error)
        self.assertFalse(page.expander)
        http.assert_not_called()


class FakeApiError:
    def __call__(self, **kwargs):
        raise ApiError("Backend или база данных временно недоступны.", status_code=503)


class SharedUiTests(unittest.TestCase):
    def test_sort_selection_can_be_passed_to_api(self):
        with patch.object(select_sort.__globals__["st"], "columns") as columns:
            field, direction = columns.return_value = (Mock(), Mock())
            field.selectbox.return_value = "Приоритет"
            direction.checkbox.return_value = False
            self.assertEqual(select_sort({"Приоритет": "priority"}), ("priority", "desc"))

    def test_work_rows_keep_original_column_names(self):
        rows = works_rows([{"work_id": 1, "request_id": 4, "work_kind": "REPAIR",
                            "description": "Замена", "duration_minutes": 45,
                            "recorded_at": "2026-12-02T11:00:00"}])
        self.assertEqual(
            rows,
            [{"Вид работы": "REPAIR", "Описание": "Замена", "Минуты": 45,
              "Дата записи": "2026-12-02T11:00:00"}],
        )


if __name__ == "__main__":
    unittest.main()
