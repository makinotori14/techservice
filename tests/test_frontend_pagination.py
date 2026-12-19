"""Переходы за первые 100 строк, независимые списки и безопасные rerun."""

from contextlib import contextmanager
from datetime import date
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

from api_client import ApiPage
from test_frontend_pages import EMPLOYEE, FakeApi, page_of


def collection(rows):
    def fetch(page=1, page_size=20, search="", **filters):
        filtered = [row for row in rows if search.lower() in str(row).lower()]
        start = (page - 1) * page_size
        return ApiPage(filtered[start:start + page_size], len(filtered), page, page_size)
    return fetch


@contextmanager
def running(name, api, **state):
    with patch("session.get_client", return_value=api), patch("streamlit.page_link"), patch("requests.sessions.Session.request") as http:
        page = AppTest.from_file(str(ROOT / "app/pages" / f"{name}.py"), default_timeout=20)
        page.session_state["employee"] = dict(EMPLOYEE)
        for key, value in state.items():
            page.session_state[key] = value
        page.run()
        yield page, http


def card(number=1, status="NEW"):
    return {
        "request_id": number, "status": status, "priority": "HIGH", "description": "Поломка",
        "inventory_number": f"TEST-{number}", "model_name": "Модель", "category": "Категория",
        "created_at": "2026-12-01T10:00:00Z", "technician": None, "outcome": None,
        "conclusion": None, "building": "А", "room_number": "101",
    }


def equipment(number):
    return {
        "equipment_id": number, "inventory_number": f"TEST-{number:03}", "model_name": "Модель",
        "equipment_type_id": 151, "equipment_type": "Вид 151", "room_id": 151,
        "building": "А", "room_number": "151", "is_active": True,
    }


