from collections import deque
import base64
import hashlib
from datetime import datetime, timezone
import unittest
from unittest.mock import MagicMock, patch

import bcrypt
import psycopg
from fastapi.testclient import TestClient

from backend.auth import current_employee
from backend.db import get_db
from backend.main import app
from backend.schemas import Employee


class BackendTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.password_hash = bcrypt.hashpw(b"test-password", bcrypt.gensalt(rounds=4)).decode()

    def setUp(self):
        self.employee = Employee(
            employee_id=1, department_id=1, full_name="Заявитель", email="person@test.example",
            can_assign=False, can_repair=False, is_active=True,
        )
        self.auth_row = dict(self.employee.model_dump(), password_hash=self.password_hash)
        self.locked_employee = None
        self.results = deque()
        self.queries = []
        self.db = MagicMock()
        self.db.execute.side_effect = self.execute
        app.dependency_overrides[get_db] = lambda: self.db
        app.dependency_overrides[current_employee] = lambda: self.employee
        self.addCleanup(app.dependency_overrides.clear)
        self.client = TestClient(app)
        self.token = "a" * 64
        self.client.headers["Authorization"] = "Bearer " + self.token
        self.addCleanup(self.client.close)

    def execute(self, statement, params=()):
        text = statement if isinstance(statement, str) else statement.as_string()
        self.queries.append((text, params))
        if "FOR NO KEY UPDATE" in text:
            data = self.employee.model_dump() if self.locked_employee is None else self.locked_employee
        elif "set_config(" in text:
            data = {"set_config": str(self.employee.employee_id)}
        elif "password_hash FROM employees" in text:
            data = self.auth_row
        elif text.strip() == "SELECT 1":
            data = {"value": 1}
        else:
            if not self.results:
                raise AssertionError(f"Неожиданный SQL: {text}")
            data = self.results.popleft()
        if isinstance(data, Exception):
            raise data
        cursor = MagicMock()
        cursor.fetchone.return_value = data
        cursor.fetchall.return_value = data
        return cursor

    def dispatcher(self):
        self.employee = self.employee.model_copy(update={"can_assign": True})

    def technician(self):
        self.employee = self.employee.model_copy(update={"can_repair": True})

    def card(self, **updates):
        return dict(
            request_id=5, status="NEW", priority="MEDIUM", description="Не включается",
            created_at=datetime.now(timezone.utc), inventory_number="TEST-1", model_name="Модель",
            equipment_type="Компьютер", building="А", room_number="101", category="Поломка",
            reporter_id=1, reporter="Заявитель", dispatcher_id=None, dispatcher=None,
            technician_id=None, technician=None, outcome=None, conclusion=None,
            completed_at=None, close_hours=None,
        ) | updates

    def test_missing_auth_rejected_before_database(self):
        for path in ("/equipment", "/requests", "/auth/me", "/reports/monthly", "/health/db"):
            with self.subTest(path=path):
                response = self.client.get(path, headers={"Authorization": ""})
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.headers["www-authenticate"], "Bearer")
        self.assertEqual(self.queries, [])

    def test_invalid_stored_hash_is_not_server_error(self):
        self.auth_row["password_hash"] = "invalid"
        response = self.client.post("/auth/login", json={"email": self.employee.email, "password": "test-password"})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.headers["www-authenticate"], "Bearer")

    def test_login_rejects_wrong_password_inactive_and_unknown_employee(self):
        valid_row = self.auth_row
        for row, password in (
            (valid_row, "wrong-password"),
            (dict(valid_row, is_active=False), "test-password"),
            (None, "test-password"),
        ):
            with self.subTest(row=row, password=password):
                self.auth_row = row
                response = self.client.post("/auth/login", json={"email": self.employee.email, "password": password})
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.headers["www-authenticate"], "Bearer")
                self.assertNotIn("access_token", response.json())
        self.assertFalse(any("INSERT INTO auth_sessions" in text for text, _ in self.queries))

    def test_login_returns_opaque_token_and_stores_only_hash(self):
        self.results.extend([{}, {"expires_at": datetime(2026, 12, 20, tzinfo=timezone.utc)}])
        response = self.client.post("/auth/login", headers={"Authorization": ""}, json={"email": "person@test.example", "password": "test-password"})
        self.assertEqual(response.status_code, 200, response.text)
        token = response.json()["access_token"]
        self.assertEqual(len(token), 64)
        self.assertEqual(self.queries[-1][1][0], hashlib.sha256(token.encode()).hexdigest())
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertNotIn("password", response.text)

    def test_login_accepts_utf8_password(self):
        password = "пароль"
        self.auth_row["password_hash"] = bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=4)).decode()
        self.results.extend([{}, {"expires_at": datetime(2026, 12, 20, tzinfo=timezone.utc)}])
        response = self.client.post("/auth/login", json={"email": self.employee.email, "password": password})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn(password, response.text)

    def test_basic_and_malformed_bearer_rejected_before_database(self):
        basic = "Basic " + base64.b64encode(b"person@test.example:test-password").decode()
        for header in (basic, "Basic !!!", "Bearer", "Bearer nope", "Bearer " + "A" * 64):
            for method, path in (("GET", "/auth/me"), ("POST", "/auth/logout"), ("POST", "/requests/5/cancel")):
                with self.subTest(header=header, path=path):
                    response = self.client.request(method, path, headers={"Authorization": header})
                    self.assertEqual(response.status_code, 401)
                    self.assertEqual(response.headers["www-authenticate"], "Bearer")
        self.assertEqual(self.queries, [])

    def test_browser_cookie_does_not_replace_bearer_token(self):
        response = self.client.post("/requests/5/cancel", headers={
            "Authorization": "", "Origin": "https://untrusted.example",
            "Cookie": "techservice_api_auth=" + self.token,
        })
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.queries, [])

    def test_bearer_session_profile_and_logout(self):
        del app.dependency_overrides[current_employee]
        self.results.extend([self.employee.model_dump(), self.employee.model_dump(), {}])
        response = self.client.get("/auth/me")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), self.employee.model_dump())
        self.assertEqual(self.queries[-1][1], (hashlib.sha256(self.token.encode()).hexdigest(),))
        self.assertEqual(self.client.post("/auth/logout").status_code, 204)
        self.assertIn("DELETE FROM auth_sessions", self.queries[-1][0])
        self.assertEqual(self.queries[-1][1], (hashlib.sha256(self.token.encode()).hexdigest(),))

    def test_unknown_or_expired_bearer_session_is_rejected(self):
        del app.dependency_overrides[current_employee]
        self.results.append(None)
        response = self.client.get("/auth/me")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.headers["www-authenticate"], "Bearer")

    def test_openapi_advertises_only_bearer_authentication(self):
        schema = self.client.get("/openapi.json").json()
        self.assertEqual(schema["components"]["securitySchemes"], {
            "HTTPBearer": {"type": "http", "scheme": "bearer"},
        })
        self.assertNotIn("security", schema["paths"]["/auth/login"]["post"])
        self.assertEqual(schema["paths"]["/auth/me"]["get"]["security"], [{"HTTPBearer": []}])

    def test_role_guards(self):
        for path in ("/dispatch/queue", "/dispatch/technicians", "/repairs", "/employees", "/requests?scope=all"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 403)
        response = self.client.post("/references/departments", json={"name": "Отдел"})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(any("INSERT" in text for text, _ in self.queries))

    def test_roles_rechecked_under_lock_before_write(self):
        self.dispatcher()
        self.locked_employee = self.employee.model_copy(update={"can_assign": False}).model_dump()
        self.assertEqual(self.client.post("/references/departments", json={"name": "Отдел"}).status_code, 403)
        self.assertTrue(any("FOR NO KEY UPDATE" in text for text, _ in self.queries))

    def test_dispatcher_cannot_cancel_on_behalf_of_reporter(self):
        self.dispatcher()
        card = self.card()
        card["reporter_id"] = 999
        self.results.append(card)
        self.assertEqual(self.client.post("/requests/5/cancel").status_code, 404)

    def test_request_creation_uses_authenticated_actor_and_database_default(self):
        self.results.append({"request_id": 5})
        response = self.client.post("/requests", json={
            "equipment_id": 2, "fault_category_id": 3, "description": " Не включается ",
        })
        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.queries[-1][1], (1, 2, 3, "Не включается", None))
        response = self.client.post("/requests", json={
            "equipment_id": 2, "fault_category_id": 3, "description": "Поломка", "reporter_id": 999,
        })
        self.assertEqual(response.status_code, 422)

    def test_unassigned_technician_cannot_add_work(self):
        self.technician()
        self.results.append(self.card())
        response = self.client.post("/requests/5/works", json={
            "work_kind": "TEST", "description": "Проверка", "duration_minutes": 1,
        })
        self.assertEqual(response.status_code, 404)

    def test_pagination_filters_and_sorting_are_in_sql(self):
        self.results.extend([{"total": 50}, []])
        response = self.client.get("/requests?page=2&page_size=10&priority=HIGH&sort_by=priority")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"items": [], "total": 50, "page": 2, "page_size": 10})
        text, params = self.queries[-1]
        self.assertIn("LIMIT %(page_limit)s OFFSET %(page_offset)s", text)
        self.assertIn("CASE priority", text)
        self.assertEqual(params["page_offset"], 10)
        self.assertEqual(params["employee_id"], 1)
        self.assertEqual(params["priority"], "HIGH")

    def test_query_and_body_validation(self):
        for path in (
            "/requests?page=0", "/equipment?page_size=101", "/requests?sort_by=request_id;DROP TABLE employees",
            "/requests?status=INVALID", "/requests?date_from=2026-02-01&date_to=2026-01-01",
            "/requests/0", "/equipment/-1", "/reports/monthly?date_from=2026-02-01&date_to=2026-01-01",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 422)
        self.technician()
        self.assertEqual(self.client.post("/requests/5/works", json={
            "work_kind": "TEST", "description": " ", "duration_minutes": 0,
        }).status_code, 422)

    def test_password_validation_does_not_echo_secret(self):
        self.dispatcher()
        password = "sensitive-password-" * 10
        response = self.client.put("/employees/3/password", json={"password": password})
        self.assertEqual(response.status_code, 422)
        self.assertNotIn(password, response.text)
        response = self.client.put("/employees/3/password", json={"password": "valid", "extra": "secret"})
        self.assertEqual(response.status_code, 422)
        self.assertNotIn('"input"', response.text)

    def test_database_errors_are_safe_http_errors(self):
        for error, status in (
            (psycopg.errors.UniqueViolation("sensitive"), 409),
            (psycopg.errors.ForeignKeyViolation("sensitive"), 409),
            (psycopg.errors.CheckViolation("sensitive"), 422),
            (psycopg.OperationalError("password=sensitive"), 503),
            (psycopg.errors.InsufficientPrivilege("sensitive"), 503),
        ):
            with self.subTest(status=status, error=type(error).__name__):
                self.results.append(error)
                response = self.client.get("/equipment/1")
                self.assertEqual(response.status_code, status)
                self.assertNotIn("sensitive", response.text)

    def test_failed_commit_is_not_reported_as_success(self):
        def failing_commit():
            yield self.db
            raise psycopg.OperationalError("commit failed, password=sensitive")

        app.dependency_overrides[get_db] = failing_commit
        self.results.extend([{"total": 0}, []])
        response = self.client.get("/equipment")
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("sensitive", response.text)

    def test_missing_database_configuration_fails_before_connecting(self):
        with (
            patch("backend.db.load_dotenv"),
            patch.dict("os.environ", {}, clear=True),
            patch("backend.db.ConnectionPool") as pool,
        ):
            with self.assertRaises(KeyError):
                with TestClient(app):
                    pass
            pool.assert_not_called()

    def csv(self):
        return b"inventory_number;category;reporter_email;description;priority\nTEST-1;Fault;person@test.example;Broken;\n"

    def test_preview_can_read_rows_after_100_and_rejects_bad_pagination(self):
        self.dispatcher()
        content = self.csv().splitlines(keepends=True)[0] + self.csv().splitlines(keepends=True)[1] * 151
        response = self.client.post(
            "/imports/requests/preview?page=6&page_size=20", files={"file": ("requests.csv", content)},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["total"], 151)
        self.assertEqual(response.json()["rows"][0]["line"], 102)
        self.assertEqual(len(response.json()["rows"]), 20)
        self.assertEqual(self.client.post("/imports/requests/preview?page_size=101", files={"file": ("requests.csv", content)}).status_code, 422)
        self.assertEqual(self.queries, [])

    def test_reference_details_and_search_queries_are_parameterized(self):
        self.results.append({"id": 151, "name": "Отдел"})
        self.assertEqual(self.client.get("/references/departments/151").json(), {"id": 151, "name": "Отдел"})
        self.assertEqual(self.queries[-1][1], (151,))
        self.results.extend([{"total": 0}, []])
        response = self.client.get("/references/departments?search=O%27Brien&page=2")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.queries[-1][1]["search"], "O'Brien")
        self.assertNotIn("O'Brien", self.queries[-1][0])

    def test_import_access_validation_size_and_template(self):
        self.assertEqual(self.client.post("/imports/requests", files={"file": ("requests.csv", self.csv())}).status_code, 403)
        self.dispatcher()
        self.assertEqual(self.client.get("/imports/requests/template").status_code, 200)
        for content, status in ((b"invalid", 422), (b"\xff", 422), (b"x" * (5 * 1024 * 1024 + 1), 413)):
            with self.subTest(status=status):
                self.assertEqual(self.client.post("/imports/requests/preview", files={"file": ("requests.csv", content)}).status_code, status)


if __name__ == "__main__":
    unittest.main()
