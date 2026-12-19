"""Сессия и вход через API: хранение учётных данных, выход, ошибки."""

import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import requests
import jwt
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

from api_client import ApiClient, ApiError, BearerCredentials  # noqa: E402
import session  # noqa: E402


class FakeAuthClient:
    """Подмена ApiClient при входе: без сети."""

    result = {"employee_id": 7, "department_id": 2, "full_name": "Тест Тестов",
              "email": "person@test.example", "can_assign": True, "can_repair": False,
              "is_active": True}
    reject = False

    def __init__(self, settings=None, credentials=None):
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

    def post(self, path, json=None):
        if FakeAuthClient.reject:
            raise ApiError("Неверная почта или пароль.", status_code=401)
        if path == "/auth/logout":
            return None
        assert path == "/auth/login"
        return {"access_token": "a" * 64, "employee": dict(self.result), "expires_at": "2026-12-20T12:00:00Z"}

    def close(self):
        pass


def clean_state():
    session.st.session_state.clear()
    FakeAuthClient.reject = False
    FakeAuthClient.last_credentials = None


def fake_authenticator():
    auth = Mock()
    auth.authentication_controller.authentication_model.credentials = {"usernames": {}}
    auth.cookie_controller.get_cookie.return_value = None
    return auth


class SessionTests(unittest.TestCase):
    def setUp(self):
        clean_state()
        self.addCleanup(clean_state)
        self.auth = fake_authenticator()
        factory = patch("session.get_authenticator", return_value=self.auth)
        factory.start()
        self.addCleanup(factory.stop)

    def encoded_header(self, credentials):
        client = ApiClient(credentials=credentials)
        self.addCleanup(client.close)
        request = client._session.prepare_request(
            requests.Request("GET", "http://backend:8000/auth/me")
        )
        return request.headers["Authorization"]

    def test_login_stores_credentials_and_profile(self):
        with patch("session.ApiClient", FakeAuthClient):
            session.login(" PERSON@Test.Example ", "пароль")
        credentials = session.st.session_state[session.CREDENTIALS_KEY]
        self.assertIsInstance(credentials, BearerCredentials)
        self.assertEqual(self.encoded_header(credentials), "Bearer " + "a" * 64)
        self.assertNotIn("пароль", repr(credentials))
        self.assertNotIn("пароль", repr(dict(session.st.session_state)))
        self.assertTrue(session.st.session_state[session.PENDING_KEY])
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
        with patch("session.get_client", return_value=FakeAuthClient()):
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

    def test_cookie_restore_is_verified_by_backend(self):
        self.auth.cookie_controller.get_cookie.return_value = {"username": "a" * 64}
        with patch("session.ApiClient", FakeAuthClient):
            session.restore(self.auth)
        self.assertIsInstance(FakeAuthClient.last_credentials, BearerCredentials)
        self.assertEqual(session.st.session_state[session.EMPLOYEE_KEY]["employee_id"], 7)
        self.auth.authentication_controller.login.assert_called_once_with(token={"username": "a" * 64})

    def test_revoked_cookie_cannot_authenticate_offline(self):
        self.auth.cookie_controller.get_cookie.return_value = {"username": "a" * 64}
        FakeAuthClient.reject = True
        with patch("session.ApiClient", FakeAuthClient), self.assertRaises(ApiError):
            session.restore(self.auth)
        self.assertNotIn(session.CREDENTIALS_KEY, session.st.session_state)
        self.auth.authentication_controller.login.assert_not_called()

    def test_invalid_or_logged_out_cookie_is_not_used(self):
        self.auth.cookie_controller.get_cookie.return_value = {"username": "person@example.com"}
        session.restore(self.auth)
        self.auth.cookie_controller.delete_cookie.assert_called_once()
        session.st.session_state["logout"] = True
        self.auth.cookie_controller.get_cookie.reset_mock()
        session.restore(self.auth)
        self.auth.cookie_controller.get_cookie.assert_not_called()


class LoginPageTests(unittest.TestCase):
    def setUp(self):
        clean_state()
        self.addCleanup(clean_state)
        factory = patch("session.get_authenticator", return_value=fake_authenticator())
        factory.start()
        self.addCleanup(factory.stop)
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


class AuthenticatorLibraryTests(unittest.TestCase):
    def setUp(self):
        clean_state()
        self.addCleanup(clean_state)

    def test_real_library_cookie_restores_only_after_api_verification(self):
        key = "test-secret-" * 4
        with (
            patch.object(session.st, "secrets", {"auth": {"cookie_key": key}}),
            patch("streamlit_authenticator.models.cookie_model.stx.CookieManager") as manager,
            patch("session.ApiClient", FakeAuthClient),
        ):
            auth = session.init_authenticator()
            session.login("person@test.example", "пароль")
            self.assertTrue(session.st.session_state["authentication_status"])
            auth.cookie_controller.set_cookie()
            encoded = manager.return_value.set.call_args.args[1]
            cookie = jwt.decode(encoded, key, algorithms=["HS256"])
            self.assertEqual(cookie["username"], "a" * 64)
            self.assertNotIn("пароль", str(cookie))
            session.st.session_state.clear()
            restored = session.init_authenticator()
            with patch.object(session.st, "context", SimpleNamespace(cookies={session.COOKIE_NAME: encoded})):
                session.restore(restored)
            self.assertTrue(session.st.session_state["authentication_status"])
            self.assertEqual(session.st.session_state[session.EMPLOYEE_KEY]["employee_id"], 7)
            self.assertIsInstance(session.st.session_state[session.CREDENTIALS_KEY], BearerCredentials)


if __name__ == "__main__":
    unittest.main()
