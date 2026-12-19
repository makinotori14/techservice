"""Подготовка frontend: HTTP-клиент, конфигурация и навигация без Streamlit/БД."""

import base64
from datetime import date
import json
import os
import unittest
from unittest.mock import Mock, patch

import requests

from app.api_client import ApiClient, ApiError, ApiPage, BasicCredentials
from app.config import ApiSettings, api_settings
from app.navigation import available_pages


def response(status=200, payload=None, content=None):
    result = requests.Response()
    result.status_code = status
    result._content = content if content is not None else json.dumps(payload).encode()
    result._content_consumed = True
    result.close = Mock()
    return result


class ApiSettingsTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        dotenv = patch("app.config.load_dotenv")
        dotenv.start()
        self.addCleanup(dotenv.stop)

    def test_defaults_and_custom_host_port(self):
        self.assertEqual(api_settings(), ApiSettings())
        os.environ["BACKEND_PORT"] = "18000"
        self.assertEqual(api_settings().base_url, "http://localhost:18000")

    def test_explicit_url_and_timeouts(self):
        os.environ.update(BACKEND_URL="https://backend.example/api/", BACKEND_CONNECT_TIMEOUT="2.5", BACKEND_READ_TIMEOUT="45")
        settings = api_settings()
        self.assertEqual(settings.base_url, "https://backend.example/api")
        self.assertEqual(settings.timeout, (2.5, 45))

    def test_invalid_urls_do_not_echo_credentials(self):
        for value in (
            "", "backend:8000", "file:///secrets", "http://user:secret@backend", "http://@backend",
            "http://backend:99999", "http://backend:0", "http://backend?secret=value",
            "http://backend#secret", "http://bad host", "http://backend\\elsewhere",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError) as error:
                ApiSettings(base_url=value)
            self.assertNotIn("secret@", str(error.exception))

    def test_invalid_timeout_values(self):
        for value in ("", "invalid", "0", "-1", "nan", "inf"):
            with self.subTest(value=value):
                os.environ["BACKEND_READ_TIMEOUT"] = value
                with self.assertRaises(ValueError):
                    api_settings()


