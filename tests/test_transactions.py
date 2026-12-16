"""Настоящие COMMIT/ROLLBACK и два независимых подключения в отдельной тестовой БД."""

import os
import re
import threading
import time
import unittest
from concurrent.futures import Future
from uuid import uuid4

import bcrypt
import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row


CONNECTION_OPTIONS = "-c statement_timeout=20000 -c lock_timeout=15000 -c idle_in_transaction_session_timeout=30000"
DATABASE_IDENTITY = """
    SELECT current_database(), oid, pg_postmaster_start_time()
    FROM pg_database WHERE datname = current_database()
"""


class TransactionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app_dsn = os.getenv("TEST_DATABASE_URL")
        cls.admin_dsn = os.getenv("TEST_DATABASE_ADMIN_URL")
        if not cls.app_dsn or not cls.admin_dsn:
            raise unittest.SkipTest("Задайте TEST_DATABASE_URL и TEST_DATABASE_ADMIN_URL отдельной тестовой БД.")
        for dsn in (cls.app_dsn, cls.admin_dsn):
            try:
                database = conninfo_to_dict(dsn).get("dbname", "")
            except psycopg.ProgrammingError:
                raise RuntimeError("Некорректная строка подключения к тестовой БД.") from None
            if database != "techservice_review" and not re.search(r"(^|[_-])test($|[_-])", database):
                raise RuntimeError("Транзакционные тесты разрешены только в БД с сегментом test в имени.")
        with psycopg.connect(cls.admin_dsn, connect_timeout=5) as admin:
            identity = admin.execute(DATABASE_IDENTITY).fetchone()
        with psycopg.connect(cls.app_dsn, connect_timeout=5) as app:
            if app.execute(DATABASE_IDENTITY).fetchone() != identity:
                raise RuntimeError("Подключения должны указывать на одну и ту же тестовую БД и сервер.")
            cls.app_role = app.execute("SELECT current_user").fetchone()[0]
            if app.execute("SELECT has_table_privilege(current_user, 'public.repair_requests', 'INSERT')").fetchone()[0]:
                raise RuntimeError("TEST_DATABASE_URL должен использовать ограниченную роль приложения, не администратора.")
        cls.password_hash = bcrypt.hashpw(uuid4().hex.encode("ascii"), bcrypt.gensalt()).decode("ascii")

    def setUp(self):
        self.admin = psycopg.connect(
            self.admin_dsn, autocommit=True, connect_timeout=5, options=CONNECTION_OPTIONS,
        )
        self.clients = []
        self.threads = []
        self.fixture_ready = False
        self.demo_schema = None
        self.suffix = uuid4().hex
        # LIFO: сначала остановить клиентов, затем удалить только свои фикстуры.
        self.addCleanup(self.admin.close)
        self.addCleanup(self.cleanup_fixtures)
        self.addCleanup(self.close_clients)
        self.admin.execute("SET search_path = public, pg_catalog")
        with self.admin.transaction():
            self.department = self.value(self.admin,
                "INSERT INTO departments (name) VALUES (%s) RETURNING department_id", (f"TX {self.suffix}",))
            self.room = self.value(self.admin,
                "INSERT INTO rooms (building, room_number) VALUES (%s, '1') RETURNING room_id", (f"TX {self.suffix}",))
            self.equipment_type = self.value(self.admin,
                "INSERT INTO equipment_types (name) VALUES (%s) RETURNING equipment_type_id", (f"TX {self.suffix}",))
            self.category = self.value(self.admin,
                "INSERT INTO fault_categories (name) VALUES (%s) RETURNING fault_category_id", (f"TX {self.suffix}",))
            self.users = {}
            for name, assign, repair in (
                ("reporter", False, False), ("dispatcher_a", True, False), ("dispatcher_b", True, False),
                ("technician_a", False, True), ("technician_b", False, True),
            ):
                self.users[name] = self.value(self.admin, """
                    INSERT INTO employees (department_id, full_name, email, password_hash, can_assign, can_repair)
                    VALUES (%s, %s, %s, %s, %s, %s) RETURNING employee_id
                """, (self.department, name, f"tx-{self.suffix}-{name}@test.example", self.password_hash, assign, repair))
            self.inventory = f"TX-{self.suffix}"
            self.equipment = self.value(self.admin, """
                INSERT INTO equipment (inventory_number, equipment_type_id, room_id, model_name)
                VALUES (%s, %s, %s, 'Тест транзакций') RETURNING equipment_id
            """, (self.inventory, self.equipment_type, self.room))
            self.request_id = self.value(self.admin,
                "SELECT public.create_request(%s, %s, %s, 'Проверка транзакций')",
                (self.users["reporter"], self.equipment, self.category))
        # Фикстура фиксируется: иначе второе подключение её не увидит.
        self.fixture_ready = True

    @staticmethod
    def value(conn, statement, params=()):
        return conn.execute(statement, params).fetchone()[0]

    def app_connection(self):
        conn = psycopg.connect(self.app_dsn, autocommit=True, connect_timeout=5, options=CONNECTION_OPTIONS)
        conn.isolation_level = psycopg.IsolationLevel.READ_COMMITTED
        self.clients.append(conn)
        return conn

    def close_clients(self):
        for conn in self.clients:
            if not conn.closed:
                try:
                    conn.cancel()
                except psycopg.Error:
                    pass
        for thread in self.threads:
            if thread.ident is not None:
                thread.join(timeout=5)
        for conn in self.clients:
            conn.close()
        self.assertFalse(any(thread.is_alive() for thread in self.threads), "Не завершился поток подключения PostgreSQL.")

    def cleanup_fixtures(self):
        with self.admin.transaction():
            if self.demo_schema:
                self.admin.execute(sql.SQL("DROP TABLE {}.assignment").format(sql.Identifier(self.demo_schema)))
                self.admin.execute(sql.SQL("DROP SCHEMA {}").format(sql.Identifier(self.demo_schema)))
            if not self.fixture_ready:
                return
            self.admin.execute("DELETE FROM repair_requests WHERE request_id = %s AND equipment_id = %s",
                               (self.request_id, self.equipment))
            self.admin.execute("DELETE FROM equipment WHERE equipment_id = %s AND inventory_number = %s",
                               (self.equipment, self.inventory))
            user_ids = list(self.users.values())
            self.admin.execute("DELETE FROM employees WHERE employee_id = ANY(%s)", (user_ids,))
            # Удаление также пишет аудит. Убираем записи только своих request_id / employee_id.
            self.admin.execute("""
                DELETE FROM audit_log
                WHERE (table_name = 'repair_requests' AND record_id = %s)
                   OR (table_name = 'employees' AND record_id = ANY(%s))
            """, (self.request_id, user_ids))
            for table, key, record_id in (
                ("fault_categories", "fault_category_id", self.category),
                ("equipment_types", "equipment_type_id", self.equipment_type),
                ("rooms", "room_id", self.room), ("departments", "department_id", self.department),
            ):
                self.admin.execute(sql.SQL("DELETE FROM {} WHERE {} = %s").format(
                    sql.Identifier(table), sql.Identifier(key)), (record_id,))

    def snapshot(self, conn):
        result = {}
        with conn.cursor(row_factory=dict_row) as cur:
            for table, order in (
                ("repair_requests", "request_id"), ("request_participants", "role_in_request"),
                ("repair_works", "work_id"), ("repair_results", "request_id"),
                ("request_status_history", "history_id"),
            ):
                result[table] = cur.execute(sql.SQL("SELECT * FROM public.{} WHERE request_id = %s ORDER BY {}").format(
                    sql.Identifier(table), sql.Identifier(order)), (self.request_id,)).fetchall()
            result["audit_log"] = cur.execute("""
                SELECT * FROM public.audit_log
                WHERE table_name = 'repair_requests' AND record_id = %s ORDER BY audit_id
            """, (self.request_id,)).fetchall()
        return result

    def assign(self, conn, dispatcher="dispatcher_a", technician="technician_a"):
        return self.value(conn, "SELECT public.assign_request(%s, %s, %s)",
                          (self.request_id, self.users[dispatcher], self.users[technician]))

    def prepare_in_progress(self, conn):
        self.assign(conn)
        self.value(conn, "SELECT public.add_repair_work(%s, %s, 'DIAGNOSTICS', 'Диагностика', 15)",
                   (self.request_id, self.users["technician_a"]))

    def complete(self, conn):
        return self.value(conn, "SELECT public.complete_request(%s, %s, 'SUCCESS', 'Ремонт завершён')",
                          (self.request_id, self.users["technician_a"]))

    def as_app_role(self):
        self.admin.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(self.app_role)))

    def assert_journals(self, state, transitions):
        expected = []
        previous = "NEW"
        for status, actor in transitions:
            expected.append((previous, status, actor))
            previous = status
        self.assertEqual([(r["from_status"], r["to_status"], r["actor_id"])
                          for r in state["request_status_history"]], expected)
        self.assertEqual([(r["operation"], r["new_data"]["status"], r["actor_id"])
                          for r in state["audit_log"]],
                         [("INSERT", "NEW", self.users["reporter"])] +
                         [("UPDATE", status, actor) for status, actor in transitions])

    def assert_assigned(self, state, dispatcher="dispatcher_a", technician="technician_a"):
        self.assertEqual(state["repair_requests"][0]["status"], "ASSIGNED")
        self.assertEqual({r["role_in_request"]: r["employee_id"] for r in state["request_participants"]}, {
            "REPORTER": self.users["reporter"], "DISPATCHER": self.users[dispatcher], "TECHNICIAN": self.users[technician],
        })
        self.assertEqual(state["repair_works"], [])
        self.assertEqual(state["repair_results"], [])
        self.assert_journals(state, [("ASSIGNED", self.users[dispatcher])])

    def assert_closed(self, state):
        self.assertEqual(state["repair_requests"][0]["status"], "CLOSED")
        self.assertEqual(len(state["repair_results"]), 1)
        self.assertEqual((state["repair_results"][0]["outcome"], state["repair_results"][0]["conclusion"]),
                         ("SUCCESS", "Ремонт завершён"))
        self.assertEqual(len(state["repair_works"]), 1)
        self.assertEqual({r["role_in_request"]: r["employee_id"] for r in state["request_participants"]}, {
            "REPORTER": self.users["reporter"], "DISPATCHER": self.users["dispatcher_a"],
            "TECHNICIAN": self.users["technician_a"],
        })
        self.assert_journals(state, [
            ("ASSIGNED", self.users["dispatcher_a"]), ("IN_PROGRESS", self.users["technician_a"]),
            ("CLOSED", self.users["technician_a"]),
        ])

    def install_failure_trigger(self, status, actor):
        function = sql.Identifier("public", "tx_fail_" + self.suffix)
        trigger = "zz_tx_fail_" + self.suffix
        self.admin.execute(sql.SQL("""
            CREATE FUNCTION {}() RETURNS TRIGGER LANGUAGE plpgsql
            SET search_path = public, pg_temp AS $$
            BEGIN
                IF (SELECT count(*) FROM request_participants WHERE request_id = NEW.request_id) <> 3
                   OR NOT EXISTS (
                       SELECT 1 FROM audit_log WHERE table_name = 'repair_requests'
                         AND record_id = NEW.request_id AND operation = 'UPDATE'
                         AND new_data->>'status' = NEW.status AND actor_id = TG_ARGV[0]::bigint
                   ) OR NOT EXISTS (
                       SELECT 1 FROM request_status_history WHERE request_id = NEW.request_id
                         AND to_status = NEW.status AND actor_id = TG_ARGV[0]::bigint
                   ) THEN
                    RAISE EXCEPTION 'TX_PRECONDITION_FAILED: не все записи созданы';
                END IF;
                IF NEW.status = 'CLOSED' AND (
                    NOT EXISTS (SELECT 1 FROM repair_results WHERE request_id = NEW.request_id)
                    OR NOT EXISTS (SELECT 1 FROM repair_works WHERE request_id = NEW.request_id)
                ) THEN
                    RAISE EXCEPTION 'TX_PRECONDITION_FAILED: отсутствуют работы или результат';
                END IF;
                RAISE EXCEPTION 'TX_AFTER_WRITES:%', NEW.status;
            END;
            $$
        """).format(function))
        # PostgreSQL исполняет AFTER-триггеры по имени: zz_ идёт после tr_ аудита и истории.
        self.admin.execute(sql.SQL("""
            CREATE TRIGGER {} AFTER UPDATE ON public.repair_requests FOR EACH ROW
            WHEN (NEW.request_id = {} AND NEW.status = {}) EXECUTE FUNCTION {}({})
        """).format(sql.Identifier(trigger), sql.Literal(self.request_id), sql.Literal(status),
                    function, sql.Literal(str(self.users[actor]))))
        return trigger

    def test_assignment_commits_participants_status_history_and_audit(self):
        conn = self.app_connection()
        with conn.transaction():
            self.assertEqual(self.assign(conn), self.request_id)
        self.assert_assigned(self.snapshot(self.admin))

    def test_completion_commits_result_status_history_and_audit(self):
        conn = self.app_connection()
        self.prepare_in_progress(conn)
        works = self.snapshot(self.admin)["repair_works"]
        with conn.transaction():
            self.assertEqual(self.complete(conn), self.request_id)
        state = self.snapshot(self.admin)
        self.assert_closed(state)
        self.assertEqual(state["repair_works"], works)

    def check_rollback_after_writes(self, status):
        # DDL и инъекция ошибки существуют только в этой транзакции и всегда откатываются.
        with self.admin.transaction(force_rollback=True):
            self.as_app_role()
            if status == "CLOSED":
                self.prepare_in_progress(self.admin)
            before = self.snapshot(self.admin)
            self.admin.execute("RESET ROLE")
            actor = "dispatcher_a" if status == "ASSIGNED" else "technician_a"
            trigger = self.install_failure_trigger(status, actor)
            self.as_app_role()
            operation = self.assign if status == "ASSIGNED" else self.complete
            # SAVEPOINT нужен, чтобы после серверной ошибки прочитать состояние той же транзакции.
            with self.assertRaisesRegex(psycopg.errors.RaiseException, f"TX_AFTER_WRITES:{status}"), self.admin.transaction():
                operation(self.admin)
            self.assertEqual(self.snapshot(self.admin), before)
            self.admin.execute("RESET ROLE")
            self.admin.execute(sql.SQL("DROP TRIGGER {} ON public.repair_requests").format(sql.Identifier(trigger)))
            self.as_app_role()
            self.assertEqual(operation(self.admin), self.request_id)
            if status == "ASSIGNED":
                self.assert_assigned(self.snapshot(self.admin))
            else:
                self.assert_closed(self.snapshot(self.admin))
        self.assertEqual(self.snapshot(self.admin)["repair_requests"][0]["status"], "NEW")

    def test_assignment_error_after_all_writes_rolls_back_everything(self):
        self.check_rollback_after_writes("ASSIGNED")

    def test_completion_error_after_all_writes_rolls_back_everything(self):
        self.check_rollback_after_writes("CLOSED")

    def wait_for_block(self, waiting_pid, blocking_pid, outcome):
        deadline = time.monotonic() + 5
        pause = threading.Event()
        while time.monotonic() < deadline:
            if outcome.done():
                outcome.result()  # Показываем настоящую ошибку, если второй клиент не дождался блокировки.
                self.fail("Второе назначение завершилось, не ожидая первое.")
            if self.value(self.admin, "SELECT %s = ANY(pg_blocking_pids(%s))", (blocking_pid, waiting_pid)):
                return
            pause.wait(0.01)
        self.fail("PostgreSQL не подтвердил ожидание блокировки второго подключения.")

    def concurrent_assignment(self, first_commits):
        first, second = self.app_connection(), self.app_connection()
        self.assertNotEqual(first.info.backend_pid, second.info.backend_pid)
        baseline = self.snapshot(self.admin)
        started = threading.Event()
        outcome = Future()

        def assign_second():
            try:
                started.set()
                with second.transaction():
                    result = self.assign(second, "dispatcher_b", "technician_b")
                outcome.set_result(result)
            except Exception as error:
                outcome.set_exception(error)

        thread = threading.Thread(target=assign_second, name=f"assign-{self.suffix}", daemon=True)
        self.threads.append(thread)
        with first.transaction(force_rollback=not first_commits):
            self.assertEqual(self.assign(first), self.request_id)
            thread.start()
            self.assertTrue(started.wait(timeout=5), "Не запустилось второе подключение.")
            self.wait_for_block(second.info.backend_pid, first.info.backend_pid, outcome)
            self.assertFalse(outcome.done())
            self.assertEqual(self.snapshot(self.admin), baseline, "Другое подключение увидело незафиксированные изменения.")
        if first_commits:
            with self.assertRaisesRegex(psycopg.errors.RaiseException, "Заявка уже обработана"):
                outcome.result(timeout=5)
            self.assert_assigned(self.snapshot(self.admin))
        else:
            self.assertEqual(outcome.result(timeout=5), self.request_id)
            self.assert_assigned(self.snapshot(self.admin), "dispatcher_b", "technician_b")

    def test_concurrent_assignment_first_commit_rejects_second(self):
        self.concurrent_assignment(first_commits=True)

    def test_concurrent_assignment_first_rollback_allows_second(self):
        self.concurrent_assignment(first_commits=False)

    def test_naive_assignment_loses_first_update(self):
        schema = "tx_demo_" + self.suffix
        table = sql.Identifier(schema, "assignment")
        with self.admin.transaction():
            self.admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
            self.admin.execute(sql.SQL("CREATE TABLE {} (equipment_id bigint PRIMARY KEY, technician_id bigint)").format(table))
            self.admin.execute(sql.SQL("INSERT INTO {} VALUES (1, NULL)").format(table))
            self.admin.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(sql.Identifier(schema), sql.Identifier(self.app_role)))
            self.admin.execute(sql.SQL("GRANT SELECT, UPDATE ON {} TO {}").format(table, sql.Identifier(self.app_role)))
        self.demo_schema = schema
        first, second = self.app_connection(), self.app_connection()
        select = sql.SQL("SELECT technician_id FROM {} WHERE equipment_id = 1").format(table)
        update = sql.SQL("UPDATE {} SET technician_id = %s WHERE equipment_id = 1").format(table)
        # Обе транзакции читают NULL до первого UPDATE. Порядок задан явно, без случайных задержек.
        with second.transaction():
            with first.transaction():
                self.assertIsNone(self.value(first, select))
                self.assertIsNone(self.value(second, select))
                first.execute(update, (self.users["technician_a"],))
            self.assertEqual(self.value(self.admin, select), self.users["technician_a"])
            second.execute(update, (self.users["technician_b"],))
        self.assertEqual(self.value(self.admin, select), self.users["technician_b"])
        # Наивный пример не меняет ни одну настоящую заявку или её ограничения.
        self.assertEqual(self.snapshot(self.admin)["repair_requests"][0]["status"], "NEW")
