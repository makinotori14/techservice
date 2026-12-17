"""Миграция структуры sql/updates/analytics_indexes.sql на подготовленной тестовой БД.

Проверяется, что миграция создаёт три индекса частых путей чтения, повторный
запуск безопасен (идемпотентность CREATE INDEX IF NOT EXISTS), данные и
ограничения остаются неизменными, а роль приложения сохраняет доступ к
таблицам. CREATE/DROP INDEX требует права владельца таблиц, поэтому набор
использует TEST_DATABASE_ADMIN_URL.

Фикстуры откатываются вместе с тестовыми изменениями схемы, поэтому проверки
можно запускать вместе с расчётами отчётов, которые требуют пустых таблиц.
"""

import os
import re
import unittest
from pathlib import Path
from uuid import uuid4

import bcrypt
import psycopg
from psycopg.conninfo import conninfo_to_dict

ROOT = Path(__file__).resolve().parent.parent
MIGRATION_FILE = ROOT / "sql" / "updates" / "analytics_indexes.sql"

# Ожидаемые объекты: имя индекса -> таблица и маркеры определения
EXPECTED_INDEXES = {
    "idx_requests_active_created_at": ("repair_requests", ("created_at DESC", "WHERE")),
    "idx_repair_works_request_id": ("repair_works", ("request_id",)),
    "idx_request_participants_employee_id": ("request_participants", ("employee_id",)),
}

# Таблицы, по которым сравниваются счётчики до и после миграции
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
        cls.migration_sql = MIGRATION_FILE.read_text(encoding="utf-8-sig")
        cls.app_dsn = os.getenv("TEST_DATABASE_URL")
        cls.password_hash = bcrypt.hashpw(uuid4().hex.encode("ascii"), bcrypt.gensalt()).decode("ascii")

    def setUp(self):
        self.conn = psycopg.connect(self.admin_dsn, autocommit=True, connect_timeout=5)
        self.addCleanup(self.conn.close)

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

    def run_migration(self):
        self.conn.execute(self.migration_sql)

    def drop_indexes(self):
        for name in EXPECTED_INDEXES:
            self.conn.execute(f"DROP INDEX IF EXISTS public.{name}")

    def test_migration_creates_indexes_and_preserves_data(self):
        with self.conn.transaction(force_rollback=True):
            self.drop_indexes()
            self.assertEqual(self.index_definitions(), {})
            _, _, _, request_id = self.create_request_fixture()
            before = self.counts()
            request_sql = "SELECT * FROM repair_requests WHERE request_id = %s"
            request_before = self.conn.execute(request_sql, (request_id,)).fetchone()
            self.assertIsNotNone(request_before)

            self.run_migration()
            self.assert_indexes_present()
            definitions = self.index_definitions()
            self.assertEqual(self.counts(), before)
            self.assertEqual(self.conn.execute(request_sql, (request_id,)).fetchone(), request_before)

            self.run_migration()
            self.assertEqual(self.index_definitions(), definitions)
            self.assertEqual(self.counts(), before)
            self.assertEqual(self.conn.execute(request_sql, (request_id,)).fetchone(), request_before)

    def test_migration_recreates_dropped_indexes(self):
        with self.conn.transaction():
            self.drop_indexes()
            self.assertEqual(self.index_definitions(), {})
            self.run_migration()
            self.assert_indexes_present()
        # Роль приложения читает таблицы, но не может удалить объекты схемы
        if self.app_dsn:
            with psycopg.connect(self.app_dsn, connect_timeout=5) as app:
                self.assertEqual(app.execute("SELECT count(*) FROM repair_requests").fetchone()[0],
                                 self.conn.execute("SELECT count(*) FROM repair_requests").fetchone()[0])
                with self.assertRaises(psycopg.errors.InsufficientPrivilege), app.transaction():
                    app.execute("DROP INDEX public.idx_repair_works_request_id")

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
        with conn.transaction(force_rollback=True):
            self.run_migration()
            reporter, equipment, category, request_id = self.create_request_fixture()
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
