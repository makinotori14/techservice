import csv
import io
import os
import re
import unittest
from unittest.mock import patch
from uuid import uuid4

import bcrypt
import psycopg
from psycopg.conninfo import conninfo_to_dict

from backend import request_import


class TechserviceIntegrationTests(unittest.TestCase):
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
            raise RuntimeError(
                "Укажите в TEST_DATABASE_URL явное имя тестовой БД, например techservice_test. "
                "Также поддерживается подготовленная techservice_review."
            )
        cls.password = uuid4().hex.encode("ascii")
        cls.password_hash = bcrypt.hashpw(cls.password, bcrypt.gensalt()).decode("ascii")

    def setUp(self):
        self.conn = psycopg.connect(self.dsn, connect_timeout=5)
        self.addCleanup(self.conn.close)
        self.addCleanup(self.conn.rollback)
        if self.value("SELECT current_database()") != self.database:
            raise RuntimeError("Подключение установлено не к той тестовой БД, которая указана в TEST_DATABASE_URL.")

        suffix = uuid4().hex
        self.department = self.value(
            "INSERT INTO departments (name) VALUES (%s) RETURNING department_id", (f"Отдел {suffix}",)
        )
        self.room = self.value(
            "INSERT INTO rooms (building, room_number) VALUES (%s, '101') RETURNING room_id",
            (f"Корпус {suffix}",),
        )
        self.equipment_type = self.value(
            "INSERT INTO equipment_types (name) VALUES (%s) RETURNING equipment_type_id",
            (f"Вид {suffix}",),
        )
        self.category = self.value(
            "INSERT INTO fault_categories (name) VALUES (%s) RETURNING fault_category_id",
            (f"Категория {suffix}",),
        )
        self.reporter = self.create_employee("Заявитель")
        self.dispatcher = self.create_employee("Диспетчер", can_assign=True)
        self.technician = self.create_employee("Техник", can_repair=True)
        self.inventory_number = f"TEST-{suffix}"
        self.equipment = self.create_equipment(self.inventory_number)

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

    def create_equipment(self, inventory_number):
        return self.value(
            """
            INSERT INTO equipment (inventory_number, equipment_type_id, room_id, model_name)
            VALUES (%s, %s, %s, 'Тестовая модель') RETURNING equipment_id
            """,
            (inventory_number, self.equipment_type, self.room),
        )

    def create_request(self):
        return self.value(
            "SELECT public.create_request(%s, %s, %s, 'Оборудование не включается')",
            (self.reporter, self.equipment, self.category),
        )

    def assign_request(self, request_id):
        return self.value(
            "SELECT public.assign_request(%s, %s, %s)", (request_id, self.dispatcher, self.technician)
        )

    def add_work(self, request_id, technician, kind="DIAGNOSTICS"):
        return self.value(
            "SELECT public.add_repair_work(%s, %s, %s, 'Проведена проверка', 15)",
            (request_id, technician, kind),
        )

    def status(self, request_id):
        return self.value("SELECT status FROM repair_requests WHERE request_id = %s", (request_id,))

    def participants(self, request_id):
        return self.conn.execute(
            "SELECT role_in_request, employee_id FROM request_participants WHERE request_id = %s",
            (request_id,),
        ).fetchall()

    def import_rows(self, rows, *, malformed_first=False):
        category = self.value("SELECT name FROM fault_categories WHERE fault_category_id = %s", (self.category,))
        reporter_email = self.value("SELECT email FROM employees WHERE employee_id = %s", (self.reporter,))
        output = io.StringIO(newline="")
        writer = csv.writer(output, delimiter=";")
        writer.writerow(request_import.CSV_COLUMNS)
        if malformed_first:
            output.write("bad;row\n")
        for values in rows:
            row = {
                "inventory_number": self.inventory_number, "category": category,
                "reporter_email": reporter_email, "description": "Неисправность", "priority": "",
                **values,
            }
            writer.writerow([row[field] for field in request_import.CSV_COLUMNS])
        email = self.value("SELECT email FROM employees WHERE employee_id = %s", (self.dispatcher,))
        return request_import.import_requests(
            self.conn, request_import.parse_csv(output.getvalue().encode("utf-8")), self.dispatcher, email,
        )

    def test_import_partial_success_default_priority_and_audit_author(self):
        second_inventory = f"TEST-{uuid4().hex}"
        self.create_equipment(second_inventory)
        result = self.import_rows([
            {"inventory_number": "DOES-NOT-EXIST"}, {}, {},
            {"priority": "URGENT"}, {"inventory_number": second_inventory, "priority": "HIGH"},
        ])
        self.assertEqual([row["line"] for row in result["accepted"]], [3, 6])
        self.assertEqual([row["line"] for row in result["rejected"]], [2, 4, 5])
        self.assertIn("активная заявка", result["rejected"][1]["reason"])
        for row, priority in zip(result["accepted"], ("MEDIUM", "HIGH")):
            request_id = row["request_id"]
            self.assertEqual(self.status(request_id), "NEW")
            self.assertEqual(self.participants(request_id), [("REPORTER", self.reporter)])
            self.assertEqual(self.value("SELECT priority FROM repair_requests WHERE request_id = %s", (request_id,)), priority)
            self.assertEqual(self.value(
                "SELECT actor_id FROM audit_log WHERE table_name = 'repair_requests' AND record_id = %s",
                (request_id,),
            ), self.dispatcher)
        self.assertEqual(self.value(
            "SELECT count(*) FROM pg_class WHERE relnamespace = pg_my_temp_schema() AND relname LIKE 'request_import_%%'"
        ), 0)

    def test_import_missing_category_reporter_and_required_fields(self):
        result = self.import_rows([
            {"category": "Не существует"}, {"reporter_email": "missing@test.example"},
            {"description": "   "}, {"inventory_number": "x" * 61}, {},
        ])
        self.assertEqual(len(result["accepted"]), 1)
        self.assertEqual(len(result["rejected"]), 4)
        self.assertIn("Категория", result["rejected"][0]["reason"])
        self.assertIn("Заявитель", result["rejected"][1]["reason"])
        self.assertIn("Описание", result["rejected"][2]["reason"])

    def test_import_wrong_field_count_does_not_block_next_row(self):
        result = self.import_rows([{}], malformed_first=True)
        self.assertEqual(result["accepted"][0]["line"], 3)
        self.assertEqual(result["rejected"][0]["line"], 2)
        self.assertIn("получено 2", result["rejected"][0]["reason"])

    def test_import_repeat_does_not_duplicate_active_request(self):
        first = self.import_rows([{}])
        second = self.import_rows([{}])
        self.assertEqual(len(first["accepted"]), 1)
        self.assertEqual(second["accepted"], [])
        self.assertIn("активная заявка", second["rejected"][0]["reason"])
        self.assertEqual(self.value("SELECT count(*) FROM repair_requests WHERE equipment_id = %s", (self.equipment,)), 1)

    def test_import_inactive_equipment_and_reporter(self):
        self.conn.execute("UPDATE equipment SET is_active = FALSE WHERE equipment_id = %s", (self.equipment,))
        result = self.import_rows([{}])
        self.assertIn("эксплуатации", result["rejected"][0]["reason"])
        self.conn.execute("UPDATE equipment SET is_active = TRUE WHERE equipment_id = %s", (self.equipment,))
        self.conn.execute("UPDATE employees SET is_active = FALSE WHERE employee_id = %s", (self.reporter,))
        result = self.import_rows([{}])
        self.assertIn("отключена", result["rejected"][0]["reason"])
        self.assertEqual(result["accepted"], [])

    def test_import_rechecks_dispatcher_and_identity(self):
        self.conn.execute("UPDATE employees SET can_assign = FALSE WHERE employee_id = %s", (self.dispatcher,))
        with self.assertRaises(request_import.ImportPermissionError):
            self.import_rows([{}])
        self.conn.execute("UPDATE employees SET can_assign = TRUE, is_active = FALSE WHERE employee_id = %s", (self.dispatcher,))
        with self.assertRaises(request_import.ImportPermissionError):
            self.import_rows([{}])
        self.conn.execute("UPDATE employees SET is_active = TRUE WHERE employee_id = %s", (self.dispatcher,))
        rows = request_import.parse_csv((";".join(request_import.CSV_COLUMNS) + "\na;b;c;d;\n").encode())
        with self.assertRaises(request_import.ImportPermissionError):
            request_import.import_requests(self.conn, rows, self.dispatcher, "another@test.example")

    def test_creation_on_behalf_requires_dispatcher(self):
        with self.assertRaises(psycopg.errors.RaiseException), self.conn.transaction():
            self.value(
                "SELECT public.create_request_as(%s, %s, %s, %s, 'Неисправность')",
                (self.reporter, self.dispatcher, self.equipment, self.category),
            )

    def test_import_row_failure_after_writes_rolls_back_row_and_audit(self):
        second_inventory = f"TEST-{uuid4().hex}"
        self.create_equipment(second_inventory)
        original = request_import._import_row

        def fail_first(cur, row, actor_id):
            request_id = original(cur, row, actor_id)
            if row["source_line"] == 2:
                cur.execute("DO $$ BEGIN RAISE EXCEPTION 'Проверка отката строки'; END $$")
            return request_id

        with patch.object(request_import, "_import_row", side_effect=fail_first):
            result = self.import_rows([{}, {"inventory_number": second_inventory}])
        self.assertEqual(len(result["accepted"]), 1)
        self.assertEqual(result["rejected"][0]["reason"], "Проверка отката строки")
        self.assertEqual(self.value("SELECT count(*) FROM repair_requests WHERE equipment_id = %s", (self.equipment,)), 0)
        self.assertEqual(self.value(
            "SELECT count(*) FROM audit_log WHERE table_name = 'repair_requests' AND actor_id = %s", (self.dispatcher,)
        ), 1)

    def test_import_unexpected_error_rolls_back_entire_batch(self):
        second_inventory = f"TEST-{uuid4().hex}"
        self.create_equipment(second_inventory)
        original = request_import._import_row

        def fail_second(cur, row, actor_id):
            if row["source_line"] == 3:
                cur.execute("SELECT 1 / 0")
            return original(cur, row, actor_id)

        with patch.object(request_import, "_import_row", side_effect=fail_second), self.assertRaises(psycopg.errors.DivisionByZero):
            self.import_rows([{}, {"inventory_number": second_inventory}])
        self.assertEqual(self.value("SELECT count(*) FROM repair_requests WHERE fault_category_id = %s", (self.category,)), 0)
        self.assertEqual(self.value(
            "SELECT count(*) FROM audit_log WHERE table_name = 'repair_requests' AND actor_id = %s", (self.dispatcher,)
        ), 0)

    def test_create_request(self):
        request_id = self.create_request()
        self.assertEqual(self.status(request_id), "NEW")
        self.assertEqual(
            self.value("SELECT priority FROM repair_requests WHERE request_id = %s", (request_id,)), "MEDIUM"
        )
        self.assertEqual(self.participants(request_id), [("REPORTER", self.reporter)])

    def test_create_request_with_null_priority(self):
        request_id = self.value(
            "SELECT public.create_request(%s, %s, %s, 'Неисправность', %s)",
            (self.reporter, self.equipment, self.category, None),
        )
        self.assertEqual(
            self.value("SELECT priority FROM repair_requests WHERE request_id = %s", (request_id,)), "MEDIUM"
        )

    def test_create_request_with_explicit_priority(self):
        for priority in ("LOW", "MEDIUM", "HIGH"):
            with self.subTest(priority=priority):
                equipment = self.create_equipment(f"TEST-{uuid4().hex}")
                request_id = self.value(
                    "SELECT public.create_request(%s, %s, %s, 'Неисправность', %s)",
                    (self.reporter, equipment, self.category, priority),
                )
                self.assertEqual(
                    self.value("SELECT priority FROM repair_requests WHERE request_id = %s", (request_id,)), priority
                )

    def test_empty_or_invalid_priority_is_rejected(self):
        for priority in ("", "URGENT"):
            with self.subTest(priority=priority):
                with self.assertRaises(psycopg.errors.CheckViolation), self.conn.transaction():
                    self.value(
                        "SELECT public.create_request(%s, %s, %s, 'Неисправность', %s)",
                        (self.reporter, self.equipment, self.category, priority),
                    )
                self.assertEqual(
                    self.value("SELECT count(*) FROM repair_requests WHERE equipment_id = %s", (self.equipment,)), 0
                )

    def test_duplicate_active_request_rolls_back(self):
        request_id = self.create_request()
        # В открытой транзакции transaction() создаёт точку сохранения для ожидаемой ошибки.
        with self.assertRaises(psycopg.errors.UniqueViolation) as error, self.conn.transaction():
            self.create_request()
        self.assertEqual(error.exception.diag.constraint_name, "uq_equipment_active_request")
        requests = self.conn.execute(
            "SELECT request_id FROM repair_requests WHERE equipment_id = %s", (self.equipment,)
        ).fetchall()
        self.assertEqual(requests, [(request_id,)])
        self.assertEqual(self.participants(request_id), [("REPORTER", self.reporter)])

    def test_assign_technician(self):
        request_id = self.create_request()
        self.assertEqual(self.assign_request(request_id), request_id)
        self.assertEqual(self.status(request_id), "ASSIGNED")
        self.assertCountEqual(
            self.participants(request_id),
            [("REPORTER", self.reporter), ("DISPATCHER", self.dispatcher), ("TECHNICIAN", self.technician)],
        )

    def test_first_and_following_work(self):
        request_id = self.create_request()
        self.assign_request(request_id)
        first = self.add_work(request_id, self.technician)
        self.assertEqual(self.status(request_id), "IN_PROGRESS")
        second = self.add_work(request_id, self.technician, "TEST")
        self.assertEqual(self.status(request_id), "IN_PROGRESS")
        works = self.conn.execute(
            "SELECT work_id, work_kind FROM repair_works WHERE request_id = %s ORDER BY work_id", (request_id,)
        ).fetchall()
        self.assertEqual(works, [(first, "DIAGNOSTICS"), (second, "TEST")])
        history = self.conn.execute(
            "SELECT from_status, to_status FROM request_status_history WHERE request_id = %s ORDER BY history_id",
            (request_id,),
        ).fetchall()
        self.assertEqual(history, [("NEW", "ASSIGNED"), ("ASSIGNED", "IN_PROGRESS")])

    def check_completion(self, outcome):
        request_id = self.create_request()
        self.assign_request(request_id)
        self.add_work(request_id, self.technician)
        conclusion = "Диагностика и проверка завершены"
        completed = self.value(
            "SELECT public.complete_request(%s, %s, %s, %s)", (request_id, self.technician, outcome, conclusion)
        )
        self.assertEqual(completed, request_id)
        self.assertEqual(self.status(request_id), "CLOSED")
        result = self.conn.execute(
            "SELECT outcome, conclusion FROM repair_results WHERE request_id = %s", (request_id,)
        ).fetchone()
        self.assertEqual(result, (outcome, conclusion))

    def test_complete_success(self):
        self.check_completion("SUCCESS")

    def test_complete_failure(self):
        self.check_completion("FAILURE")

    def test_unassigned_technician_cannot_add_work(self):
        request_id = self.create_request()
        self.assign_request(request_id)
        other_technician = self.create_employee("Другой техник", can_repair=True)
        with (
            self.assertRaisesRegex(psycopg.errors.RaiseException, "только назначенный техник"),
            self.conn.transaction(),
        ):
            self.add_work(request_id, other_technician)
        self.assertEqual(self.status(request_id), "ASSIGNED")
        self.assertEqual(self.value("SELECT count(*) FROM repair_works WHERE request_id = %s", (request_id,)), 0)

    def test_equipment_create_edit_and_deactivate(self):
        equipment = self.conn.execute(
            "SELECT inventory_number, model_name, is_active FROM equipment WHERE equipment_id = %s", (self.equipment,)
        ).fetchone()
        self.assertEqual(equipment, (self.inventory_number, "Тестовая модель", True))
        updated = self.conn.execute(
            "UPDATE equipment SET model_name = %s WHERE equipment_id = %s RETURNING model_name, is_active",
            ("Новая модель", self.equipment),
        ).fetchone()
        self.assertEqual(updated, ("Новая модель", True))
        active = self.value(
            "UPDATE equipment SET is_active = FALSE WHERE equipment_id = %s RETURNING is_active", (self.equipment,)
        )
        self.assertIs(active, False)

    def test_unique_inventory_and_used_reference(self):
        with self.assertRaises(psycopg.errors.UniqueViolation), self.conn.transaction():
            self.create_equipment(self.inventory_number)
        with (
            self.assertRaises((psycopg.errors.ForeignKeyViolation, psycopg.errors.RestrictViolation)),
            self.conn.transaction(),
        ):
            self.conn.execute("DELETE FROM equipment_types WHERE equipment_type_id = %s", (self.equipment_type,))
        self.assertEqual(
            self.value("SELECT count(*) FROM equipment WHERE inventory_number = %s", (self.inventory_number,)), 1
        )
        self.assertEqual(
            self.value("SELECT count(*) FROM equipment_types WHERE equipment_type_id = %s", (self.equipment_type,)), 1
        )

    def test_employee_password_hash_and_deactivation(self):
        employee_id = self.create_employee("Новый сотрудник")
        password_hash, active = self.conn.execute(
            "SELECT password_hash, is_active FROM employees WHERE employee_id = %s", (employee_id,)
        ).fetchone()
        self.assertTrue(bcrypt.checkpw(self.password, password_hash.encode("ascii")))
        self.assertIs(active, True)
        active = self.value(
            "UPDATE employees SET is_active = FALSE WHERE employee_id = %s RETURNING is_active", (employee_id,)
        )
        self.assertIs(active, False)
