import os
import hashlib
import re
import unittest
from uuid import uuid4

import bcrypt
import psycopg
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row

from backend.db import get_db
from backend.main import app


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "Задайте TEST_DATABASE_URL для отдельной тестовой PostgreSQL.")
class BackendIntegrationTests(unittest.TestCase):
    def setUp(self):
        dsn = os.environ["TEST_DATABASE_URL"]
        database = conninfo_to_dict(dsn).get("dbname", "")
        if database != "techservice_review" and not re.search(r"(^|[_-])test($|[_-])", database):
            raise RuntimeError("API-тесты разрешены только на отдельной БД с test в имени.")
        self.conn = psycopg.connect(dsn, row_factory=dict_row, connect_timeout=5)
        self.addCleanup(self.conn.close)
        self.addCleanup(self.conn.rollback)
        self.suffix = uuid4().hex
        self.password = uuid4().hex
        self.password_hash = bcrypt.hashpw(self.password.encode(), bcrypt.gensalt(rounds=4)).decode()
        self.department = self.value("INSERT INTO departments (name) VALUES (%s) RETURNING department_id", (self.suffix,))
        self.room = self.value("INSERT INTO rooms (building, room_number) VALUES (%s, '101') RETURNING room_id", (self.suffix,))
        self.equipment_type = self.value("INSERT INTO equipment_types (name) VALUES (%s) RETURNING equipment_type_id", (self.suffix,))
        self.category = self.value("INSERT INTO fault_categories (name) VALUES (%s) RETURNING fault_category_id", (self.suffix,))
        self.reporter, self.reporter_email = self.employee("reporter")
        self.other, self.other_email = self.employee("other")
        self.dispatcher, self.dispatcher_email = self.employee("dispatcher", can_assign=True)
        self.technician, self.technician_email = self.employee("technician", can_repair=True)
        self.inventory = "API-" + self.suffix
        self.equipment = self.value(
            """INSERT INTO equipment (inventory_number, model_name, equipment_type_id, room_id)
               VALUES (%s, 'API model', %s, %s) RETURNING equipment_id""",
            (self.inventory, self.equipment_type, self.room),
        )

        def db_transaction():
            # HTTP-операции используют SAVEPOINT, общая фикстура откатывается в tearDown.
            with self.conn.transaction():
                yield self.conn

        app.dependency_overrides[get_db] = db_transaction
        self.addCleanup(app.dependency_overrides.clear)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.login(self.reporter_email)

    def value(self, statement, params=()):
        return next(iter(self.conn.execute(statement, params).fetchone().values()))

    def employee(self, label, can_assign=False, can_repair=False):
        email = f"{label}-{self.suffix}@test.example"
        employee_id = self.value(
            """INSERT INTO employees (department_id, full_name, email, password_hash, can_assign, can_repair)
               VALUES (%s, %s, %s, %s, %s, %s) RETURNING employee_id""",
            (self.department, label, email, self.password_hash, can_assign, can_repair),
        )
        return employee_id, email

    def login(self, email, password=None):
        response = self.client.post("/auth/login", json={"email": email, "password": password or self.password})
        self.assertEqual(response.status_code, 200, response.text)
        self.client.headers["Authorization"] = "Bearer " + response.json()["access_token"]

    def create_request(self):
        response = self.client.post("/requests", json={
            "equipment_id": self.equipment, "fault_category_id": self.category, "description": "API fault",
        })
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()["request_id"]

    def test_request_lifecycle_and_audit(self):
        request_id = self.create_request()
        card = self.client.get(f"/requests/{request_id}")
        self.assertEqual(card.status_code, 200, card.text)
        self.assertEqual(card.json()["priority"], "MEDIUM")
        self.assertEqual(card.json()["reporter_id"], self.reporter)
        self.login(self.other_email)
        self.assertEqual(self.client.get(f"/requests/{request_id}").status_code, 404)
        self.assertEqual(self.client.post(f"/requests/{request_id}/cancel").status_code, 404)
        self.login(self.dispatcher_email)
        response = self.client.post(f"/requests/{request_id}/assign", json={"technician_id": self.technician})
        self.assertEqual(response.status_code, 200, response.text)
        self.login(self.technician_email)
        response = self.client.post(f"/requests/{request_id}/works", json={
            "work_kind": "REPAIR", "description": "API repair", "duration_minutes": 15,
        })
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(self.client.get(f"/requests/{request_id}").json()["status"], "IN_PROGRESS")
        self.assertEqual(self.client.get(f"/requests/{request_id}/works").json()["total"], 1)
        response = self.client.post(f"/requests/{request_id}/complete", json={"outcome": "SUCCESS", "conclusion": "Ready"})
        self.assertEqual(response.status_code, 200, response.text)
        self.login(self.reporter_email)
        self.assertEqual(self.client.get(f"/requests/{request_id}/result").json()["outcome"], "SUCCESS")
        self.assertEqual(self.client.get(f"/requests/{request_id}").json()["status"], "CLOSED")
        actors = self.conn.execute(
            "SELECT actor_id FROM request_status_history WHERE request_id = %s ORDER BY history_id", (request_id,),
        ).fetchall()
        self.assertEqual([row["actor_id"] for row in actors], [self.dispatcher, self.technician, self.technician])

    def test_conflict_rolls_back_and_cancellation(self):
        request_id = self.create_request()
        response = self.client.post("/requests", json={
            "equipment_id": self.equipment, "fault_category_id": self.category, "description": "Duplicate",
        })
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(self.client.post(f"/requests/{request_id}/cancel").status_code, 200)
        self.assertEqual(self.client.post(f"/requests/{request_id}/cancel").status_code, 409)
        self.assertEqual(self.client.get(f"/requests/{request_id}").json()["status"], "CANCELLED")
        self.assertNotEqual(self.create_request(), request_id)

    def test_catalog_crud_employee_password_and_roles(self):
        self.assertEqual(self.client.post("/references/departments", json={"name": "Denied"}).status_code, 403)
        self.login(self.dispatcher_email)
        response = self.client.post("/references/departments", json={"name": "API " + self.suffix})
        self.assertEqual(response.status_code, 201, response.text)
        department_id = response.json()["id"]
        self.assertEqual(self.client.put(f"/references/departments/{department_id}", json={"name": "API2 " + self.suffix}).status_code, 200)
        self.assertEqual(self.client.delete(f"/references/departments/{department_id}").status_code, 204)
        self.assertEqual(self.client.delete(f"/references/departments/{self.department}").status_code, 409)
        response = self.client.get(f"/equipment/{self.equipment}")
        self.assertEqual(response.status_code, 200, response.text)
        response = self.client.put(f"/equipment/{self.equipment}", json={
            "inventory_number": self.inventory, "model_name": "Updated", "equipment_type_id": self.equipment_type,
            "room_id": self.room, "is_active": False,
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertFalse(response.json()["is_active"])
        email = "new-" + self.suffix + "@test.example"
        response = self.client.post("/employees", json={
            "department_id": self.department, "full_name": "API new", "email": email, "password": "old-password",
        })
        self.assertEqual(response.status_code, 201, response.text)
        self.assertNotIn("password", response.text)
        employee_id = response.json()["employee_id"]
        self.assertEqual(self.client.put(f"/employees/{employee_id}/password", json={"password": "new-password"}).status_code, 204)
        response = self.client.post("/auth/login", json={"email": email, "password": "old-password"})
        self.assertEqual(response.status_code, 401, response.text)
        self.login(email, "new-password")
        self.assertEqual(self.client.get("/auth/me").status_code, 200)
        employee_authorization = self.client.headers["Authorization"]
        self.login(self.dispatcher_email)
        response = self.client.put(f"/employees/{employee_id}", json={
            "department_id": self.department, "full_name": "API new", "is_active": False,
        })
        self.assertEqual(response.status_code, 200, response.text)
        response = self.client.post("/auth/login", json={"email": email, "password": "new-password"})
        self.assertEqual(response.status_code, 401, response.text)
        self.assertEqual(self.client.get("/auth/me", headers={"Authorization": employee_authorization}).status_code, 401)

    def test_csv_import_preview_and_partial_acceptance(self):
        self.login(self.dispatcher_email)
        row = f"{self.inventory};{self.suffix};{self.reporter_email};Imported;\n"
        content = ("inventory_number;category;reporter_email;description;priority\n" + row * 2).encode()
        files = {"file": ("requests.csv", content, "text/csv")}
        before = self.value("SELECT count(*) FROM repair_requests")
        response = self.client.post("/imports/requests/preview", files=files)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.value("SELECT count(*) FROM repair_requests"), before)
        response = self.client.post("/imports/requests", files=files)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(response.json()["accepted"]), 1)
        self.assertEqual(len(response.json()["rejected"]), 1)
        self.assertEqual(self.value("SELECT count(*) FROM repair_requests"), before + 1)

    def test_named_references_crud_permissions_validation_and_conflicts(self):
        for path, maximum in (
            ("/references/departments", 120),
            ("/references/equipment-types", 100),
            ("/references/fault-categories", 120),
        ):
            with self.subTest(path=path):
                self.login(self.reporter_email)
                self.assertEqual(self.client.post(path, json={"name": "Denied"}).status_code, 403)
                self.login(self.dispatcher_email)
                name = "O'Brien % " + self.suffix
                response = self.client.post(path, json={"name": name})
                self.assertEqual(response.status_code, 201, response.text)
                record = response.json()
                detail = f"{path}/{record['id']}"
                self.assertEqual(self.client.get(detail).json(), record)
                response = self.client.get(path, params={"search": name, "page_size": 1})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["total"], 1)
                self.assertEqual(response.json()["items"], [record])

                self.login(self.reporter_email)
                self.assertEqual(self.client.get(detail).json(), record)
                self.assertEqual(self.client.put(detail, json={"name": "Denied"}).status_code, 403)
                self.assertEqual(self.client.delete(detail).status_code, 403)
                self.assertEqual(self.client.get(detail).json(), record)

                self.login(self.dispatcher_email)
                self.assertEqual(self.client.post(path, json={"name": name}).status_code, 409)
                for invalid in (" ", "x" * (maximum + 1)):
                    self.assertEqual(self.client.post(path, json={"name": invalid}).status_code, 422)
                    self.assertEqual(self.client.put(detail, json={"name": invalid}).status_code, 422)
                self.assertEqual(self.client.get(detail).json(), record)
                renamed = "x" * maximum
                response = self.client.put(detail, json={"name": renamed})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json(), dict(record, name=renamed))
                response = self.client.delete(detail)
                self.assertEqual(response.status_code, 204, response.text)
                self.assertEqual(response.content, b"")
                self.assertEqual(self.client.get(detail).status_code, 404)
                self.assertEqual(self.client.put(detail, json={"name": name}).status_code, 404)
                self.assertEqual(self.client.delete(detail).status_code, 404)

    def test_reports_and_paginated_lists(self):
        self.create_request()
        period = "date_from=2026-01-01&date_to=2026-12-31"
        for path in (
            "/requests", "/equipment", "/references/equipment-types", "/references/fault-categories",
            "/references/rooms", "/reports/request-cards", f"/reports/employee-requests?employee_id={self.reporter}",
            f"/reports/categories?{period}", "/reports/equipment", f"/reports/workload?{period}",
            f"/reports/technicians?{period}", f"/reports/monthly?{period}",
            f"/reports/closed-durations?{period}", "/reports/category-summary", "/reports/employees",
        ):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertIn("total", response.json())
        self.login(self.dispatcher_email)
        for path in ("/dispatch/queue", "/dispatch/technicians", "/employees", "/requests?scope=all"):
            self.assertEqual(self.client.get(path).status_code, 200, path)
        self.login(self.technician_email)
        self.assertEqual(self.client.get("/repairs").status_code, 200)

    def test_equipment_report_with_and_without_active_request(self):
        for requested in (False, True):
            if requested:
                self.create_request()
            for has_active_request in (False, True):
                with self.subTest(requested=requested, has_active_request=has_active_request):
                    response = self.client.get("/reports/equipment", params={
                        "search": self.inventory, "has_active_request": has_active_request,
                    })
                    self.assertEqual(response.status_code, 200, response.text)
                    expected = int(requested == has_active_request)
                    self.assertEqual(response.json()["total"], expected)
                    self.assertEqual(len(response.json()["items"]), expected)
                    if expected:
                        self.assertEqual(response.json()["items"][0]["inventory_number"], self.inventory)

    def test_catalog_filters_and_literal_search(self):
        for search, active, expected in (
            (self.inventory.lower(), True, 1),
            (self.inventory, False, 0),
            ("O'Brien", True, 0),
        ):
            with self.subTest(search=search, active=active):
                response = self.client.get("/equipment", params={
                    "search": search, "is_active": active, "equipment_type_id": self.equipment_type,
                })
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["total"], expected)
                if expected:
                    self.assertEqual(response.json()["items"][0]["equipment_id"], self.equipment)
        self.login(self.dispatcher_email)
        response = self.client.get("/employees", params={
            "search": self.suffix, "can_repair": True, "is_active": True, "page_size": 1,
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["total"], 1)
        self.assertEqual(response.json()["items"][0]["employee_id"], self.technician)
        self.assertEqual(response.json()["items"][0]["department"], self.suffix)
        self.assertNotIn("password", response.text)

    def session_token(self):
        response = self.client.post("/auth/login", json={"email": self.reporter_email, "password": self.password})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["access_token"]

    def test_bearer_session_logout_expiry_and_password_reset(self):
        token = self.session_token()
        headers = {"Authorization": "Bearer " + token}
        self.assertEqual(self.client.get("/auth/me", headers=headers).status_code, 200)
        self.assertEqual(self.client.post("/auth/logout", headers=headers).status_code, 204)
        self.assertEqual(self.client.get("/auth/me", headers=headers).status_code, 401)
        expired = "b" * 64
        self.conn.execute(
            """INSERT INTO auth_sessions (token_hash, employee_id, created_at, expires_at)
               VALUES (%s, %s, CURRENT_TIMESTAMP - interval '2 days', CURRENT_TIMESTAMP - interval '1 day')""",
            (hashlib.sha256(expired.encode()).hexdigest(), self.reporter),
        )
        self.assertEqual(self.client.get("/auth/me", headers={"Authorization": "Bearer " + expired}).status_code, 401)
        token = self.session_token()
        self.login(self.dispatcher_email)
        self.assertEqual(self.client.put(f"/employees/{self.reporter}/password", json={"password": "changed-password"}).status_code, 204)
        self.assertEqual(self.client.get("/auth/me", headers={"Authorization": "Bearer " + token}).status_code, 401)

    def test_disabling_employee_revokes_tokens_even_after_reactivation(self):
        token = self.session_token()
        self.login(self.dispatcher_email)
        for active in (False, True):
            response = self.client.put(f"/employees/{self.reporter}", json={
                "department_id": self.department, "full_name": "reporter", "is_active": active,
            })
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(self.client.get("/auth/me", headers={"Authorization": "Bearer " + token}).status_code, 401)

    def test_search_and_pagination_reach_late_reference_and_people_records(self):
        prefix = "PAGE-" + self.suffix
        self.conn.execute(
            "INSERT INTO departments (name) SELECT %s || lpad(i::text, 3, '0') FROM generate_series(1, 151) i",
            (prefix,),
        )
        response = self.client.get("/references/departments", params={"search": prefix, "page": 8, "page_size": 20})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["total"], 151)
        self.assertEqual(response.json()["items"][0]["name"], prefix + "141")
        record = response.json()["items"][-1]
        self.assertEqual(self.client.get(f"/references/departments/{record['id']}").json(), record)
        self.conn.execute(
            "INSERT INTO rooms (building, room_number) SELECT %s, lpad(i::text, 3, '0') FROM generate_series(1, 151) i",
            (prefix,),
        )
        response = self.client.get("/references/rooms", params={"search": prefix, "page": 8})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["items"][0]["room_number"], "141")
        room = response.json()["items"][-1]
        self.assertEqual(self.client.get(f"/references/rooms/{room['room_id']}").json(), room)
        self.conn.execute(
            """INSERT INTO employees (department_id, full_name, email, password_hash, can_repair)
               SELECT %s, %s || lpad(i::text, 3, '0'), %s || i || '@test.example', %s, TRUE
               FROM generate_series(1, 151) i""",
            (self.department, prefix, prefix.lower(), self.password_hash),
        )
        response = self.client.get("/reports/employees", params={"search": prefix, "page": 8})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["total"], 151)
        self.assertEqual(response.json()["items"][0]["full_name"], prefix + "141")
        self.login(self.dispatcher_email)
        response = self.client.get("/dispatch/technicians", params={"search": prefix, "page": 8})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["total"], 151)
        self.assertEqual(response.json()["items"][0]["full_name"], prefix + "141")


if __name__ == "__main__":
    unittest.main()