class FrontendPaginationTests(unittest.TestCase):
    def test_all_reference_tabs_reach_records_after_100_and_reset_selection(self):
        for tab, path, key in (
            ("Подразделения", "/references/departments", "reference_departments"),
            ("Виды оборудования", "/references/equipment-types", "reference_equipment_types"),
            ("Категории неисправностей", "/references/fault-categories", "reference_fault_categories"),
            ("Кабинеты", "/references/rooms", "reference_rooms"),
        ):
            rows = [{"id": i, "name": f"Запись {i:03}", "room_id": i, "building": "А", "room_number": str(i)} for i in range(1, 152)]
            with self.subTest(tab=tab), running("references", FakeApi(**{path: collection(rows)}), reference_tabs=tab) as (page, http):
                self.assertFalse(page.exception)
                page.button(key=f"{key}_next").click().run()
                self.assertEqual(page.session_state[f"{key}_page"], 2)
                page.number_input(key=f"{key}_jump").set_value(8).run()
                self.assertFalse(page.exception)
                self.assertEqual(page.dataframe[0].value.iloc[0]["room_id" if tab == "Кабинеты" else "id"], 141)
                page.selectbox(key=f"{key}_selection").set_value(151).run()
                self.assertFalse(page.exception)
                page.button(key=f"{key}_back").click().run()
                self.assertIsNone(page.selectbox(key=f"{key}_selection").value)
                page.text_input(key=f"{key}_search").set_value("151").run()
                self.assertEqual(page.session_state[f"{key}_page"], 1)
                self.assertEqual(len(page.dataframe[0].value), 1)
                http.assert_not_called()

    def test_employees_and_department_picker_are_not_limited_to_100(self):
        departments = [{"id": i, "name": f"Отдел {i:03}"} for i in range(1, 152)]
        employees = [dict(EMPLOYEE, employee_id=i, department_id=151, full_name=f"Сотрудник {i:03}") for i in range(1, 152)]
        api = FakeApi(**{
            "/employees": collection(employees), "/references/departments": collection(departments),
            "/references/departments/151": departments[-1],
        })
        with running("references", api, reference_tabs="Сотрудники") as (page, http):
            self.assertFalse(page.exception)
            page.number_input(key="employees_list_jump").set_value(8).run()
            self.assertEqual(page.dataframe[0].value.iloc[0]["employee_id"], 141)
            self.assertEqual(page.dataframe[0].value.iloc[0]["department"], "Отдел 151")
            page.selectbox(key="employees_list_selection").set_value(151).run()
            self.assertFalse(page.exception)
            self.assertEqual(page.selectbox(key="employee_edit_151_department_selection").value, 151)
            page.number_input(key="employee_add_department_jump").set_value(8).run()
            page.selectbox(key="employee_add_department_selection").set_value(151).run()
            self.assertEqual(page.selectbox(key="employee_add_department_selection").value, 151)
            self.assertEqual(page.session_state["employees_list_page"], 8)
            page.text_input(key="employees_search").set_value("151").run()
            self.assertEqual(page.session_state["employees_list_page"], 1)
            self.assertIsNone(page.selectbox(key="employees_list_selection").value)
            http.assert_not_called()

    def test_equipment_filters_and_edit_form_keep_off_page_links(self):
        types = [{"id": i, "name": f"Вид {i:03}"} for i in range(1, 152)]
        rooms = [{"room_id": i, "building": "А", "room_number": str(i)} for i in range(1, 152)]
        api = FakeApi(**{
            "/equipment": collection([equipment(i) for i in range(1, 152)]),
            "/equipment/151": equipment(151),
            "/references/equipment-types": collection(types), "/references/rooms": collection(rooms),
        })
        with running("equipment", api) as (page, _):
            page.number_input(key="equipment_list_jump").set_value(8).run()
            page.selectbox(key="equipment_list_selection").set_value(151).run()
            self.assertFalse(page.exception)
            self.assertEqual(page.selectbox(key="equipment_edit_151_type_selection").value, 151)
            self.assertEqual(page.selectbox(key="equipment_edit_151_room_selection").value, 151)
            for key in ("equipment_type_filter", "equipment_create_type", "equipment_create_room"):
                page.number_input(key=f"{key}_jump").set_value(8).run()
                page.selectbox(key=f"{key}_selection").set_value(151).run()
                self.assertFalse(page.exception)
                self.assertEqual(page.selectbox(key=f"{key}_selection").value, 151)

    def test_request_can_be_created_with_equipment_and_category_after_100(self):
        def requests(**kwargs):
            return {"request_id": 999} if "json" in kwargs else collection([])(**kwargs)

        api = FakeApi(**{
            "/equipment": collection([equipment(i) for i in range(1, 152)]),
            "/references/fault-categories": collection([{"id": i, "name": f"Категория {i:03}"} for i in range(1, 152)]),
            "/requests": requests,
        })
        with running("requests", api) as (page, _):
            for key in ("request_equipment", "request_category"):
                page.number_input(key=f"{key}_jump").set_value(8).run()
                page.selectbox(key=f"{key}_selection").set_value(151).run()
            page.text_area[0].set_value("Не работает")
            next(button for button in page.button if button.label == "Зарегистрировать заявку").click().run()
            self.assertFalse(page.exception)
            writes = [kwargs["json"] for path, kwargs in api.calls if path == "/requests" and "json" in kwargs]
            self.assertEqual(len(writes), 1)
            self.assertEqual((writes[0]["equipment_id"], writes[0]["fault_category_id"]), (151, 151))

    def test_work_lists_page_and_reset_when_request_changes(self):
        works = [{"work_id": i, "request_id": 1, "work_kind": "TEST", "description": f"Работа {i}",
                  "duration_minutes": 1, "recorded_at": "2026-12-01T10:00:00Z"} for i in range(1, 152)]
        for name, list_path, selection, key in (
            ("requests", "/requests", "requests_list_selection", "requests_works"),
            ("repairs", "/repairs", "repairs_list_selection", "repairs_works"),
        ):
            api = FakeApi(**{
                list_path: collection([card(1, "CLOSED"), card(2, "CLOSED")]),
                "/equipment": collection([]), "/references/fault-categories": collection([]),
                "/requests/1/works": collection(works), "/requests/2/works": collection([]),
            })
            with self.subTest(page=name), running(name, api) as (page, _):
                page.number_input(key=f"{key}_jump").set_value(8).run()
                self.assertFalse(page.exception)
                self.assertEqual(page.dataframe[-1].value.iloc[0]["Описание"], "Работа 141")
                page.selectbox(key=selection).set_value(2).run()
                self.assertEqual(page.session_state[f"{key}_page"], 1)
                self.assertTrue(any(path == "/requests/2/works" and params["page"] == 1 for path, params in api.calls))

    def test_dispatch_can_assign_technician_after_100(self):
        def queue(**kwargs):
            return {"request_id": 1} if "json" in kwargs else collection([card()])(**kwargs)
        api = FakeApi(**{
            "/dispatch/queue": collection([card()]), "/requests/1/assign": queue,
            "/dispatch/technicians": collection([{"employee_id": i, "full_name": f"Техник {i:03}", "email": f"tech{i}@test.example"} for i in range(1, 152)]),
        })
        with running("dispatch", api) as (page, _):
            page.selectbox(key="dispatch_list_selection").set_value(1).run()
            page.number_input(key="dispatch_technician_1_jump").set_value(8).run()
            page.selectbox(key="dispatch_technician_1_selection").set_value(151).run()
            next(button for button in page.button if button.label == "Назначить техника").click().run()
            self.assertFalse(page.exception)
            writes = [kwargs["json"] for path, kwargs in api.calls if path == "/requests/1/assign"]
            self.assertEqual(writes, [{"technician_id": 151}])

    def test_every_report_and_employee_selector_can_reach_later_pages(self):
        row = dict(card(), unknown_cancellations=0, refreshed_at="2026-12-19T10:00:00Z")
        rows = [dict(row, request_id=i) for i in range(1, 152)]
        reports = ("categories", "equipment", "workload", "technicians", "monthly", "closed-durations", "category-summary", "employee-requests")
        handlers = {f"/reports/{name}": collection(rows) for name in reports}
        handlers["/reports/request-cards"] = collection(rows)
        handlers["/reports/employees"] = collection([{"employee_id": i, "full_name": f"Сотрудник {i:03}", "email": f"e{i}@test.example"} for i in range(1, 152)])
        api = FakeApi(**handlers)
        with running("reports", api) as (page, _):
            page.number_input(key="report_employee_choice_jump").set_value(8).run()
            page.selectbox(key="report_employee_choice_selection").set_value(151).run()
            for report in reports:
                key = "report_" + report.replace("-", "_")
                page.number_input(key=f"{key}_jump").set_value(8).run()
                self.assertFalse(page.exception)
                calls = [params for path, params in api.calls if path == f"/reports/{report}"]
                self.assertEqual(calls[-1]["page"], 8)
            page.number_input(key="reports_card_jump").set_value(8).run()
            self.assertEqual(page.session_state["report_workload_page"], 8)
            page.date_input[0].set_value(date(2026, 2, 1)).run()
            self.assertFalse(page.exception)
            self.assertEqual(page.session_state["report_workload_page"], 1)
            self.assertEqual(page.session_state["report_monthly_page"], 1)

    def test_deleted_last_page_and_page_size_changes_are_clamped(self):
        rows = [{"id": i} for i in range(1, 22)]
        api = FakeApi(**{"/items": collection(rows)})
        with patch("requests.sessions.Session.request"):
            page = AppTest.from_string(
                "import streamlit as st\nfrom ui import api_list\n"
                "rows = api_list(st.session_state['client'], '/items', {}, 'items')\n"
                "st.selectbox('Запись', [row['id'] for row in rows], index=None, key='items_selection')\n"
                "st.dataframe(rows)\n", default_timeout=20,
            )
            page.session_state["client"] = api
            page.run()
            page.button(key="items_next").click().run()
            page.selectbox(key="items_selection").set_value(21).run()
            rows.pop()
            page.run()
            self.assertFalse(page.exception)
            self.assertEqual(page.session_state["items_page"], 1)
            self.assertIsNone(page.selectbox(key="items_selection").value)
            page.selectbox(key="items_size").set_value(10).run()
            page.button(key="items_next").click().run()
            page.selectbox(key="items_size").set_value(50).run()
            self.assertEqual(page.session_state["items_page"], 1)
            rows.clear()
            page.run()
            self.assertFalse(page.exception)
            self.assertEqual(page.session_state["items_page"], 1)


if __name__ == "__main__":
    unittest.main()
