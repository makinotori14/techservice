import unittest
from unittest.mock import patch

import psycopg
from fastapi.testclient import TestClient
from psycopg.rows import dict_row
from psycopg_pool import PoolTimeout

from backend.main import app


class BackendPoolTests(unittest.TestCase):
    def setUp(self):
        self.environment = {
            "POSTGRES_HOST": "test-host",
            "POSTGRES_PORT": "5433",
            "POSTGRES_DB": "techservice_test",
            "APP_DB_USER": "test-app",
            "APP_DB_PASSWORD": "test-password",
        }
        self.enterContext(patch("backend.db.load_dotenv"))
        self.enterContext(patch.dict("os.environ", self.environment, clear=True))
        self.factory = self.enterContext(patch("backend.db.ConnectionPool"))
        self.pool_context = self.factory.return_value
        self.pool = self.pool_context.__enter__.return_value
        self.connection_context = self.pool.connection.return_value
        self.connection = self.connection_context.__enter__.return_value
        self.connection.execute.return_value.fetchone.return_value = {
            "employee_id": 7, "department_id": 1, "full_name": "Сотрудник",
            "email": "person@test.example", "can_assign": False,
            "can_repair": False, "is_active": True,
        }
        self.headers = {"Authorization": "Bearer " + "a" * 64}

    def test_startup_creates_fixed_pool_and_shutdown_closes_it(self):
        self.factory.assert_not_called()
        with TestClient(app) as client:
            self.factory.assert_called_once_with(
                kwargs={
                    "host": "test-host", "port": 5433, "dbname": "techservice_test",
                    "user": "test-app", "password": "test-password",
                    "row_factory": dict_row, "connect_timeout": 5,
                    "options": "-c statement_timeout=30000 -c lock_timeout=5000",
                },
                min_size=5, max_size=5, timeout=5, open=False,
            )
            self.pool.wait.assert_called_once_with()
            self.pool_context.__exit__.assert_not_called()
            self.assertEqual(client.get("/health").status_code, 200)
            self.pool.connection.assert_not_called()
        self.pool_context.__exit__.assert_called_once_with(None, None, None)

    def test_startup_failure_closes_pool(self):
        self.pool.wait.side_effect = PoolTimeout("test startup timeout")
        with self.assertRaises(PoolTimeout):
            with TestClient(app):
                pass
        self.pool_context.__exit__.assert_called_once()
        self.assertIs(self.pool_context.__exit__.call_args.args[0], PoolTimeout)

    def test_each_request_returns_connection_to_same_pool(self):
        with TestClient(app) as client:
            for _ in range(2):
                response = client.get("/auth/me", headers=self.headers)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["employee_id"], 7)
            self.factory.assert_called_once()
            self.assertEqual(self.pool.connection.call_count, 2)
            self.assertEqual(self.connection_context.__exit__.call_count, 2)
            self.connection_context.__exit__.assert_called_with(None, None, None)
            self.connection.close.assert_not_called()

    def test_database_error_reaches_connection_context_for_rollback(self):
        self.connection.execute.side_effect = psycopg.errors.UniqueViolation("sensitive")
        with TestClient(app) as client:
            response = client.get("/auth/me", headers=self.headers)
        self.assertEqual(response.status_code, 409)
        self.assertNotIn("sensitive", response.text)
        self.assertIs(
            self.connection_context.__exit__.call_args.args[0],
            psycopg.errors.UniqueViolation,
        )

    def test_failed_commit_is_not_reported_as_success(self):
        self.connection_context.__exit__.side_effect = psycopg.OperationalError("sensitive")
        with TestClient(app) as client:
            response = client.post("/auth/logout", headers=self.headers)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("sensitive", response.text)
        self.assertTrue(any(
            "DELETE FROM auth_sessions" in call.args[0]
            for call in self.connection.execute.call_args_list
        ))

    def test_pool_timeout_returns_safe_service_unavailable(self):
        self.pool.connection.side_effect = PoolTimeout("sensitive")
        with TestClient(app) as client:
            response = client.get("/auth/me", headers=self.headers)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("sensitive", response.text)

    def test_missing_auth_does_not_acquire_connection(self):
        with TestClient(app) as client:
            response = client.get("/auth/me")
        self.assertEqual(response.status_code, 401)
        self.pool.connection.assert_not_called()


if __name__ == "__main__":
    unittest.main()
