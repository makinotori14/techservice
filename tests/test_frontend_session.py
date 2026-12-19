"""Сессия и вход через API: хранение учётных данных, выход, ошибки."""

import base64
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

from api_client import ApiClient, ApiError, BasicCredentials  # noqa: E402
import session  # noqa: E402


class FakeAuthClient:
    """Подмена ApiClient при входе: без сети."""

    result = {"employee_id": 7, "department_id": 2, "full_name": "Тест Тестов",
              "email": "person@test.example", "can_assign": True, "can_repair": False,
              "is_active": True}
    reject = False

    def __init__(self, settings=None, credentials=None):
        if credentials is None:
            raise AssertionError("Вход должен передавать credentials")
        FakeAuthClient.last_credentials = credentials

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get(self, path, params=None):
        assert path == "/auth/me", path
        if FakeAuthClient.reject:
            raise ApiError("Неверная почта или пароль.", status_code=401)
        return dict(FakeAuthClient.result)

    def close(self):
        pass


def clean_state():
    session.st.session_state.clear()
    FakeAuthClient.reject = False
    FakeAuthClient.last_credentials = None


class SessionTests(unittest.TestCase):
    def setUp(self):
        clean_state()
        self.addCleanup(clean_state)

    def encoded_header(self, credentials):
        client = ApiClient(credentials=credentials)
        self.addCleanup(client.close)
        request = client._session.prepare_request(
            requests.Request("GET", "http://backend:8000/auth/me")
        )
        return base64.b64decode(request.headers["Authorization"].split(" ", 1)[1]).decode()

    def test_login_stores_credentials_and_profile(self):
        with patch("session.ApiClient", FakeAuthClient):
            session.login(" PERSON@Test.Example ", "пароль")
        credentials = session.st.session_state[session.CREDENTIALS_KEY]
        self.assertIsInstance(credentials, BasicCredentials)
        # Почта нормализуется в заголовке Basic, пароль не виден в repr.
        self.assertEqual(self.encoded_header(credentials), "person@test.example:пароль")
        self.assertNotIn("пароль", repr(credentials))
        profile = session.st.session_state[session.EMPLOYEE_KEY]
        self.assertEqual(profile["employee_id"], 7)
        self.assertEqual(profile["full_name"], "Тест Тестов")
        self.assertTrue(profile["can_assign"])

    def test_login_error_does_not_store_credentials(self):
        FakeAuthClient.reject = True
        with patch("session.ApiClient", FakeAuthClient):
            with self.assertRaises(ApiError) as error:
                session.login("person@test.example", "wrong")
        self.assertEqual(error.exception.status_code, 401)
        self.assertNotIn(session.CREDENTIALS_KEY, session.st.session_state)
        self.assertNotIn(session.EMPLOYEE_KEY, session.st.session_state)

    def test_get_client_without_login_is_rejected_locally(self):
        with self.assertRaises(ApiError) as error:
            session.get_client()
        self.assertEqual(error.exception.status_code, 401)
        self.assertFalse(error.exception.outcome_unknown)

    def test_logout_clears_session(self):
        with patch("session.ApiClient", FakeAuthClient):
            session.login("person@test.example", "пароль")
        session.logout()
        self.assertNotIn(session.CREDENTIALS_KEY, session.st.session_state)
        self.assertNotIn(session.EMPLOYEE_KEY, session.st.session_state)

    def test_refresh_updates_profile(self):
        with patch("session.ApiClient", FakeAuthClient):
            session.login("person@test.example", "пароль")
        FakeAuthClient.result = dict(FakeAuthClient.result, can_repair=True)
        client = FakeAuthClient(None, FakeAuthClient.last_credentials)
        with patch.object(session, "get_client", return_value=client):
            profile = session.refresh_employee()
        self.assertTrue(profile["can_repair"])
        self.assertTrue(session.st.session_state[session.EMPLOYEE_KEY]["can_repair"])

    def test_report_error_warns_on_unknown_write_outcome(self):
        session.report_error(ApiError("Сбой сети.", outcome_unknown=True))
        session.report_error(ApiError("Отказано в доступе.", status_code=403))


class LoginPageTests(unittest.TestCase):
    def setUp(self):
        clean_state()
        self.addCleanup(clean_state)
        self.auth_patch = patch("session.ApiClient", FakeAuthClient)
        self.auth_patch.start()
        self.addCleanup(self.auth_patch.stop)
        http_patch = patch("requests.sessions.Session.request")
        self.http = http_patch.start()
        self.addCleanup(http_patch.stop)

    def run_page(self):
        from streamlit.testing.v1 import AppTest

        page = AppTest.from_file(str(ROOT / "app" / "pages" / "auth.py"), default_timeout=15)
        page.run()
        return page

    def test_form_renders_and_empty_submission_is_reported(self):
        page = self.run_page()
        self.assertFalse(page.exception)
        self.assertEqual(page.title[0].value, "Техсервис")
        page.text_input[0].set_value("  ")
        page.text_input[1].set_value("")
        page.button[0].click().run()
        self.assertEqual(len(page.error), 1)

    def test_wrong_password_shows_backend_message_without_http(self):
        FakeAuthClient.reject = True
        page = self.run_page()
        page.text_input[0].set_value("person@test.example")
        page.text_input[1].set_value("wrong")
        page.button[0].click().run()
        self.assertFalse(page.exception)
        self.assertIn("Неверная почта или пароль.", [error.value for error in page.error])
        self.assertNotIn(session.CREDENTIALS_KEY, page.session_state)
        self.http.assert_not_called()

    def test_successful_login_stores_credentials(self):
        page = self.run_page()
        page.text_input[0].set_value("person@test.example")
        page.text_input[1].set_value("пароль")
        page.button[0].click().run()
        self.assertFalse(page.exception)
        self.assertFalse(page.error)
        self.assertIn(session.CREDENTIALS_KEY, page.session_state)
        self.assertIn(session.EMPLOYEE_KEY, page.session_state)
        self.http.assert_not_called()


if __name__ == "__main__":
    unittest.main()
