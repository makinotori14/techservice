import os
import re
import unittest
from uuid import uuid4

import bcrypt
import psycopg
from psycopg.conninfo import conninfo_to_dict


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
