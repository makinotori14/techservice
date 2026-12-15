"""Демо-наполнение: 200 единиц оборудования и 1 000 заявок с историей."""

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import bcrypt
import psycopg
from dotenv import load_dotenv
from faker import Faker

ROOT = Path(__file__).resolve().parent.parent
INSERTS = {
    path.stem.removeprefix("insert_"): path.read_text(encoding="utf-8")
    for path in (ROOT / "sql" / "data").glob("insert_*.sql")
}


def insert(conn, query_name, **values):
    return conn.execute(INSERTS[query_name], values).fetchone()[0]


def generate_demo():
    load_dotenv(ROOT / ".env")
    fake = Faker("ru_RU")
    fake.seed_instance(42)

    with psycopg.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=int(os.environ["POSTGRES_PORT"]),
        dbname=os.environ["POSTGRES_DB"],
        user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        connect_timeout=5,
    ) as conn:
        departments = [
            insert(conn, "department", name=name)
            for name in ("ИТ-служба", "Бухгалтерия", "Отдел кадров", "Маркетинг", "Логистика")
        ]
        employees = []
        for i in range(60):
            employees.append(insert(
                conn, "employee",
                department_id=departments[0] if i < 15 else fake.random_element(departments),
                full_name=fake.name(),
                email=f"employee{i + 1}@demo.example",
                password_hash=bcrypt.hashpw(b"demo123", bcrypt.gensalt()).decode(),
                can_assign=i < 5,
                can_repair=5 <= i < 15,
                is_active=True,
            ))
        dispatchers = employees[:5]
        technicians = employees[5:15]

        rooms = [
            insert(conn, "room", building=f"Корпус {building}", room_number=str(number))
            for building in range(1, 4)
            for number in range(101, 111)
        ]
        equipment_types = [
            (insert(conn, "equipment_type", name=name), models)
            for name, models in (
                ("Компьютер", ("Lenovo ThinkCentre M70s", "HP ProDesk 400")),
                ("Ноутбук", ("Lenovo ThinkPad E14", "HP ProBook 450")),
                ("Монитор", ("Dell P2422H", "Samsung S24R350")),
                ("Принтер", ("HP LaserJet Pro M404", "Canon i-SENSYS LBP6030")),
                ("Проектор", ("Epson EB-X49", "BenQ MS550")),
            )
        ]
        faults = [
            (insert(conn, "fault_category", name=name), description)
            for name, description in (
                ("Не включается", "Оборудование не реагирует на кнопку включения."),
                ("Самопроизвольное отключение", "Оборудование отключается во время работы."),
                ("Нестабильная работа", "При работе периодически возникают сбои."),
            )
        ]

        for i in range(200):
            equipment_type_id, models = fake.random_element(equipment_types)
            equipment_id = insert(
                conn, "equipment",
                inventory_number=f"DEMO-{i + 1:05d}",
                equipment_type_id=equipment_type_id,
                room_id=fake.random_element(rooms),
                model_name=fake.random_element(models),
                is_active=True,
            )
            first_date = fake.date_time_between(
                start_date=datetime(2026, 1, 1, tzinfo=timezone.utc),
                end_date=datetime(2026, 9, 1, tzinfo=timezone.utc),
                tzinfo=timezone.utc,
            )

            # Предыдущие заявки завершены; активной может быть только последняя.
            for j in range(5):
                status = (
                    ("NEW", "ASSIGNED", "IN_PROGRESS", "CLOSED", "CANCELLED")[i % 5]
                    if j == 4 else fake.random_element(("CLOSED", "CLOSED", "CANCELLED"))
                )
                created_at = first_date + timedelta(days=j * 7)
                fault_id, description = fake.random_element(faults)
                request_id = insert(
                    conn, "repair_request",
                    equipment_id=equipment_id,
                    fault_category_id=fault_id,
                    description=description,
                    priority=fake.random_element(("LOW", "MEDIUM", "HIGH")),
                    status=status,
                    created_at=created_at,
                )
                insert(
                    conn, "request_participant",
                    request_id=request_id,
                    role_in_request="REPORTER",
                    employee_id=fake.random_element(employees),
                    recorded_at=created_at,
                )
                if status == "CANCELLED":
                    # При INSERT в итоговом статусе триггер истории не срабатывает.
                    conn.execute(
                        """
                        INSERT INTO request_status_history
                            (request_id, from_status, to_status, actor_id, changed_at)
                        SELECT request_id, 'NEW', 'CANCELLED', employee_id, %s
                        FROM request_participants
                        WHERE request_id = %s AND role_in_request = 'REPORTER'
                        """,
                        (created_at + timedelta(hours=1), request_id),
                    )
                if status in ("NEW", "CANCELLED"):
                    continue

                assigned_at = created_at + timedelta(hours=1)
                for role, candidates in (("DISPATCHER", dispatchers), ("TECHNICIAN", technicians)):
                    insert(
                        conn, "request_participant",
                        request_id=request_id,
                        role_in_request=role,
                        employee_id=fake.random_element(candidates),
                        recorded_at=assigned_at,
                    )
                if status == "ASSIGNED":
                    continue

                recorded_at = assigned_at + timedelta(hours=1)
                works = [("DIAGNOSTICS", "Проведена диагностика неисправности.")]
                if status == "CLOSED":
                    works += [
                        ("REPAIR", "Выполнены ремонтные работы."),
                        ("TEST", "Проверена работа оборудования после ремонта."),
                    ]
                for kind, description in works:
                    duration = fake.random_int(min=15, max=90)
                    recorded_at += timedelta(minutes=duration)
                    insert(
                        conn, "repair_work",
                        request_id=request_id,
                        work_kind=kind,
                        description=description,
                        duration_minutes=duration,
                        recorded_at=recorded_at,
                    )
                if status == "CLOSED":
                    outcome = fake.random_element(("SUCCESS", "SUCCESS", "SUCCESS", "FAILURE"))
                    insert(
                        conn, "repair_result",
                        request_id=request_id,
                        outcome=outcome,
                        conclusion=(
                            "Неисправность устранена, оборудование исправно."
                            if outcome == "SUCCESS" else
                            "Устранить неисправность не удалось, требуется замена оборудования."
                        ),
                        completed_at=recorded_at + timedelta(minutes=10),
                    )

        # Снимок сводки по категориям после наполнения данных
        conn.execute("SELECT public.refresh_category_summary()")

    print("Созданы 60 сотрудников, 200 единиц оборудования и 1 000 заявок с историей.")
    print("Почта: employee1@demo.example … employee60@demo.example; пароль: demo123")


if __name__ == "__main__":
    generate_demo()
