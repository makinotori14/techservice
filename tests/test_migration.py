import os
import re
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import bcrypt
import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from scripts.setup_db import current_version, migrate

EXPECTED_INDEXES = {
    "idx_requests_active_created_at": ("repair_requests", ("created_at DESC", "WHERE")),
    "idx_repair_works_request_id": ("repair_works", ("request_id",)),
    "idx_request_participants_employee_id": ("request_participants", ("employee_id",)),
}

COUNTED_TABLES = ("repair_requests", "repair_works", "request_participants", "repair_results")


class MigrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.admin_dsn = os.getenv("TEST_DATABASE_ADMIN_URL")
        if not cls.admin_dsn:
            raise unittest.SkipTest("Для проверки миграции задайте TEST_DATABASE_ADMIN_URL тестовой БД.")
        database = conninfo_to_dict(cls.admin_dsn).get("dbname", "")
        if database != "techservice_review" and not re.search(r"(^|[_-])test($|[_-])", database):
            raise RuntimeError("TEST_DATABASE_ADMIN_URL должен указывать на отдельную тестовую БД (имя с сегментом test).")
        cls.password_hash = bcrypt.hashpw(uuid4().hex.encode("ascii"), bcrypt.gensalt()).decode("ascii")

    def setUp(self):
        suffix = uuid4().hex
        self.database = "migration_test_" + suffix
        self.app_role = "migration_app_" + suffix
        self.app_password = uuid4().hex
        self.admin = psycopg.connect(self.admin_dsn, autocommit=True, connect_timeout=5)
        self.addCleanup(self.admin.close)
        self.admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(self.database)))
        self.addCleanup(self.cleanup_database)
        self.conn = psycopg.connect(
            make_conninfo(self.admin_dsn, dbname=self.database), autocommit=True, connect_timeout=5,
        )
        self.addCleanup(self.conn.close)
        self.enterContext(patch.dict(os.environ, {
            "APP_DB_USER": self.app_role, "APP_DB_PASSWORD": self.app_password,
        }))

    def cleanup_database(self):
        self.admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(self.database)))
        self.admin.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(self.app_role)))

    def counts(self):
        return tuple(
            self.conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            for table in COUNTED_TABLES
        )

    def index_definitions(self):
        rows = self.conn.execute(
            "SELECT indexname, indexdef FROM pg_indexes "
            "WHERE schemaname = 'public' AND indexname = ANY(%s) ORDER BY indexname",
            (sorted(EXPECTED_INDEXES),),
        ).fetchall()
        return dict(rows)

    def assert_indexes_present(self):
        definitions = self.index_definitions()
        self.assertEqual(sorted(definitions), sorted(EXPECTED_INDEXES))
        for name, (table, markers) in EXPECTED_INDEXES.items():
            definition = definitions[name]
            self.assertIn(table, definition, name)
            for marker in markers:
                self.assertIn(marker, definition, name)

    def test_migration_creates_indexes_and_preserves_data(self):
        migrate(self.conn, 1)
        self.assertEqual(current_version(self.conn), 1)
        self.assertEqual(self.index_definitions(), {})
        _, _, _, request_id = self.create_request_fixture()
        before = self.counts()
        request_sql = "SELECT * FROM repair_requests WHERE request_id = %s"
        request_before = self.conn.execute(request_sql, (request_id,)).fetchone()

        migrate(self.conn)
        self.assertEqual(current_version(self.conn), 2)
        self.assert_indexes_present()
        history = self.conn.execute("SELECT * FROM schema_migrations ORDER BY version").fetchall()
        migrate(self.conn)
        self.assertEqual(self.conn.execute("SELECT * FROM schema_migrations ORDER BY version").fetchall(), history)
        self.assertEqual(self.counts(), before)
        self.assertEqual(self.conn.execute(request_sql, (request_id,)).fetchone(), request_before)

    def test_fresh_install_and_application_permissions(self):
        migrate(self.conn)
        self.assertEqual(current_version(self.conn), 2)
        self.assert_indexes_present()
        app_dsn = make_conninfo(
            self.admin_dsn, dbname=self.database, user=self.app_role, password=self.app_password,
        )
        with psycopg.connect(app_dsn, connect_timeout=5) as app:
            self.assertEqual(app.execute("SELECT count(*) FROM repair_requests").fetchone()[0], 0)
            for privilege in ("SELECT", "INSERT", "DELETE", "UPDATE", "TRUNCATE"):
                effective = app.execute(
                    "SELECT has_table_privilege(current_user, 'public.auth_sessions', %s), "
                    "has_table_privilege('public', 'public.auth_sessions', %s)",
                    (privilege, privilege),
                ).fetchone()
                self.assertEqual(effective, (privilege in ("SELECT", "INSERT", "DELETE"), False))
            for statement in (
                "DROP INDEX public.idx_repair_works_request_id",
                "INSERT INTO public.schema_migrations (version) VALUES (3)",
            ):
                with self.subTest(statement=statement):
                    with self.assertRaises(psycopg.errors.InsufficientPrivilege), app.transaction():
                        app.execute(statement)

    def test_failed_migration_rolls_back_indexes_and_version(self):
        migrate(self.conn, 1)
        self.create_request_fixture()
        before = self.counts()
        read_text = Path.read_text

        def broken_sql(path, *args, **kwargs):
            text = read_text(path, *args, **kwargs)
            return text + "\nSELECT 1 / 0;" if path.name == "analytics_indexes.sql" else text

        with patch.object(Path, "read_text", broken_sql):
            with self.assertRaises(psycopg.errors.DivisionByZero):
                migrate(self.conn)
        self.assertEqual(current_version(self.conn), 1)
        self.assertEqual(self.index_definitions(), {})
        self.assertEqual(self.counts(), before)
        migrate(self.conn)
        self.assert_indexes_present()

    def test_downgrade_and_unknown_history_are_rejected(self):
        migrate(self.conn)
        with self.assertRaisesRegex(ValueError, "Откат"):
            migrate(self.conn, 1)
        self.conn.execute("UPDATE schema_migrations SET version = 3 WHERE version = 2")
        with self.assertRaisesRegex(ValueError, "История"):
            migrate(self.conn)

    def test_failed_initial_migration_leaves_no_schema_or_role(self):
        read_text = Path.read_text

        def broken_sql(path, *args, **kwargs):
            text = read_text(path, *args, **kwargs)
            return text + "\nSELECT 1 / 0;" if path.name == "security.sql" else text

        with patch.object(Path, "read_text", broken_sql):
            with self.assertRaises(psycopg.errors.DivisionByZero):
                migrate(self.conn)
        self.assertEqual(self.conn.execute(
            "SELECT to_regclass('public.schema_migrations'), to_regclass('public.repair_requests')"
        ).fetchone(), (None, None))
        self.assertIsNone(self.conn.execute(
            "SELECT 1 FROM pg_roles WHERE rolname = %s", (self.app_role,)
        ).fetchone())
        migrate(self.conn)
        self.assertEqual(current_version(self.conn), 2)

    def create_request_fixture(self):
        conn = self.conn
        suffix = uuid4().hex
        department = conn.execute(
            "INSERT INTO departments (name) VALUES (%s) RETURNING department_id", (f"Миг {suffix}",)
        ).fetchone()[0]
        room = conn.execute(
            "INSERT INTO rooms (building, room_number) VALUES (%s, '1') RETURNING room_id", (f"Миг {suffix}",)
        ).fetchone()[0]
        equipment_type = conn.execute(
            "INSERT INTO equipment_types (name) VALUES (%s) RETURNING equipment_type_id", (f"Миг {suffix}",)
        ).fetchone()[0]
        category = conn.execute(
            "INSERT INTO fault_categories (name) VALUES (%s) RETURNING fault_category_id", (f"Миг {suffix}",)
        ).fetchone()[0]
        reporter = conn.execute(
            """
            INSERT INTO employees (department_id, full_name, email, password_hash)
            VALUES (%s, 'Заявитель', %s, %s) RETURNING employee_id
            """,
            (department, f"mig-{suffix}@test.example", self.password_hash),
        ).fetchone()[0]
        equipment = conn.execute(
            """
            INSERT INTO equipment (inventory_number, equipment_type_id, room_id, model_name)
            VALUES (%s, %s, %s, 'Модель миграции') RETURNING equipment_id
            """,
            (f"MIG-{suffix}", equipment_type, room),
        ).fetchone()[0]
        request_id = conn.execute(
            "SELECT public.create_request(%s, %s, %s, 'Первая заявка до проверки дубликата')",
            (reporter, equipment, category),
        ).fetchone()[0]
        return reporter, equipment, category, request_id

    def test_constraints_enforced_after_migration(self):
        conn = self.conn
        migrate(conn, 1)
        with conn.transaction():
            reporter, equipment, category, request_id = self.create_request_fixture()
            migrate(conn)
            with self.assertRaises(psycopg.errors.UniqueViolation) as expected, conn.transaction():
                conn.execute(
                    "SELECT public.create_request(%s, %s, %s, 'Вторая заявка на то же оборудование')",
                    (reporter, equipment, category),
                )
            self.assertEqual(expected.exception.diag.constraint_name, "uq_equipment_active_request")
            self.assertEqual(
                conn.execute("SELECT count(*) FROM repair_requests WHERE equipment_id = %s", (equipment,)).fetchone()[0],
                1,
            )
            self.assertEqual(
                conn.execute("SELECT count(*) FROM request_participants WHERE request_id = %s", (request_id,)).fetchone()[0],
                1,
            )