class ApiClientTests(unittest.TestCase):
    def setUp(self):
        self.session = Mock()
        self.session.headers = {}
        factory = patch("app.api_client.requests.Session", return_value=self.session)
        factory.start()
        self.addCleanup(factory.stop)
        self.client = ApiClient(ApiSettings(base_url="http://backend:8000", connect_timeout=2, read_timeout=35))
        self.addCleanup(self.client.close)

    def test_get_has_timeouts_no_redirects_and_normalized_filters(self):
        result = response(payload={"status": "ok"})
        self.session.request.return_value = result
        data = self.client.get("/equipment", params={"is_active": False, "date_from": date(2026, 1, 1), "unused": None})
        self.assertEqual(data, {"status": "ok"})
        self.session.request.assert_called_once_with(
            "GET", "http://backend:8000/equipment", params={"is_active": "false", "date_from": "2026-01-01"},
            json=None, files=None, timeout=(2, 35), allow_redirects=False,
        )
        result.close.assert_called_once()
        self.assertFalse(self.session.trust_env)

    def test_post_put_and_delete(self):
        for method in ("post", "put", "delete"):
            with self.subTest(method=method):
                self.session.request.return_value = response(204)
                if method == "delete":
                    data = self.client.delete("/references/departments/1")
                else:
                    data = getattr(self.client, method)("/references/departments", json={"name": "Новое"})
                self.assertIsNone(data)
                self.assertEqual(self.session.request.call_args.args[0], method.upper())

    def test_api_prefix_is_preserved(self):
        self.client.settings = ApiSettings(base_url="https://backend.example/api/")
        self.session.request.return_value = response(payload={})
        self.client.get("/auth/me")
        self.assertEqual(self.session.request.call_args.args[1], "https://backend.example/api/auth/me")

    def test_absolute_external_and_ambiguous_paths_are_rejected(self):
        for path in ("http://elsewhere/requests", "//elsewhere/requests", "requests", "/../requests", "/requests?x=1", "/requests#x", "/\\elsewhere"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.client.get(path)
        self.session.request.assert_not_called()

    def test_fastapi_errors_and_validation_are_readable(self):
        self.session.request.return_value = response(409, {"detail": "Заявка уже обработана."})
        with self.assertRaises(ApiError) as error:
            self.client.post("/requests/1/assign", json={"technician_id": 2})
        self.assertEqual(str(error.exception), "Заявка уже обработана.")
        self.assertEqual(error.exception.status_code, 409)
        self.assertFalse(error.exception.outcome_unknown)
        self.session.request.return_value = response(422, {"detail": [
            {"loc": ["body", "password"], "msg": "Слишком длинный пароль.", "input": "sensitive"},
        ]})
        with self.assertRaises(ApiError) as error:
            self.client.put("/employees/1/password", json={"password": "sensitive"})
        self.assertEqual(str(error.exception), "Слишком длинный пароль.")
        self.assertNotIn("sensitive", repr(error.exception))

    def test_html_server_errors_and_redirects_do_not_leak_details(self):
        for status in (302, 307, 401, 403, 404, 409, 413, 422, 500, 502, 503):
            with self.subTest(status=status):
                self.session.request.return_value = response(status, content=b"<html>password=sensitive</html>")
                with self.assertRaises(ApiError) as error:
                    self.client.get("/requests")
                self.assertEqual(error.exception.status_code, status)
                self.assertNotIn("sensitive", str(error.exception))

    def test_network_errors_do_not_retry_writes_or_leak_details(self):
        for exception in (requests.Timeout("sensitive"), requests.ConnectionError("sensitive"), requests.RequestException("sensitive")):
            with self.subTest(error=type(exception).__name__):
                self.session.request.reset_mock()
                self.session.request.side_effect = exception
                with self.assertRaises(ApiError) as error:
                    self.client.post("/requests", json={"description": "Поломка"})
                self.session.request.assert_called_once()
                self.assertTrue(error.exception.outcome_unknown)
                self.assertIsNone(error.exception.status_code)
                self.assertNotIn("sensitive", str(error.exception))

    def test_failed_get_is_not_marked_as_unknown_write(self):
        self.session.request.side_effect = requests.Timeout()
        with self.assertRaises(ApiError) as error:
            self.client.get("/health")
        self.assertFalse(error.exception.outcome_unknown)

    def test_server_failure_and_invalid_json_mark_write_result_unknown(self):
        for result in (response(502, content=b"bad gateway"), response(200, content=b"not-json")):
            with self.subTest(status=result.status_code):
                self.session.request.return_value = result
                with self.assertRaises(ApiError) as error:
                    self.client.post("/requests")
                self.assertTrue(error.exception.outcome_unknown)

    def test_pagination_contract(self):
        self.session.request.return_value = response(payload={"items": [{"request_id": 4}], "total": 22, "page": 2, "page_size": 10})
        page = self.client.get_page("/requests", params={"status": "NEW"}, page=2, page_size=10)
        self.assertIsInstance(page, ApiPage)
        self.assertEqual(page.items, [{"request_id": 4}])
        self.assertEqual(page.total_pages, 3)
        self.assertEqual(self.session.request.call_args.kwargs["params"], {"status": "NEW", "page": 2, "page_size": 10})

    def test_invalid_pagination_parameters(self):
        for kwargs in ({"page": 0}, {"page": True}, {"page_size": 101}, {"page_size": 0}, {"params": {"page": 2}}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.client.get_page("/requests", **kwargs)
        self.session.request.assert_not_called()

    def test_bad_pagination_payloads_are_rejected(self):
        for payload in (None, [], {}, {"items": [], "total": -1, "page": 1, "page_size": 20},
                        {"items": [], "total": 0, "page": True, "page_size": 20},
                        {"items": ["invalid"], "total": 1, "page": 1, "page_size": 20}):
            with self.subTest(payload=payload):
                self.session.request.return_value = response(payload=payload)
                with self.assertRaises(ApiError):
                    self.client.get_page("/requests")

    def test_csv_upload_and_template_download(self):
        self.session.request.return_value = response(payload={"total": 1, "rows": []})
        self.client.upload("/imports/requests/preview", b"csv-content", filename="example.csv")
        self.assertEqual(self.session.request.call_args.kwargs["files"], {"file": ("example.csv", b"csv-content", "text/csv")})
        self.client.upload("/imports/requests/preview", b"csv-content", params={"page": 6, "page_size": 20})
        self.assertEqual(self.session.request.call_args.kwargs["params"], {"page": 6, "page_size": 20})
        self.session.request.return_value = response(content=b"template;columns\n")
        self.assertEqual(self.client.download("/imports/requests/template"), b"template;columns\n")

    def test_context_manager_closes_session(self):
        with self.client:
            pass
        self.session.close.assert_called_once()


class ApiCredentialsTests(unittest.TestCase):
    def test_credentials_are_utf8_and_client_specific(self):
        credentials = BasicCredentials(email=" PERSON@Test.Example ", password="пароль")
        self.assertNotIn("пароль", repr(credentials))
        with ApiClient(ApiSettings(), credentials) as first, ApiClient(ApiSettings()) as second:
            request = first._session.prepare_request(requests.Request("GET", "http://localhost:8000/auth/me"))
            encoded = request.headers["Authorization"].split(" ", 1)[1]
            self.assertEqual(base64.b64decode(encoded).decode(), "person@test.example:пароль")
            request = second._session.prepare_request(requests.Request("GET", "http://localhost:8000/health"))
            self.assertNotIn("Authorization", request.headers)
            self.assertIsNot(first._session, second._session)

    def test_invalid_credentials(self):
        for email, password in (("", "valid"), ("invalid:name", "valid"), ("person@test.example", ""), ("person@test.example", "я" * 37)):
            with self.subTest(email=email), self.assertRaises(ValueError):
                BasicCredentials(email, password)


class FrontendNavigationTests(unittest.TestCase):
    def test_role_visibility_and_original_order(self):
        for can_assign in (False, True):
            for can_repair in (False, True):
                with self.subTest(can_assign=can_assign, can_repair=can_repair):
                    pages = available_pages({"can_assign": can_assign, "can_repair": can_repair})
                    titles = [page.title for page in pages]
                    self.assertEqual(titles[:3], ["Главная", "Оборудование", "Мои заявки"])
                    self.assertEqual(titles[-1], "Отчёты")
                    self.assertEqual("Диспетчерская" in titles, can_assign)
                    self.assertEqual("Импорт заявок" in titles, can_assign)
                    self.assertEqual("Справочники" in titles, can_assign)
                    self.assertEqual("Мои ремонты" in titles, can_repair)
                    self.assertEqual(sum(page.default for page in pages), 1)
                    if can_assign:
                        self.assertEqual(titles.index("Импорт заявок"), titles.index("Диспетчерская") + 1)


if __name__ == "__main__":
    unittest.main()
