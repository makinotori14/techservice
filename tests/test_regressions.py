import io
import os
import random
import re
import unittest
from contextlib import contextmanager, redirect_stdout
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import bcrypt
import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row, tuple_row

from backend.reports_sql import MONTHLY_FLOW
from backend.request_import import CsvRow, import_requests
from scripts import db, gen_data


PRIORITY_UPDATE = Path(__file__).resolve().parent.parent / "sql/updates/request_priority_default.sql"


class BenchmarkMetadataTests(unittest.TestCase):
    @staticmethod
    def generate():
        return gen_data.generate_rows(
            random.Random(2026), 1000,
            [(1, ("Модель",))], [(1, ("Неисправность",))], list(range(30)), list(range(100)),
        )

    def test_status_matches_works_and_result(self):
        data = self.generate()
        requests = data["repair_requests"]
        works = {row[0] for row in data["repair_works"]}
        results = {row[0] for row in data["repair_results"]}
        participants = {}
        for request_id, role, _, _ in data["request_participants"]:
            participants.setdefault(request_id, set()).add(role)
        self.assertEqual(
            {row[4] for row in requests},
            {"NEW", "ASSIGNED", "IN_PROGRESS", "CLOSED", "CANCELLED"},
        )
        for request_id, row in enumerate(requests):
            status = row[4]
            with self.subTest(status=status, equipment=row[0]):
                self.assertEqual(request_id in works, status in ("IN_PROGRESS", "CLOSED"))
                self.assertEqual(request_id in results, status == "CLOSED")
                roles = {"REPORTER"}
                if status in ("ASSIGNED", "IN_PROGRESS", "CLOSED"):
                    roles.update(("DISPATCHER", "TECHNICIAN"))
                self.assertEqual(participants[request_id], roles)

    def test_cancellation_has_date_and_precedes_next_request(self):
        data = self.generate()
        requests = data["repair_requests"]
        cancellations = {row[0]: row[4] for row in data["request_status_history"]}
        for index, row in enumerate(requests):
            self.assertEqual(index in cancellations, row[4] == "CANCELLED")
            if index in cancellations:
                self.assertGreater(cancellations[index], row[5])
                if index + 1 < len(requests) and requests[index + 1][0] == row[0]:
                    self.assertLess(cancellations[index], requests[index + 1][5])

    def test_fixed_seed_is_reproducible(self):
        self.assertEqual(self.generate(), self.generate())


class DatabaseRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        admin_dsn = os.getenv("TEST_DATABASE_ADMIN_URL")
        if not admin_dsn:
            raise unittest.SkipTest("Для датированных фикстур задайте TEST_DATABASE_ADMIN_URL тестовой БД.")
        settings = conninfo_to_dict(admin_dsn)
        database = settings.get("dbname", "")
        if database != "techservice_review" and not re.search(r"(^|[_-])test($|[_-])", database):
            raise RuntimeError("TEST_DATABASE_ADMIN_URL должен указывать на отдельную тестовую БД.")
        app_settings = conninfo_to_dict(os.environ["TEST_DATABASE_URL"])
        if app_settings.get("dbname") != database or not app_settings.get("user"):
            raise RuntimeError("Оба TEST_DATABASE_*_URL должны указывать на одну БД, с явной ролью приложения.")
        cls.admin_dsn = admin_dsn
        cls.database = database
        cls.app_role = app_settings["user"]
        # Q7 агрегирует всю БД, а демо имеет фиксированные уникальные имена.
        # Не очищаем чужие тестовые данные ради контрольных результатов.
        tables = (
            "departments", "employees", "rooms", "equipment_types", "equipment",
            "fault_categories", "repair_requests", "request_participants", "repair_works", "repair_results",
        )
        with psycopg.connect(admin_dsn, connect_timeout=5) as conn:
            if conn.execute(sql.SQL("SELECT ") + sql.SQL(" OR ").join(
                sql.SQL("EXISTS (SELECT 1 FROM {})").format(sql.Identifier(table)) for table in tables
            )).fetchone()[0]:
                raise RuntimeError(
                    "Регрессионные тесты требуют БД с подготовленной схемой и пустыми основными таблицами. "
                    "Существующие данные не удаляются; создайте отдельную пустую тестовую БД."
                )

    def setUp(self):
        self.conn = psycopg.connect(self.admin_dsn, row_factory=dict_row, connect_timeout=5)
        self.addCleanup(self.conn.close)
        self.addCleanup(self.conn.rollback)
        self.assertEqual(self.conn.info.dbname, self.database)
        self.conn.execute("SET LOCAL TIME ZONE 'UTC'")
        self.suffix = uuid4().hex
        self.equipment_type = self.conn.execute(
            "INSERT INTO equipment_types (name) VALUES (%s) RETURNING equipment_type_id",
            (f"Тестовый вид {self.suffix}",),
        ).fetchone()["equipment_type_id"]
        self.room = self.conn.execute(
            "INSERT INTO rooms (building, room_number) VALUES (%s, '1') RETURNING room_id",
            (f"Тестовый корпус {self.suffix}",),
        ).fetchone()["room_id"]
        self.category = self.conn.execute(
            "INSERT INTO fault_categories (name) VALUES (%s) RETURNING fault_category_id",
            (f"Тестовая категория {self.suffix}",),
        ).fetchone()["fault_category_id"]

    def create_equipment(self):
        return self.conn.execute(
            """
            INSERT INTO equipment (inventory_number, equipment_type_id, room_id, model_name)
            VALUES (%s, %s, %s, 'Модель') RETURNING equipment_id
            """,
            (f"TEST-{uuid4().hex}", self.equipment_type, self.room),
        ).fetchone()["equipment_id"]

    def create_request(self, created_at, status="NEW", terminal_at=None):
        equipment = self.create_equipment()
        request = self.conn.execute(
            """
            INSERT INTO repair_requests (equipment_id, fault_category_id, description, status, created_at)
            VALUES (%s, %s, 'Неисправность', %s, %s) RETURNING request_id
            """,
            (equipment, self.category, status, created_at),
        ).fetchone()["request_id"]
        if status == "CLOSED":
            self.conn.execute(
                """
                INSERT INTO repair_works (request_id, work_kind, description, duration_minutes, recorded_at)
                VALUES (%s, 'DIAGNOSTICS', 'Проверка', 15, %s)
                """,
                (request, terminal_at),
            )
            self.conn.execute(
                """
                INSERT INTO repair_results (request_id, outcome, conclusion, completed_at)
                VALUES (%s, 'SUCCESS', 'Исправлено', %s)
                """,
                (request, terminal_at),
            )
        elif status == "CANCELLED" and terminal_at is not None:
            self.conn.execute(
                """
                INSERT INTO request_status_history (request_id, from_status, to_status, changed_at)
                VALUES (%s, 'NEW', 'CANCELLED', %s)
                """,
                (request, terminal_at),
            )
        return request

    def monthly(self, date_from="2100-01-01", date_to="2100-03-20"):
        # Фикстуры датирует администратор; сам отчёт выполняется ограниченной ролью.
        self.conn.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(self.app_role)))
        try:
            return self.conn.execute(MONTHLY_FLOW, {"date_from": date_from, "date_to": date_to}).fetchall()
        finally:
            self.conn.execute("RESET ROLE")

    def create_reporter(self):
        department = self.conn.execute(
            "INSERT INTO departments (name) VALUES (%s) RETURNING department_id",
            (f"Отдел {self.suffix}",),
        ).fetchone()["department_id"]
        reporter = self.conn.execute(
            """
            INSERT INTO employees (department_id, full_name, email, password_hash)
            VALUES (%s, 'Заявитель', %s, %s) RETURNING employee_id
            """,
            (department, f"{self.suffix}@test.example", bcrypt.hashpw(b"test", bcrypt.gensalt()).decode("ascii")),
        ).fetchone()["employee_id"]

        return department, reporter

    def assert_priority_uses_column_default(self):
        _, reporter = self.create_reporter()

        # Изменяем DEFAULT только в тестовой транзакции. Если функция
        # захардкодит MEDIUM, случаи без приоритета больше не пройдут.
        self.conn.execute("ALTER TABLE repair_requests ALTER COLUMN priority SET DEFAULT 'LOW'")
        for priority_args, expected in (((), "LOW"), ((None,), "LOW"), (("HIGH",), "HIGH"), (("MEDIUM",), "MEDIUM")):
            with self.subTest(priority_args=priority_args):
                equipment = self.create_equipment()
                params = (reporter, equipment, self.category, "Неисправность") + priority_args
                statement = sql.SQL("SELECT public.create_request({}) AS request_id").format(
                    sql.SQL(", ").join(sql.Placeholder() for _ in params)
                )
                self.conn.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(self.app_role)))
                try:
                    request = self.conn.execute(statement, params).fetchone()["request_id"]
                    priority = self.conn.execute(
                        "SELECT priority FROM repair_requests WHERE request_id = %s", (request,)
                    ).fetchone()["priority"]
                    self.assertEqual(priority, expected)
                finally:
                    self.conn.execute("RESET ROLE")

    def test_request_priority_uses_column_default(self):
        self.assert_priority_uses_column_default()

    def test_import_empty_priority_uses_column_default(self):
        self.run_generator("benchmark", 200, 2026)
        actor = self.conn.execute("SELECT employee_id, email FROM employees WHERE can_assign LIMIT 1").fetchone()
        reporter = self.conn.execute("SELECT email FROM employees WHERE NOT can_assign AND NOT can_repair LIMIT 1").fetchone()
        category = self.conn.execute(
            "SELECT name FROM fault_categories WHERE fault_category_id = %s", (self.category,)
        ).fetchone()["name"]
        inventory = f"TEST-{uuid4().hex}"
        self.conn.execute(
            """
            INSERT INTO equipment (inventory_number, equipment_type_id, room_id, model_name)
            VALUES (%s, %s, %s, 'Модель')
            """,
            (inventory, self.equipment_type, self.room),
        )
        self.conn.execute("ALTER TABLE repair_requests ALTER COLUMN priority SET DEFAULT 'LOW'")
        rows = [CsvRow(2, {
            "inventory_number": inventory, "category": category, "reporter_email": reporter["email"],
            "description": "Неисправность", "priority": "",
        })]
        self.conn.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(self.app_role)))
        try:
            result = import_requests(self.conn, rows, actor["employee_id"], actor["email"])
            self.assertEqual(result["rejected"], [])
            request_id = result["accepted"][0]["request_id"]
            self.assertEqual(self.conn.execute(
                "SELECT priority FROM repair_requests WHERE request_id = %s", (request_id,)
            ).fetchone()["priority"], "LOW")
        finally:
            self.conn.execute("RESET ROLE")

    def assert_priority_update_preserves_data_and_permissions(self):
        self.create_request("2100-01-01")
        data_sql = "SELECT * FROM repair_requests ORDER BY request_id"
        before = self.conn.execute(data_sql).fetchall()
        metadata_sql = """
            SELECT oid, proowner, proacl::text, prosecdef, proconfig
            FROM pg_proc
            WHERE oid = 'public.create_request(bigint,bigint,bigint,text,varchar)'::regprocedure
        """
        metadata = self.conn.execute(metadata_sql).fetchone()
        self.assertTrue(metadata["prosecdef"])
        self.assertEqual(metadata["proconfig"], ["search_path=public, pg_temp"])
        update = PRIORITY_UPDATE.read_text(encoding="utf-8-sig")
        for _ in range(2):
            self.conn.execute(update)
            self.assertEqual(self.conn.execute(metadata_sql).fetchone(), metadata)
            self.assertEqual(self.conn.execute(data_sql).fetchall(), before)
        self.assert_priority_uses_column_default()

    def test_priority_function_update_preserves_data_and_permissions(self):
        self.assert_priority_update_preserves_data_and_permissions()

    def test_priority_function_update_supports_schema_before_import(self):
        self.conn.execute("DROP FUNCTION public.create_request_as(bigint, bigint, bigint, bigint, text, varchar)")
        self.assert_priority_update_preserves_data_and_permissions()

    def test_priority_function_update_requires_existing_function(self):
        self.conn.execute("DROP FUNCTION public.create_request(bigint, bigint, bigint, text, varchar)")
        with self.assertRaisesRegex(psycopg.errors.UndefinedFunction, "public.create_request"), self.conn.transaction():
            self.conn.execute(PRIORITY_UPDATE.read_text(encoding="utf-8-sig"))

    def cleanup_creation_lock_fixture(self, department, reporter, equipment):
        self.conn.rollback()
        with self.conn.transaction():
            for table, field, key in (
                ("equipment", "equipment_id", equipment),
                ("employees", "employee_id", reporter),
                ("fault_categories", "fault_category_id", self.category),
                ("equipment_types", "equipment_type_id", self.equipment_type),
                ("rooms", "room_id", self.room),
                ("departments", "department_id", department),
            ):
                self.conn.execute(sql.SQL("DELETE FROM {} WHERE {} = %s").format(
                    sql.Identifier(table), sql.Identifier(field)
                ), (key,))
            self.conn.execute(
                "DELETE FROM audit_log WHERE table_name = 'employees' AND record_id = %s", (reporter,)
            )

    def test_priority_function_update_keeps_shared_creation_path(self):
        department, reporter = self.create_reporter()
        equipment = self.create_equipment()
        # Второе соединение должно видеть строки, чтобы взять блокировки.
        self.conn.commit()
        self.addCleanup(self.cleanup_creation_lock_fixture, department, reporter, equipment)

        self.conn.execute("SET LOCAL statement_timeout = '5s'")
        self.conn.execute("SET LOCAL lock_timeout = '250ms'")
        self.conn.execute(PRIORITY_UPDATE.read_text(encoding="utf-8-sig"))
        create = "SELECT public.create_request(%s, %s, %s, 'Проверка блокировки') AS request_id"
        params = (reporter, equipment, self.category)
        as_app = sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(self.app_role))
        with psycopg.connect(self.admin_dsn, connect_timeout=5, options="-c statement_timeout=5000") as blocker:
            for table, field, key in (
                ("employees", "employee_id", reporter),
                ("equipment", "equipment_id", equipment),
            ):
                with self.subTest(table=table), blocker.transaction(force_rollback=True):
                    # FOR NO KEY UPDATE конфликтует с FOR SHARE, но совместим
                    # с FOR KEY SHARE, который берут проверки внешних ключей.
                    blocker.execute(sql.SQL("SELECT 1 FROM {} WHERE {} = %s FOR NO KEY UPDATE").format(
                        sql.Identifier(table), sql.Identifier(field)
                    ), (key,))
                    with self.assertRaises(psycopg.errors.LockNotAvailable), self.conn.transaction(
                        force_rollback=True
                    ):
                        self.conn.execute(as_app)
                        self.conn.execute(create, params)

        # При NULL общая функция с временным STRICT пропускает выполнение.
        # Это проверяет делегирование без сравнения текста определения.
        self.conn.execute("""
            ALTER FUNCTION public.create_request_as(bigint, bigint, bigint, bigint, text, varchar) STRICT
        """)
        self.conn.execute(as_app)
        self.assertIsNone(self.conn.execute(create, params).fetchone()["request_id"])

    def test_monthly_opening_balance_cancellations_and_empty_month(self):
        self.create_request("2099-12-10", "CLOSED", "2100-01-10")
        self.create_request("2099-12-11", "CANCELLED", "2100-02-05")
        self.create_request("2099-12-12")
        self.create_request("2099-12-13", "CLOSED", "2099-12-14")
        self.create_request("2100-01-02", "CLOSED", "2100-02-10")
        self.create_request("2100-01-15", "CANCELLED", "2100-01-20")
        self.create_request("2100-02-01")
        self.create_request("2100-03-21")
        rows = self.monthly()
        self.assertEqual(
            [(r["month"], r["created_cnt"], r["closed_cnt"], r["cancelled_cnt"],
              r["month_delta"], r["backlog_end"], r["unknown_cancellations"]) for r in rows],
            [("2100-01", 2, 1, 1, 0, 3, 0), ("2100-02", 1, 1, 1, -1, 2, 0),
             ("2100-03", 0, 0, 0, 0, 2, 0)],
        )
        self.assertIsNone(rows[0]["prev_created_cnt"])
        self.assertEqual(rows[1]["created_change_percent"], -50)
        self.assertEqual(rows[2]["created_change_percent"], -100)

    def test_monthly_partial_month_and_exact_period_boundaries(self):
        self.create_request("2100-01-01", "CLOSED", "2100-01-15 00:00:00+00")
        self.create_request("2100-01-02", "CANCELLED", "2100-01-21 00:00:00+00")
        self.create_request("2100-01-14")
        self.create_request("2100-01-15 00:00:00+00")
        self.create_request("2100-01-20 23:59:59+00")
        self.create_request("2100-01-21 00:00:00+00")
        row, = self.monthly("2100-01-15", "2100-01-20")
        self.assertEqual(
            (row["created_cnt"], row["closed_cnt"], row["cancelled_cnt"], row["backlog_end"]),
            (2, 1, 0, 4),
        )

    def test_monthly_counts_later_cancellation_only_in_its_month(self):
        self.create_request("2100-01-10", "CANCELLED", "2100-02-01 00:00:00+00")
        january, february = self.monthly("2100-01-01", "2100-02-28")
        self.assertEqual((january["cancelled_cnt"], january["backlog_end"]), (0, 1))
        self.assertEqual((february["cancelled_cnt"], february["backlog_end"]), (1, 0))

    def test_monthly_does_not_invent_date_for_legacy_cancellation(self):
        self.create_request("2099-12-10", "CANCELLED")
        self.create_request("2100-02-10", "CANCELLED")
        rows = self.monthly()
        self.assertEqual([r["unknown_cancellations"] for r in rows], [1, 2, 2])
        for row in rows:
            self.assertIsNone(row["backlog_end"])
            self.assertIsNone(row["month_delta"])

    def test_monthly_future_legacy_cancellation_does_not_hide_earlier_balance(self):
        self.create_request("2100-02-10", "CANCELLED")
        january, february = self.monthly("2100-01-01", "2100-02-28")
        self.assertEqual(january["backlog_end"], 0)
        self.assertIsNone(february["backlog_end"])

    def test_monthly_empty_period_and_zero_denominator(self):
        rows = self.monthly()
        self.assertEqual(len(rows), 3)
        for row in rows:
            self.assertEqual(row["backlog_end"], 0)
            self.assertIsNone(row["created_change_percent"])

    def run_generator(self, *args, fail_refresh=False):
        connection = self.conn

        class RefreshFailure:
            def __getattr__(self, name):
                return getattr(connection, name)

            def execute(self, statement, *params, **kwargs):
                if statement == "SELECT public.refresh_category_summary()":
                    return connection.execute("SELECT 1 / 0")
                return connection.execute(statement, *params, **kwargs)

        @contextmanager
        def connect(**kwargs):
            # Настоящий PostgreSQL, но вместо commit - SAVEPOINT во внешней
            # тестовой транзакции. Все загрузки откатываются в tearDown.
            with connection.transaction():
                yield RefreshFailure() if fail_refresh else connection

        settings = {
            "POSTGRES_HOST": connection.info.host, "POSTGRES_PORT": str(connection.info.port),
            "POSTGRES_DB": self.database, "POSTGRES_USER": connection.info.user,
            "APP_DB_USER": self.app_role,
            "POSTGRES_PASSWORD": "unused_by_patched_connect",
        }
        with (
            patch.dict(os.environ, settings), patch.object(db, "load_dotenv"),
            patch.object(connection, "row_factory", tuple_row),
            patch.object(db.psycopg, "connect", side_effect=connect), redirect_stdout(io.StringIO()),
        ):
            gen_data.generate(*args)

    def assert_summary_is_current(self):
        actual = self.conn.execute("""
            SELECT fault_category_id, requests_total, requests_active, requests_closed,
                   requests_cancelled, repairs_failed
            FROM mv_category_summary ORDER BY fault_category_id
        """).fetchall()
        expected = self.conn.execute("""
            SELECT c.fault_category_id, count(r.request_id) AS requests_total,
                   count(r.request_id) FILTER (WHERE r.status IN ('NEW', 'ASSIGNED', 'IN_PROGRESS')) AS requests_active,
                   count(r.request_id) FILTER (WHERE r.status = 'CLOSED') AS requests_closed,
                   count(r.request_id) FILTER (WHERE r.status = 'CANCELLED') AS requests_cancelled,
                   count(res.request_id) FILTER (WHERE res.outcome = 'FAILURE') AS repairs_failed
            FROM fault_categories c
            LEFT JOIN repair_requests r ON r.fault_category_id = c.fault_category_id
            LEFT JOIN repair_results res ON res.request_id = r.request_id
            GROUP BY c.fault_category_id ORDER BY c.fault_category_id
        """).fetchall()
        self.assertEqual(actual, expected)

    def test_generators_keep_consistent_states_history_and_summary_on_reload(self):
        self.run_generator("demo")
        demo_ids = self.conn.execute("SELECT request_id FROM repair_requests ORDER BY request_id").fetchall()
        self.assertEqual(len(demo_ids), 1000)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM equipment").fetchone()["count"], 200)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM employees").fetchone()["count"], 60)
        with self.assertRaises(psycopg.errors.UniqueViolation):
            self.run_generator("demo")
        self.assertEqual(self.conn.execute("SELECT request_id FROM repair_requests ORDER BY request_id").fetchall(), demo_ids)
        self.assert_summary_is_current()
        for target in (1000, 200):
            with self.subTest(target=target):
                self.run_generator("benchmark", target, 2026)
                self.assert_summary_is_current()
                remaining = self.conn.execute("""
                    SELECT r.request_id FROM repair_requests r
                    JOIN equipment e ON e.equipment_id = r.equipment_id
                    WHERE e.inventory_number NOT LIKE 'BIG-%' ORDER BY r.request_id
                """).fetchall()
                self.assertEqual(remaining, demo_ids)
                self.assertEqual(self.conn.execute("""
                    SELECT count(*) AS invalid FROM repair_requests r
                    WHERE r.status IN ('NEW', 'ASSIGNED', 'CANCELLED')
                      AND EXISTS (SELECT 1 FROM repair_works w WHERE w.request_id = r.request_id)
                """).fetchone()["invalid"], 0)
                self.assertEqual(self.conn.execute("""
                    SELECT count(*) AS missing FROM repair_requests r
                    WHERE r.status = 'CANCELLED' AND NOT EXISTS (
                        SELECT 1 FROM request_status_history h
                        WHERE h.request_id = r.request_id AND h.to_status = 'CANCELLED'
                          AND h.changed_at > r.created_at
                    )
                """).fetchone()["missing"], 0)
                last = self.monthly("2025-01-01", "2026-12-31")[-1]
                active = self.conn.execute("""
                    SELECT count(*) AS total FROM repair_requests
                    WHERE status IN ('NEW', 'ASSIGNED', 'IN_PROGRESS')
                """).fetchone()["total"]
                self.assertEqual(last["backlog_end"], active)

    def test_refresh_failure_rolls_back_replacement_and_preserves_summary(self):
        self.run_generator("benchmark", 200, 2026)
        before = self.conn.execute("SELECT * FROM repair_requests ORDER BY request_id").fetchall()
        summary_before = self.conn.execute("SELECT * FROM mv_category_summary ORDER BY fault_category_id").fetchall()
        with self.assertRaises(psycopg.errors.DivisionByZero):
            self.run_generator("benchmark", 400, 42, fail_refresh=True)
        self.assertEqual(self.conn.execute("SELECT * FROM repair_requests ORDER BY request_id").fetchall(), before)
        self.assertEqual(
            self.conn.execute("SELECT * FROM mv_category_summary ORDER BY fault_category_id").fetchall(),
            summary_before,
        )
        self.assert_summary_is_current()
