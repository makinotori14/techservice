"""Контрольные расчёты Q3, Q6 и Q8 на заранее рассчитанных результатах.

Фикстура собирается с известными числами: ожидаемые значения заданы
литералами рядом с ручным расчётом, SQL-запросы из app/reports_sql.py
сравниваются с ними. В набор включены нулевые группы (категория без
заявок, техник без назначений) и граничные случаи периода: заявка ровно
на начало периода, ровно на последнюю секунду, сразу после конца,
закрытие ровно в порог SLA и закрытие в следующем месяце.

Фикстуры создаются администратором в одной транзакции и откатываются
после каждого теста, поэтому работа идёт в отдельной тестовой БД
(имя содержит segment test) с пустыми основными таблицами: Q3, Q6 и Q8
агрегируют данные всей БД, и посторонние строки исказили бы ожидаемые
литералы. Нужен только TEST_DATABASE_ADMIN_URL.
"""

import os
import re
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row

from app.reports_sql import CATEGORY_OVER_THRESHOLD, CLOSED_DURATION, TECHNICIAN_RATING

MAIN_TABLES = (
    "departments", "employees", "rooms", "equipment_types", "equipment",
    "fault_categories", "repair_requests", "request_participants", "repair_works", "repair_results",
)


def utc(*args):
    return datetime(*args, tzinfo=timezone.utc)


class ReportsControlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        admin_dsn = os.getenv("TEST_DATABASE_ADMIN_URL")
        if not admin_dsn:
            raise unittest.SkipTest("Для контрольных расчётов задайте TEST_DATABASE_ADMIN_URL тестовой БД.")
        settings = conninfo_to_dict(admin_dsn)
        database = settings.get("dbname", "")
        if not re.search(r"(^|[_-])test($|[_-])", database):
            raise RuntimeError("TEST_DATABASE_ADMIN_URL должен указывать на отдельную тестовую БД (имя с сегментом test).")
        with psycopg.connect(admin_dsn, connect_timeout=5) as conn:
            if conn.execute("SELECT " + " OR ".join(
                f"EXISTS (SELECT 1 FROM {table})" for table in MAIN_TABLES
            )).fetchone()[0]:
                raise RuntimeError(
                    "Контрольные расчёты требуют БД с подготовленной схемой и пустыми основными таблицами: "
                    "ожидаемые значения заданы литералами по всей БД. Существующие данные не удаляются; "
                    "создайте отдельную пустую тестовую БД и выполните setup_db.py."
                )
        cls.admin_dsn = admin_dsn

    def setUp(self):
        self.conn = psycopg.connect(self.admin_dsn, row_factory=dict_row, connect_timeout=5)
        self.addCleanup(self.conn.close)
        self.addCleanup(self.conn.rollback)
        self.conn.execute("SET LOCAL TIME ZONE 'UTC'")
        self.suffix = uuid4().hex[:8]

    def insert(self, statement, **values):
        cursor = self.conn.execute(statement, values)
        # INSERT ... RETURNING возвращает строку; вставки без RETURNING дают None
        return cursor.fetchone() if cursor.description is not None else None

    def build_fixture(self):
        """Фикстура из 10 заявок в трёх категориях с заранее известными числами.

        Период расчётов: март 2026 (date_from = 2026-03-01, date_to = 2026-03-31).
        Часы закрытия: r1 24.0 (февраль), r2 221.0, r3 24.0, r4 48.0 (закрыта
        в апреле), r7 72.0, r8 24.0, r9 24.0; минуты работ: r2 60, r3 90,
        r4 30, r7 60, r8 30, r9 15, r10 10.
        """
        suffix = self.suffix
        self.insert(
            "INSERT INTO departments (name) VALUES (%(name)s) RETURNING department_id",
            name=f"Отдел {suffix}",
        )
        employees = {}
        for tag, full_name, can_repair in (
            ("rep1", f"Заявитель 1 {suffix}", False),
            ("tech1", f"Техник 1 {suffix}", True),
            ("tech2", f"Техник 2 {suffix}", True),
            ("tech3", f"Техник 3 {suffix}", True),
        ):
            employees[tag] = self.insert(
                """
                INSERT INTO employees (department_id, full_name, email, password_hash, can_repair)
                VALUES (
                    (SELECT department_id FROM departments LIMIT 1), %(full_name)s,
                    %(email)s, 'x', %(can_repair)s
                ) RETURNING employee_id
                """,
                full_name=full_name,
                email=f"{tag}.{suffix}@test.example",
                can_repair=can_repair,
            )["employee_id"]
        self.reporter = employees["rep1"]
        self.t1, self.t2, self.t3 = employees["tech1"], employees["tech2"], employees["tech3"]
        self.insert("INSERT INTO equipment_types (name) VALUES (%(name)s)", name=f"Вид {suffix}")
        self.insert("INSERT INTO rooms (building, room_number) VALUES (%(b)s, %(n)s)", b=f"Корпус {suffix}", n="1")
        self.categories = {
            key: self.insert(
                "INSERT INTO fault_categories (name) VALUES (%(name)s) RETURNING fault_category_id",
                name=name,
            )["fault_category_id"]
            for key, name in (("A", f"Категория A {suffix}"), ("B", f"Категория B {suffix}"), ("C", f"Категория C {suffix}"))
        }

        # (ключ, категория, created_at, статус, приоритет, техник, работы, completed_at)
        plan = (
            ("r1", "A", utc(2026, 2, 20, 12), "CLOSED", "HIGH", self.t1, [60], utc(2026, 2, 21, 12)),
            ("r2", "A", utc(2026, 3, 1, 0, 0, 0), "CLOSED", "HIGH", self.t1, [40, 20], utc(2026, 3, 10, 5)),
            ("r3", "A", utc(2026, 3, 15, 10), "CLOSED", "MEDIUM", self.t1, [30, 30, 30], utc(2026, 3, 16, 10)),
            ("r4", "A", utc(2026, 3, 31, 23, 59, 59), "CLOSED", "HIGH", self.t1, [30], utc(2026, 4, 2, 23, 59, 59)),
            ("r5", "A", utc(2026, 3, 20, 12), "CANCELLED", "MEDIUM", None, [], None),
            ("r6", "A", utc(2026, 4, 1, 0, 0, 0), "NEW", "MEDIUM", None, [], None),
            ("r7", "B", utc(2026, 3, 5, 9), "CLOSED", "HIGH", self.t2, [60], utc(2026, 3, 8, 9)),
            ("r8", "B", utc(2026, 3, 10, 12), "CLOSED", "LOW", self.t2, [30], utc(2026, 3, 11, 12)),
            ("r9", "B", utc(2026, 3, 20, 8), "CLOSED", "LOW", self.t2, [15], utc(2026, 3, 21, 8)),
            ("r10", "A", utc(2026, 3, 25, 14), "IN_PROGRESS", "MEDIUM", self.t1, [10], None),
        )
        for index, (key, cat, created_at, status, priority, technician, works, completed_at) in enumerate(plan):
            equipment_id = self.insert(
                """
                INSERT INTO equipment (inventory_number, equipment_type_id, room_id, model_name)
                VALUES (%(inv)s, (SELECT equipment_type_id FROM equipment_types LIMIT 1),
                        (SELECT room_id FROM rooms LIMIT 1), 'Модель') RETURNING equipment_id
                """,
                inv=f"CTRL-{suffix}-{index:02d}",
            )["equipment_id"]
            request_id = self.insert(
                """
                INSERT INTO repair_requests (equipment_id, fault_category_id, description, priority, status, created_at)
                VALUES (%(equipment_id)s, %(category_id)s, %(description)s, %(priority)s, %(status)s, %(created_at)s)
                RETURNING request_id
                """,
                equipment_id=equipment_id,
                category_id=self.categories[cat],
                description=f"Контрольная заявка {key}",
                priority=priority,
                status=status,
                created_at=created_at,
            )["request_id"]
            self.insert(
                "INSERT INTO request_participants (request_id, role_in_request, employee_id, recorded_at)"
                " VALUES (%(request_id)s, 'REPORTER', %(employee_id)s, %(recorded_at)s)",
                request_id=request_id, employee_id=self.reporter, recorded_at=created_at,
            )
            for position, duration in enumerate(works):
                self.insert(
                    """
                    INSERT INTO repair_works (request_id, work_kind, description, duration_minutes, recorded_at)
                    VALUES (%(request_id)s, 'REPAIR', %(description)s, %(duration)s, %(recorded_at)s)
                    """,
                    request_id=request_id, description=f"Работа {key}-{position}",
                    duration=duration, recorded_at=created_at,
                )
            if technician is not None:
                self.insert(
                    "INSERT INTO request_participants (request_id, role_in_request, employee_id, recorded_at)"
                    " VALUES (%(request_id)s, 'TECHNICIAN', %(employee_id)s, %(recorded_at)s)",
                    request_id=request_id, employee_id=technician, recorded_at=created_at,
                )
            if completed_at is not None:
                self.insert(
                    """
                    INSERT INTO repair_results (request_id, outcome, conclusion, completed_at)
                    VALUES (%(request_id)s, 'SUCCESS', %(conclusion)s, %(completed_at)s)
                    """,
                    request_id=request_id, conclusion=f"Итог {key}", completed_at=completed_at,
                )

    def query_rows(self, query, params):
        return self.conn.execute(query, params).fetchall()

    def test_q3_threshold_and_zero_groups_and_period_bounds(self):
        self.build_fixture()
        period = {"date_from": date(2026, 3, 1), "date_to": date(2026, 3, 31)}
        # Март, порог 2: A = 5 заявок (r2..r5, r10), B = 3 (r7..r9), C = 0 (нулевая группа).
        rows = self.query_rows(CATEGORY_OVER_THRESHOLD, dict(period, threshold=2))
        self.assertEqual(
            [(row["category"], int(row["requests_cnt"])) for row in rows],
            [(f"Категория A {self.suffix}", 5), (f"Категория B {self.suffix}", 3)],
        )
        # Порог 3: B ровно на пороге исключается строгим HAVING count > threshold.
        rows = self.query_rows(CATEGORY_OVER_THRESHOLD, dict(period, threshold=3))
        self.assertEqual([row["category"] for row in rows], [f"Категория A {self.suffix}"])
        # Порог 0: нулевая группа C не попадает в выборку даже при пороге ноль.
        rows = self.query_rows(CATEGORY_OVER_THRESHOLD, dict(period, threshold=0))
        self.assertEqual(
            [row["category"] for row in rows],
            [f"Категория A {self.suffix}", f"Категория B {self.suffix}"],
        )
        # Границы периода: r1 (20.02) до начала и r6 (01.04 00:00) сразу после
        # конца не считаются; февральская выборка содержит только r1.
        rows = self.query_rows(CATEGORY_OVER_THRESHOLD, {"date_from": date(2026, 2, 1), "date_to": date(2026, 2, 28), "threshold": 0})
        self.assertEqual(
            [(row["category"], int(row["requests_cnt"])) for row in rows],
            [(f"Категория A {self.suffix}", 1)],
        )

    def test_q6_technician_rating_with_rank_tie_and_absent_technician(self):
        self.build_fixture()
        period = {"date_from": date(2026, 3, 1), "date_to": date(2026, 3, 31)}
        rows = self.query_rows(TECHNICIAN_RATING, period)
        # T1: назначено 4 (r2,r3,r4,r10), закрыто 3, в работе 1 (r10),
        #     минуты 60+90+30+10 = 190, среднее (221+24+48)/3 = 97.666.. -> 97.7.
        # T2: назначено 3 (r7,r8,r9), закрыто 3, в работе 0,
        #     минуты 60+30+15 = 105, среднее (72+24+24)/3 = 40.0.
        # Совпадение closed_cnt = 3 даёт обоим RANK = 1; различие assigned_cnt
        # даёт DENSE_RANK 1 и 2. T3 без назначений в период в выборку не входит.
        self.assertEqual(
            [
                (row["full_name"], int(row["assigned_cnt"]), int(row["closed_cnt"]), int(row["active_cnt"]),
                 int(row["work_minutes"]), float(row["avg_close_hours"]), int(row["rank_closed"]), int(row["rank_assigned"]))
                for row in rows
            ],
            [
                (f"Техник 1 {self.suffix}", 4, 3, 1, 190, 97.7, 1, 1),
                (f"Техник 2 {self.suffix}", 3, 3, 0, 105, 40.0, 1, 2),
            ],
        )
        self.assertNotIn(f"Техник 3 {self.suffix}", {row["full_name"] for row in rows})

    def test_q8_duration_rolls_up_with_sla_boundary_and_empty_period(self):
        self.build_fixture()
        period = {"date_from": date(2026, 3, 1), "date_to": date(2026, 3, 31)}
        # Закрытия в марте по completed_at: r2 221 ч (HIGH), r3 24 ч (MEDIUM),
        # r7 72 ч (HIGH), r8 24 ч (LOW), r9 24 ч (LOW); r4 закрыта 02.04 и не
        # входит. SLA 24 ч: ровно 24 ч считается в срок (<=). Медиана чётного
        # набора [24, 24, 24, 72, 221] = 24.0; ИТОГО: среднее 365/5 = 73.0,
        # в срок 3 из 5 = 60%. ROLLUP кладёт свёртку последней строкой.
        rows = self.query_rows(CLOSED_DURATION, dict(period, sla_hours=24))
        self.assertEqual(
            [
                (row["priority"], int(row["closed_cnt"]), float(row["avg_close_hours"]),
                 float(row["median_close_hours"]), float(row["max_close_hours"]),
                 int(row["on_time_cnt"]), float(row["on_time_percent"]))
                for row in rows
            ],
            [
                ("HIGH", 2, 146.5, 146.5, 221.0, 0, 0.0),
                ("LOW", 2, 24.0, 24.0, 24.0, 2, 100.0),
                ("MEDIUM", 1, 24.0, 24.0, 24.0, 1, 100.0),
                ("ИТОГО", 5, 73.0, 24.0, 221.0, 3, 60.0),
            ],
        )
        # Пустой период (май без закрытий): ROLLUP даёт единственную строку
        # свёртки даже на пустом множестве - ИТОГО с нулевым количеством
        # и NULL вместо средних и процентов.
        rows = self.query_rows(CLOSED_DURATION, {"date_from": date(2026, 5, 1), "date_to": date(2026, 5, 31), "sla_hours": 24})
        self.assertEqual(
            [
                (row["priority"], int(row["closed_cnt"]), row["avg_close_hours"],
                 row["median_close_hours"], row["max_close_hours"],
                 int(row["on_time_cnt"]), row["on_time_percent"])
                for row in rows
            ],
            [("ИТОГО", 0, None, None, None, 0, None)],
        )


if __name__ == "__main__":
    unittest.main()
