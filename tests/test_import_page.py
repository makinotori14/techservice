import io
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import streamlit as st
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "app" / "pages" / "import_requests.py"
# Те же пути импорта, что при запуске Streamlit app/main.py.
sys.path.insert(0, str(ROOT / "app"))
import db
import request_import

from api_client import BasicCredentials
import session


EMPLOYEE = {"employee_id": 1, "department_id": 1, "full_name": "Тестовый сотрудник",
            "email": "test@example.com", "can_assign": True, "can_repair": False,
            "is_active": True}




class ImportPageTests(unittest.TestCase):
    def setUp(self):
        settings = patch.object(db, "db_settings", return_value={})
        settings.start()
        self.addCleanup(settings.stop)

    def page(self, employee=None):
        page = AppTest.from_file(str(PAGE), default_timeout=15)
        if employee is not None:
            page.session_state["employee"] = {"employee_id": 1, **employee}
            page.session_state["username"] = "test@example.com"
            page.session_state["authentication_status"] = True
        return page

    def test_requires_logged_in_employee(self):
        page = self.page().run()
        self.assertFalse(page.exception)
        self.assertEqual(len(page.error), 1)
        self.assertFalse(page.get("download_button"))
        self.assertFalse(page.get("file_uploader"))

    def test_requires_dispatcher(self):
        page = self.page({"can_assign": False}).run()
        self.assertFalse(page.exception)
        self.assertEqual(len(page.error), 1)
        self.assertFalse(page.get("download_button"))
        self.assertFalse(page.get("file_uploader"))

    def test_dispatcher_can_download_example_and_select_csv(self):
        with patch("streamlit.download_button", wraps=st.download_button) as download:
            page = self.page({"can_assign": True}).run()
        self.assertFalse(page.exception)
        self.assertFalse(page.error)
        self.assertEqual(page.title[0].value, "Импорт заявок")
        self.assertEqual(download.call_args.args[0], "Скачать шаблон")
        self.assertEqual(download.call_args.kwargs["data"], (ROOT / "data" / "requests_example.csv").read_bytes())
        self.assertEqual(download.call_args.kwargs["file_name"], "requests_example.csv")
        self.assertEqual(len(page.get("file_uploader")), 1)
        self.assertFalse(page.info)

    def test_upload_only_previews_without_writing(self):
        content = (ROOT / "data" / "requests_example.csv").read_bytes()
        with (
            patch("streamlit.file_uploader", return_value=io.BytesIO(content)) as upload,
            patch.object(request_import, "import_requests") as backend,
            patch("psycopg.connect") as connect,
        ):
            page = self.page({"can_assign": True}).run()
        self.assertFalse(page.exception)
        self.assertFalse(page.error)
        self.assertEqual(upload.call_args.kwargs["type"], ["csv"])
        self.assertEqual(len(page.dataframe), 1)
        self.assertEqual(page.button[0].label, "Импортировать")
        backend.assert_not_called()
        connect.assert_not_called()

    def test_partial_import_has_collapsed_red_row_logs_and_does_not_repeat(self):
        result = {
            "accepted": [{"line": 2, "inventory_number": "DEMO-00004", "request_id": 123}],
            "rejected": [{"line": 3, "inventory_number": "DEMO-00005", "reason": "Оборудование не найдено."}],
        }
        with (
            patch("streamlit.file_uploader", return_value=io.BytesIO((ROOT / "data" / "requests_example.csv").read_bytes())),
            patch.object(request_import, "import_requests", return_value=result) as backend,
            patch("psycopg.connect"),
        ):
            page = self.page({"can_assign": True}).run()
            page.button[0].click().run()
            self.assertFalse(page.exception)
            self.assertTrue(page.button[0].disabled)
            self.assertIn("Принято заявок: 1. Отклонено строк: 1.", page.success[0].value)
            self.assertEqual(page.expander[0].label, "Ошибки импорта (1)")
            self.assertFalse(page.expander[0].proto.expanded)
            self.assertEqual(page.expander[0].error[0].value, "Строка 3: Оборудование не найдено.")
            page.run()
            self.assertTrue(page.button[0].disabled)
            self.assertEqual(len(page.success), 1)
            backend.assert_called_once()
            self.assertEqual(backend.call_args.args[2:], (1, "test@example.com"))

    def test_invalid_csv_errors_are_hidden_in_expander(self):
        with patch("streamlit.file_uploader", return_value=io.BytesIO(b"invalid")):
            page = self.page({"can_assign": True}).run()
        self.assertFalse(page.exception)
        self.assertFalse(page.button)
        self.assertFalse(page.expander[0].proto.expanded)
        self.assertIn("Неверные заголовки", page.expander[0].error[0].value)

    def test_denied_import_is_logged_without_success(self):
        with (
            patch("streamlit.file_uploader", return_value=io.BytesIO((ROOT / "data" / "requests_example.csv").read_bytes())),
            patch.object(request_import, "import_requests", side_effect=request_import.ImportPermissionError("Права отозваны.")),
            patch("psycopg.connect"),
        ):
            page = self.page({"can_assign": True}).run()
            page.button[0].click().run()
        self.assertFalse(page.exception)
        self.assertFalse(page.success)
        self.assertFalse(page.expander[0].proto.expanded)
        self.assertEqual(page.expander[0].error[0].value, "Права отозваны.")

    def test_navigation_only_offers_import_to_dispatcher(self):
        for can_assign in (False, True):
            with self.subTest(can_assign=can_assign):
                api = FakeApi(**{"/auth/me": dict(EMPLOYEE, can_assign=can_assign)})
                with (
                    patch("session.get_client", return_value=api),
                    patch("requests.sessions.Session.request") as http,
                    patch("streamlit.navigation") as navigation,
                ):
                    page = AppTest.from_file(str(ROOT / "app" / "main.py"), default_timeout=20)
                    page.session_state[session.CREDENTIALS_KEY] = BasicCredentials(
                        email="test@example.com", password="x"
                    )
                    page.run()
                self.assertFalse(page.exception)
                titles = [entry.title for entry in navigation.call_args.args[0]]
                self.assertEqual("Импорт заявок" in titles, can_assign)
                if can_assign:
                    self.assertEqual(titles.index("Импорт заявок"), titles.index("Диспетчерская") + 1)
                http.assert_not_called()


class FakeApi:
    def __init__(self, **handlers):
        self.handlers = handlers
        self.calls = []

    def get(self, path, params=None):
        self.calls.append((path, params))
        return self.handlers[path]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def close(self):
        pass


FakeApi.can_assign = False

