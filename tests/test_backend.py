"""HTTP-контракт API и проверки доступа без подключения к PostgreSQL."""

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
        self.client.auth = ("person@test.example", "test-password")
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

    def test_public_health_and_openapi(self):
        self.assertEqual(self.client.get("/health").json(), {"status": "ok"})
        schema = self.client.get("/openapi.json").json()
        self.assertEqual(schema["components"]["securitySchemes"]["HTTPBasic"]["scheme"], "basic")
        self.assertIn("/imports/requests", schema["paths"])
        self.assertIn("/reports/monthly", schema["paths"])
        self.assertEqual(self.queries, [])

    def test_missing_auth_rejected_before_database(self):
        for path in ("/equipment", "/requests", "/auth/me", "/reports/monthly", "/health/db"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path, auth=None).status_code, 401)
        self.assertEqual(self.queries, [])

    def test_real_basic_auth_and_no_hash_in_response(self):
        del app.dependency_overrides[current_employee]
        response = self.client.get("/auth/me")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("password", response.text)
        self.assertEqual(self.client.get("/auth/me", auth=("person@test.example", "wrong")).status_code, 401)
        self.auth_row["is_active"] = False
        self.assertEqual(self.client.get("/auth/me").status_code, 401)
        self.auth_row = None
        self.assertEqual(self.client.get("/auth/me").status_code, 401)

    def test_invalid_stored_hash_is_not_server_error(self):
        del app.dependency_overrides[current_employee]
        self.auth_row["password_hash"] = "invalid"
        self.assertEqual(self.client.get("/auth/me").status_code, 401)

    def test_login_returns_opaque_token_and_stores_only_hash(self):
        self.results.extend([{}, {"expires_at": datetime(2026, 12, 20, tzinfo=timezone.utc)}])
        response = self.client.post("/auth/login", auth=None, json={"email": "person@test.example", "password": "test-password"})
        self.assertEqual(response.status_code, 200, response.text)
        token = response.json()["access_token"]
        self.assertEqual(len(token), 64)
        self.assertEqual(self.queries[-1][1][0], hashlib.sha256(token.encode()).hexdigest())
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertNotIn("password", response.text)

    def test_bearer_auth_reads_active_session_and_logout_deletes_it(self):
        del app.dependency_overrides[current_employee]
        self.results.append(self.employee.model_dump())
        response = self.client.get("/auth/me", auth=None, headers={"Authorization": "Bearer " + "a" * 64})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("s.expires_at > CURRENT_TIMESTAMP", self.queries[-1][0])
        self.results.extend([self.employee.model_dump(), {}])
        response = self.client.post("/auth/logout", auth=None, headers={"Authorization": "Bearer " + "a" * 64})
        self.assertEqual(response.status_code, 204, response.text)
        self.assertIn("DELETE FROM auth_sessions", self.queries[-1][0])
        self.results.append(None)
        self.assertEqual(self.client.get("/auth/me", auth=None, headers={"Authorization": "Bearer " + "a" * 64}).status_code, 401)

    def test_utf8_password_and_malformed_basic_header(self):
        del app.dependency_overrides[current_employee]
        password = "пароль"
        self.auth_row["password_hash"] = bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=4)).decode()
        header = "Basic " + base64.b64encode(f"person@test.example:{password}".encode()).decode()
        self.assertEqual(self.client.get("/auth/me", auth=None, headers={"Authorization": header}).status_code, 200)
        for header in ("Basic !!!", "Basic " + base64.b64encode(b"no-colon").decode(), "Bearer nope"):
            self.assertEqual(self.client.get("/auth/me", auth=None, headers={"Authorization": header}).status_code, 401)

    def test_cross_site_browser_writes_are_rejected(self):
        response = self.client.post("/requests/5/cancel", headers={"Origin": "https://untrusted.example"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.queries, [])
        self.results.extend([self.card(), {"request_id": 5}])
        self.assertEqual(self.client.post("/requests/5/cancel", headers={"Origin": "http://testserver"}).status_code, 200)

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

    def test_missing_records_and_other_employee_request_are_hidden(self):
        self.results.append(None)
        self.assertEqual(self.client.get("/requests/5").status_code, 404)
        card = self.card()
        card["reporter_id"] = 999
        self.results.append(card)
        self.assertEqual(self.client.get("/requests/5").status_code, 404)
        self.results.append(card)
        self.assertEqual(self.client.post("/requests/5/cancel").status_code, 404)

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

    def test_request_actions_call_business_functions(self):
        self.results.extend([self.card(), {"request_id": 5}])
        self.assertEqual(self.client.post("/requests/5/cancel").status_code, 200)
        self.dispatcher()
        self.results.extend([self.card(), {"request_id": 5}])
        self.assertEqual(self.client.post("/requests/5/assign", json={"technician_id": 7}).status_code, 200)
        self.assertEqual(self.queries[-1][1], (5, 1, 7))
        self.technician()
        card = self.card()
        card["technician_id"] = 1
        self.results.extend([card, {"work_id": 8}])
        self.assertEqual(self.client.post("/requests/5/works", json={
            "work_kind": "REPAIR", "description": "Замена", "duration_minutes": 15,
        }).status_code, 201)
        self.assertEqual(self.queries[-1][1], (5, 1, "REPAIR", "Замена", 15))
        self.results.extend([card, {"request_id": 5}])
        self.assertEqual(self.client.post("/requests/5/complete", json={
            "outcome": "SUCCESS", "conclusion": "Готово",
        }).status_code, 200)
        self.assertIn("public.complete_request", self.queries[-1][0])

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

    def test_create_employee_hashes_password_and_does_not_return_it(self):
        self.dispatcher()
        self.results.append(dict(self.employee.model_dump(), employee_id=7))
        response = self.client.post("/employees", json={
            "department_id": 1, "full_name": "Новый", "email": " NEW@Test.Example ", "password": "secret",
        })
        self.assertEqual(response.status_code, 201)
        values = self.queries[-1][1]
        self.assertEqual(values["email"], "new@test.example")
        self.assertTrue(bcrypt.checkpw(b"secret", values["password_hash"].encode()))
        self.assertNotIn("password", response.text)
        self.assertTrue(any(params == ("1",) for text, params in self.queries if "set_config" in text))

    def test_named_reference_crud(self):
        self.dispatcher()
        for path in ("departments", "equipment-types", "fault-categories"):
            with self.subTest(path=path):
                self.results.append({"id": 4, "name": "Название"})
                self.assertEqual(self.client.post(f"/references/{path}", json={"name": "Название"}).status_code, 201)
                self.results.append({"id": 4, "name": "Новое"})
                self.assertEqual(self.client.put(f"/references/{path}/4", json={"name": "Новое"}).status_code, 200)
                self.results.append({"id": 4})
                self.assertEqual(self.client.delete(f"/references/{path}/4").status_code, 204)
        self.assertEqual(self.client.post("/references/equipment-types", json={"name": "x" * 101}).status_code, 422)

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

    def csv(self):
        return b"inventory_number;category;reporter_email;description;priority\nTEST-1;Fault;person@test.example;Broken;\n"

    def test_import_preview_does_not_write(self):
        self.dispatcher()
        with patch("backend.imports.import_requests") as importer:
            response = self.client.post("/imports/requests/preview", files={"file": ("requests.csv", self.csv())})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["total"], 1)
            self.assertEqual(response.json()["rows"][0]["data"]["priority"], "")
            importer.assert_not_called()
        self.assertEqual(self.queries, [])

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

    def test_import_result_and_actor(self):
        self.dispatcher()
        result = {"accepted": [{"line": 2, "inventory_number": "TEST-1", "request_id": 5}], "rejected": []}
        with patch("backend.imports.import_requests", return_value=result) as importer:
            response = self.client.post("/imports/requests", files={"file": ("requests.csv", self.csv())})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), result)
            self.assertEqual(importer.call_args.args[2:], (1, "person@test.example"))

    def test_import_access_validation_size_and_template(self):
        self.assertEqual(self.client.post("/imports/requests", files={"file": ("requests.csv", self.csv())}).status_code, 403)
        self.dispatcher()
        self.assertEqual(self.client.get("/imports/requests/template").status_code, 200)
        for content, status in ((b"invalid", 422), (b"\xff", 422), (b"x" * (5 * 1024 * 1024 + 1), 413)):
            with self.subTest(status=status):
                self.assertEqual(self.client.post("/imports/requests/preview", files={"file": ("requests.csv", content)}).status_code, status)

    def test_reports_use_shared_sql(self):
        period = "date_from=2026-01-01&date_to=2026-12-31"
        for path in (
            "/reports/request-cards", "/reports/employee-requests?employee_id=1", "/reports/employees",
            f"/reports/categories?{period}", "/reports/equipment", f"/reports/workload?{period}",
            f"/reports/technicians?{period}", f"/reports/monthly?{period}",
            f"/reports/closed-durations?{period}", "/reports/category-summary",
        ):
            with self.subTest(path=path):
                self.results.extend([{"total": 0}, []])
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200, response.text)
        self.results.append({"refreshed_at": None})
        self.assertEqual(self.client.post("/reports/category-summary/refresh").status_code, 200)


if __name__ == "__main__":
    unittest.main()
