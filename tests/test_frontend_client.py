"""HTTP-клиент: контракт пагинации, авторизация и безопасная обработка ошибок."""

import base64
from datetime import date
import json
import unittest
from unittest.mock import Mock, patch

import requests

from app.api_client import ApiClient, ApiError, ApiPage, BasicCredentials
from app.config import ApiSettings


def response(status=200, payload=None, content=None):
    result = requests.Response()
    result.status_code = status
    result._content = content if content is not None else json.dumps(payload).encode()
    result._content_consumed = True
    result.close = Mock()
    return result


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

    def test_csv_upload_and_template_download(self):
        self.session.request.return_value = response(payload={"total": 1, "rows": []})
        self.client.upload("/imports/requests/preview", b"csv-content", filename="example.csv")
        self.assertEqual(self.session.request.call_args.kwargs["files"], {"file": ("example.csv", b"csv-content", "text/csv")})
        self.client.upload("/imports/requests/preview", b"csv-content", params={"page": 6, "page_size": 20})
        self.assertEqual(self.session.request.call_args.kwargs["params"], {"page": 6, "page_size": 20})
        self.session.request.return_value = response(content=b"template;columns\n")
        self.assertEqual(self.client.download("/imports/requests/template"), b"template;columns\n")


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


if __name__ == "__main__":
    unittest.main()
