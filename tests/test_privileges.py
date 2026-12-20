import os
import re
import unittest
from uuid import uuid4

import bcrypt
import psycopg
from psycopg.conninfo import conninfo_to_dict


class PrivilegeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dsn = os.getenv("TEST_DATABASE_URL")
        if not cls.dsn:
            raise RuntimeError("Задайте TEST_DATABASE_URL для отдельной тестовой PostgreSQL.")
        try:
            cls.database = conninfo_to_dict(cls.dsn).get("dbname", "")
        except psycopg.ProgrammingError:
            raise RuntimeError("В TEST_DATABASE_URL указана некорректная строка подключения.") from None
        if cls.database != "techservice_review" and not re.search(r"(^|[_-])test($|[_-])", cls.database):
            raise RuntimeError("Проверки прав выполняются только в БД с сегментом test в имени.")
        cls.password_hash = bcrypt.hashpw(uuid4().hex.encode("ascii"), bcrypt.gensalt()).decode("ascii")

    def setUp(self):
        self.conn = psycopg.connect(self.dsn, connect_timeout=5)
        self.addCleanup(self.conn.close)
        self.addCleanup(self.conn.rollback)
        self.role = self.value("SELECT current_user")
        if self.value("SELECT rolsuper FROM pg_roles WHERE rolname = current_user"):
            raise RuntimeError(
                "TEST_DATABASE_URL указывает на суперпользователя: ограничения прав проверить нельзя."
            )
        if self.value("SELECT has_table_privilege(current_user, 'public.repair_requests', 'INSERT')"):
            raise RuntimeError("TEST_DATABASE_URL должен использовать ограниченную роль приложения.")

        suffix = uuid4().hex
        self.department = self.value(
            "INSERT INTO departments (name) VALUES (%s) RETURNING department_id", (f"Отдел {suffix}",)
        )
        self.room = self.value(
            "INSERT INTO rooms (building, room_number) VALUES (%s, '101') RETURNING room_id", (f"Корпус {suffix}",)
        )
        self.equipment_type = self.value(
            "INSERT INTO equipment_types (name) VALUES (%s) RETURNING equipment_type_id", (f"Вид {suffix}",)
        )
        self.category = self.value(
            "INSERT INTO fault_categories (name) VALUES (%s) RETURNING fault_category_id", (f"Категория {suffix}",)
        )
        self.technician = self.create_employee("Техник прав", can_repair=True)

    def value(self, statement, params=()):
        return self.conn.execute(statement, params).fetchone()[0]

    def create_employee(self, full_name, can_assign=False, can_repair=False):
        return self.value(
            """
            INSERT INTO employees (department_id, full_name, email, password_hash, can_assign, can_repair)
            VALUES (%s, %s, %s, %s, %s, %s) RETURNING employee_id
            """,
            (self.department, full_name, f"{uuid4().hex}@test.example", self.password_hash, can_assign, can_repair),
        )

    def create_equipment(self):
        return self.value(
            """
            INSERT INTO equipment (inventory_number, equipment_type_id, room_id, model_name)
            VALUES (%s, %s, %s, 'Модель прав') RETURNING equipment_id
            """,
            (f"PRIV-{uuid4().hex}", self.equipment_type, self.room),
        )

    def denied(self, statement, params=()):
        with self.assertRaises(psycopg.errors.InsufficientPrivilege), self.conn.transaction():
            self.conn.execute(statement, params)

    def test_application_functions_grant_execute_to_app_but_not_public(self):
        signatures = (
            "public.create_request(bigint,bigint,bigint,text,varchar)",
            "public.create_request_as(bigint,bigint,bigint,bigint,text,varchar)",
            "public.assign_request(bigint,bigint,bigint)",
            "public.cancel_request(bigint,bigint)",
            "public.add_repair_work(bigint,bigint,varchar,text,integer)",
            "public.complete_request(bigint,bigint,varchar,text)",
            "public.refresh_category_summary()",
        )
        for signature in signatures:
            with self.subTest(function=signature):
                # Вызов от приложения проходит и при случайной выдаче EXECUTE роли PUBLIC.
                app_can_execute, public_can_execute = self.conn.execute(
                    """
                    SELECT has_function_privilege(current_user, %s::regprocedure, 'EXECUTE'),
                           has_function_privilege('public', %s::regprocedure, 'EXECUTE')
                    """,
                    (signature, signature),
                ).fetchone()
                self.assertTrue(app_can_execute)
                self.assertFalse(public_can_execute, "У PUBLIC есть EXECUTE")

    def test_direct_write_to_requests_denied(self):
        equipment = self.create_equipment()
        # Заявитель хранится в request_participants, а не в repair_requests:
        # прямая вставка и правка заявок роли закрыты, изменение жизненного
        # цикла выполняется только бизнес-функциями
        self.denied(
            """
            INSERT INTO repair_requests (equipment_id, fault_category_id, description)
            VALUES (%s, %s, 'Напрямую, минуя функцию')
            """,
            (equipment, self.category),
        )
        self.denied(
            "UPDATE repair_requests SET status = 'CLOSED' WHERE request_id IS NULL"
        )
        self.denied("DELETE FROM repair_requests WHERE request_id IS NULL")
        self.assertEqual(
            self.value("SELECT count(*) FROM repair_requests WHERE equipment_id = %s", (equipment,)), 0
        )

    def test_direct_write_to_journals_and_service_tables_denied(self):
        self.denied(
            "INSERT INTO request_participants (request_id, role_in_request, employee_id) VALUES (0, 'REPORTER', 0)"
        )
        self.denied("DELETE FROM repair_works WHERE work_id IS NULL")
        self.denied("DELETE FROM request_status_history WHERE history_id IS NULL")
        self.denied(
            "INSERT INTO audit_log (table_name, record_id, operation) "
            "SELECT 'employees', 0, 'UPDATE' WHERE FALSE"
        )
        self.denied("UPDATE audit_log SET actor_id = NULL WHERE audit_id IS NULL")
        self.denied("DELETE FROM audit_log WHERE audit_id IS NULL")
        self.assertFalse(self.value(
            "SELECT has_sequence_privilege(current_user, 'public.audit_log_audit_id_seq', 'USAGE')"
        ))
        self.assertFalse(self.value(
            "SELECT has_function_privilege(current_user, 'public.fn_audit_row()', 'EXECUTE')"
        ))

    def test_app_cannot_delete_employees_or_equipment(self):
        self.denied("DELETE FROM employees WHERE employee_id IS NULL")
        self.denied("DELETE FROM equipment WHERE equipment_id IS NULL")

    def test_app_logging_defaults_preserve_email_constraint(self):
        settings = self.conn.execute(
            """
            SELECT current_setting('log_error_verbosity'),
                   current_setting('log_parameter_max_length'),
                   current_setting('log_parameter_max_length_on_error')
            """
        ).fetchone()
        self.assertEqual(settings, ("terse", "0", "0"))
        with self.assertRaises(psycopg.errors.CheckViolation) as expected, self.conn.transaction():
            self.conn.execute(
                "INSERT INTO employees (department_id, full_name, email, password_hash) "
                "VALUES (%s, 'Тест журналирования', %s, %s)",
                (self.department, f"invalid-{uuid4().hex}", self.password_hash),
            )
        self.assertEqual(expected.exception.diag.constraint_name, "ck_employees_email")

    def test_schema_and_ddl_denied(self):
        self.denied("CREATE TABLE zz_privilege_probe (id INTEGER)")
        self.denied("DROP TABLE departments")
        self.denied("ALTER TABLE employees DROP COLUMN full_name")
        self.assertEqual(self.value("SELECT count(*) FROM information_schema.tables "
                                    "WHERE table_schema = 'public' AND table_name = 'zz_privilege_probe'"), 0)

    def test_reference_crud_allowed(self):
        # Справочники приложение ведёт само: INSERT, UPDATE, DELETE разрешены
        name = f"Справочник {uuid4().hex}"
        department_id = self.value(
            "INSERT INTO departments (name) VALUES (%s) RETURNING department_id", (name,)
        )
        self.value("UPDATE departments SET name = %s WHERE department_id = %s RETURNING name",
                   (name + " (обновлён)", department_id))
        self.conn.execute("DELETE FROM departments WHERE department_id = %s", (department_id,))
        self.assertEqual(
            self.value("SELECT count(*) FROM departments WHERE department_id = %s", (department_id,)), 0
        )

    def test_audit_records_actor_from_session(self):
        # Прямое изменение справочника попадает в аудит от имени актёра из GUC
        original = self.value("SELECT full_name FROM employees WHERE employee_id = %s", (self.technician,))
        renamed = f"Техник прав {uuid4().hex[:6]}"
        self.conn.execute("SELECT set_config('app.employee_id', %s, TRUE)", (str(self.technician),))
        self.conn.execute("UPDATE employees SET full_name = %s WHERE employee_id = %s", (renamed, self.technician))
        operation, actor_id, old_name, new_name, changed_at, has_hash = self.conn.execute(
            """
            SELECT operation, actor_id, old_data->>'full_name', new_data->>'full_name',
                   changed_at, (old_data ? 'password_hash') OR (new_data ? 'password_hash')
            FROM audit_log
            WHERE table_name = 'employees' AND record_id = %s AND operation = 'UPDATE'
            ORDER BY audit_id DESC
            LIMIT 1
            """,
            (self.technician,),
        ).fetchone()
        self.assertEqual((operation, actor_id, old_name, new_name), ("UPDATE", self.technician, original, renamed))
        self.assertIsNotNone(changed_at)
        self.assertFalse(has_hash)
        # При изменении вне сеанса приложения автор остаётся NULL.
        self.conn.execute("SELECT set_config('app.employee_id', '', TRUE)")
        self.conn.execute("UPDATE employees SET full_name = %s WHERE employee_id = %s", (original, self.technician))
        self.assertIsNone(self.conn.execute(
            """
            SELECT actor_id FROM audit_log
            WHERE table_name = 'employees' AND record_id = %s AND operation = 'UPDATE'
            ORDER BY audit_id DESC LIMIT 1
            """,
            (self.technician,),
        ).fetchone()[0])

    def test_audit_records_request_lifecycle(self):
        reporter = self.create_employee("Заявитель прав")
        dispatcher = self.create_employee("Диспетчер прав", can_assign=True)
        equipment = self.create_equipment()
        request = self.value("SELECT public.create_request(%s, %s, %s, 'Неисправность')",
                             (reporter, equipment, self.category))
        self.value("SELECT public.assign_request(%s, %s, %s)", (request, dispatcher, self.technician))
        self.value("SELECT public.add_repair_work(%s, %s, 'REPAIR', 'Устранено', 15)",
                   (request, self.technician))
        self.value("SELECT public.complete_request(%s, %s, 'SUCCESS', 'Проверено')",
                   (request, self.technician))
        changes = self.conn.execute(
            """
            SELECT operation, actor_id, old_data->>'status', new_data->>'status'
            FROM audit_log WHERE table_name = 'repair_requests' AND record_id = %s
            ORDER BY audit_id
            """,
            (request,),
        ).fetchall()
        self.assertEqual(changes, [
            ("INSERT", reporter, None, "NEW"),
            ("UPDATE", dispatcher, "NEW", "ASSIGNED"),
            ("UPDATE", self.technician, "ASSIGNED", "IN_PROGRESS"),
            ("UPDATE", self.technician, "IN_PROGRESS", "CLOSED"),
        ])


class SummaryRefreshTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dsn = os.getenv("TEST_DATABASE_URL")
        if not cls.dsn:
            raise RuntimeError("Задайте TEST_DATABASE_URL для отдельной тестовой PostgreSQL.")
        cls.password_hash = bcrypt.hashpw(uuid4().hex.encode("ascii"), bcrypt.gensalt()).decode("ascii")

    def setUp(self):
        self.conn = psycopg.connect(self.dsn, connect_timeout=5)
        self.addCleanup(self.conn.close)
        self.addCleanup(self.conn.rollback)

    def fixture(self):
        suffix = uuid4().hex
        self.department = self.value(
            "INSERT INTO departments (name) VALUES (%s) RETURNING department_id", (f"Отдел {suffix}",)
        )
        self.room = self.value(
            "INSERT INTO rooms (building, room_number) VALUES (%s, '101') RETURNING room_id", (f"Корпус {suffix}",)
        )
        self.equipment_type = self.value(
            "INSERT INTO equipment_types (name) VALUES (%s) RETURNING equipment_type_id", (f"Вид {suffix}",)
        )
        self.category = self.value(
            "INSERT INTO fault_categories (name) VALUES (%s) RETURNING fault_category_id", (f"Категория {suffix}",)
        )
        self.reporter = self.value(
            """
            INSERT INTO employees (department_id, full_name, email, password_hash)
            VALUES (%s, 'Заявитель', %s, %s) RETURNING employee_id
            """,
            (self.department, f"{suffix}@test.example", self.password_hash),
        )
        self.equipment = self.value(
            """
            INSERT INTO equipment (inventory_number, equipment_type_id, room_id, model_name)
            VALUES (%s, %s, %s, 'Модель сводки') RETURNING equipment_id
            """,
            (f"SUM-{suffix}", self.equipment_type, self.room),
        )

    def value(self, statement, params=()):
        return self.conn.execute(statement, params).fetchone()[0]

    def summary_row(self):
        return self.conn.execute(
            """
            SELECT requests_total, requests_active, requests_closed, requests_cancelled, refreshed_at
            FROM mv_category_summary WHERE fault_category_id = %s
            """,
            (self.category,),
        ).fetchone()

    def source_counts(self):
        return self.conn.execute(
            """
            SELECT count(*) FILTER (WHERE TRUE),
                   count(*) FILTER (WHERE status IN ('NEW', 'ASSIGNED', 'IN_PROGRESS')),
                   count(*) FILTER (WHERE status = 'CLOSED'),
                   count(*) FILTER (WHERE status = 'CANCELLED')
            FROM repair_requests WHERE fault_category_id = %s
            """,
            (self.category,),
        ).fetchone()

    def test_refresh_builds_snapshot_and_app_role_cannot_refresh_directly(self):
        self.fixture()
        # Первое обновление создаёт строку категории с нулями
        self.value("SELECT public.refresh_category_summary()")
        baseline = self.summary_row()
        self.assertEqual(baseline[:4], (0, 0, 0, 0))
        self.assertIsNotNone(baseline[4])

        # Заявка видна источнику, но ещё не снимку: сводка - снимок, а не VIEW
        request_id = self.value(
            "SELECT public.create_request(%s, %s, %s, 'Сводка не видит заявку до обновления')",
            (self.reporter, self.equipment, self.category),
        )
        self.assertEqual(self.summary_row()[:4], (0, 0, 0, 0))
        self.assertEqual(self.source_counts(), (1, 1, 0, 0))

        # Повторное обновление через функцию приводит снимок к источнику
        refreshed_at = self.value("SELECT public.refresh_category_summary()")
        total, active, closed, cancelled = self.summary_row()[:4]
        self.assertEqual((total, active, closed, cancelled), self.source_counts())
        self.assertEqual(self.summary_row()[4], refreshed_at)
        self.assertEqual(self.value(
            "SELECT min(refreshed_at) FROM mv_category_summary"
        ), refreshed_at)

        # Напрямую REFRESH роль приложения выполнить не может: только функция.
        # После отказа транзакция продолжается, заявка остаётся на месте
        with self.assertRaises(psycopg.errors.InsufficientPrivilege), self.conn.transaction():
            self.conn.execute("REFRESH MATERIALIZED VIEW mv_category_summary")
        self.assertEqual(self.value("SELECT status FROM repair_requests WHERE request_id = %s", (request_id,)), "NEW")
