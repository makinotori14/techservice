"""Демо-данные и масштабируемый набор для замеров производительности.

    python scripts/gen_data.py --mode demo
    python scripts/gen_data.py --mode benchmark --requests 100000

demo: 60 сотрудников, 200 единиц оборудования, 1 000 заявок, seed 42.
Повторная загрузка завершается ошибкой уникальности без изменения данных.

benchmark: не менее --requests заявок (по умолчанию 100 000), seed 2026.
Набор с BIG- и @big.example заменяется целиком, демо-данные не затрагиваются.
Массовые вставки выполняются COPY, справочники переиспользуются.

Каждый режим выполняется одной транзакцией, включая обновление сводки.
"""

import argparse
import os
import random
import time
from datetime import datetime, timedelta, timezone
from math import ceil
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

SEED_DATE = datetime(2025, 1, 6, tzinfo=timezone.utc)
END_DATE = datetime(2026, 11, 20, tzinfo=timezone.utc)

DISPATCHERS = 5
TECHNICIANS = 15
REPORTERS = 80

DEPARTMENT_NAMES = (
    "ИТ-служба",
    "Бухгалтерия",
    "Отдел кадров",
    "Маркетинг",
    "Логистика",
)
EQUIPMENT_TYPES = (
    ("Компьютер", ("Lenovo ThinkCentre M70s", "HP ProDesk 400", "Acer Veriton X2630")),
    ("Ноутбук", ("Lenovo ThinkPad E14", "HP ProBook 450", "ASUS VivoBook 15")),
    ("Монитор", ("Dell P2422H", "Samsung S24R350", "LG 24MK400")),
    (
        "Принтер",
        ("HP LaserJet Pro M404", "Canon i-SENSYS LBP6030", "Brother HL-L2350DW"),
    ),
    ("Проектор", ("Epson EB-X49", "BenQ MS550", "ViewSonic PA503W")),
)
FAULT_CATEGORIES = (
    (
        "Не включается",
        (
            "Оборудование не реагирует на кнопку включения.",
            "При нажатии кнопки питания нет признаков работы.",
        ),
    ),
    (
        "Самопроизвольное отключение",
        (
            "Оборудование отключается во время работы.",
            "Устройство периодически перезагружается без видимых причин.",
        ),
    ),
    (
        "Нестабильная работа",
        (
            "При работе периодически возникают сбои.",
            "Наблюдаются ошибки и зависания в процессе работы.",
        ),
    ),
)
WORK_TEXTS = {
    "DIAGNOSTICS": (
        "Проведена диагностика неисправности.",
        "Выполнена аппаратная диагностика узлов.",
    ),
    "REPAIR": (
        "Выполнены ремонтные работы.",
        "Заменены изношенные компоненты.",
        "Восстановлены настройки и соединения.",
    ),
    "TEST": (
        "Проверена работа оборудования после ремонта.",
        "Проведено тестирование под нагрузкой.",
    ),
}
CONCLUSION_SUCCESS = "Неисправность устранена, оборудование исправно."
CONCLUSION_FAILURE = (
    "Устранить неисправность не удалось, требуется замена оборудования."
)


def insert(conn, query_name, **values):
    return conn.execute(INSERTS[query_name], values).fetchone()[0]


def admin_connection():
    load_dotenv(ROOT / ".env")
    return psycopg.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=int(os.environ["POSTGRES_PORT"]),
        dbname=os.environ["POSTGRES_DB"],
        user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        connect_timeout=5,
    )


def generate_demo(seed=42):
    """Небольшой набор с известными логинами для демонстрации интерфейса."""
    fake = Faker("ru_RU")
    fake.seed_instance(seed)

    with admin_connection() as conn:
        departments = [
            insert(conn, "department", name=name)
            for name in DEPARTMENT_NAMES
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
            (insert(conn, "equipment_type", name=name), models[:2])
            for name, models in EQUIPMENT_TYPES
        ]
        faults = [
            (insert(conn, "fault_category", name=name), descriptions[0])
            for name, descriptions in FAULT_CATEGORIES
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
                works = [("DIAGNOSTICS", WORK_TEXTS["DIAGNOSTICS"][0])]
                if status == "CLOSED":
                    works += [
                        ("REPAIR", WORK_TEXTS["REPAIR"][0]),
                        ("TEST", WORK_TEXTS["TEST"][0]),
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
                        conclusion=CONCLUSION_SUCCESS if outcome == "SUCCESS" else CONCLUSION_FAILURE,
                        completed_at=recorded_at + timedelta(minutes=10),
                    )

        conn.execute("SELECT public.refresh_category_summary()")

    print("Созданы 60 сотрудников, 200 единиц оборудования и 1 000 заявок с историей.")
    print("Почта: employee1@demo.example … employee60@demo.example; пароль: demo123")


def get_or_create(conn, query_name, select_sql, **values):
    row = conn.execute(select_sql, values).fetchone()
    if row is None:
        return insert(conn, query_name, **values)
    return row[0]


def wipe_benchmark_data(conn):
    """Удаляет прежний большой набор; каскад чистит участников, работы,
    результаты и историю статусов. Демо-данные не соответствуют маскам
    BIG- и @big.example, поэтому не затрагиваются."""
    conn.execute("""
        DELETE FROM repair_requests
        WHERE equipment_id IN (
            SELECT equipment_id FROM equipment WHERE inventory_number LIKE 'BIG-%'
        )
        """)
    conn.execute("DELETE FROM equipment WHERE inventory_number LIKE 'BIG-%'")
    conn.execute("DELETE FROM employees WHERE email LIKE '%@big.example'")


def ensure_references(conn):
    departments = [
        get_or_create(
            conn,
            "department",
            "SELECT department_id FROM departments WHERE name = %(name)s",
            name=name,
        )
        for name in DEPARTMENT_NAMES
    ]
    rooms = [
        get_or_create(
            conn,
            "room",
            "SELECT room_id FROM rooms WHERE building = %(building)s AND room_number = %(room_number)s",
            building=f"Корпус {building}",
            room_number=str(number),
        )
        for building in range(1, 4)
        for number in range(101, 111)
    ]
    types = [
        (
            get_or_create(
                conn,
                "equipment_type",
                "SELECT equipment_type_id FROM equipment_types WHERE name = %(name)s",
                name=name,
            ),
            models,
        )
        for name, models in EQUIPMENT_TYPES
    ]
    faults = [
        (
            get_or_create(
                conn,
                "fault_category",
                "SELECT fault_category_id FROM fault_categories WHERE name = %(name)s",
                name=name,
            ),
            descriptions,
        )
        for name, descriptions in FAULT_CATEGORIES
    ]
    return departments, rooms, types, faults


def create_employees(conn, fake, departments):
    """100 собственных сотрудников набора: 5 диспетчеров, 15 техников, 80 заявителей."""
    password_hash = bcrypt.hashpw(b"big123", bcrypt.gensalt()).decode()
    employees = []
    counter = 0
    for count, kind, can_assign, can_repair in (
        (DISPATCHERS, "disp", True, False),
        (TECHNICIANS, "tech", False, True),
        (REPORTERS, "empl", False, False),
    ):
        for _ in range(count):
            counter += 1
            employees.append(
                insert(
                    conn,
                    "employee",
                    department_id=fake.random_element(departments),
                    full_name=fake.unique.name(),
                    email=f"big-{kind}{counter:03d}@big.example",
                    password_hash=password_hash,
                    can_assign=can_assign,
                    can_repair=can_repair,
                    is_active=True,
                )
            )
    return employees


def generate_meta(rng, equipment_count, types, faults, employees):
    """Готовит в памяти метаданные оборудования и заявок с полной историей."""
    equipment_meta = []
    requests_meta = []
    for eq_index in range(equipment_count):
        type_id, models = types[rng.randrange(len(types))]
        fault_id, fault_texts = faults[rng.randrange(len(faults))]
        room_id = rng.randrange(30)  # позиция в списке помещений
        is_active = rng.random() >= 0.03
        inventory_number = f"BIG-{eq_index + 1:06d}"
        model = models[rng.randrange(len(models))]

        created_at = SEED_DATE + timedelta(
            seconds=rng.randrange(
                int((END_DATE - SEED_DATE).total_seconds() - 220 * 24 * 3600)
            )
        )
        count = rng.randint(4, 6)
        for position in range(count):
            last = position == count - 1
            if last and is_active:
                status = rng.choices(
                    ("CLOSED", "CANCELLED", "NEW", "ASSIGNED", "IN_PROGRESS"),
                    weights=(60, 12, 15, 8, 5),
                )[0]
            else:
                status = rng.choices(("CLOSED", "CANCELLED"), weights=(88, 12))[0]

            meta = {
                "eq_index": eq_index,
                "fault_id": fault_id,
                "description": rng.choice(fault_texts),
                "priority": rng.choices(
                    ("LOW", "MEDIUM", "HIGH"), weights=(20, 55, 25)
                )[0],
                "status": status,
                "created_at": created_at,
                "reporter": rng.randrange(len(employees)),
                "works": [],
                "result": None,
                "cancelled_at": created_at + timedelta(hours=1) if status == "CANCELLED" else None,
            }

            if status not in ("NEW", "CANCELLED"):
                meta["dispatcher"] = rng.randrange(DISPATCHERS)
                meta["technician"] = rng.randrange(
                    DISPATCHERS, DISPATCHERS + TECHNICIANS
                )
                recorded_at = created_at + timedelta(hours=rng.randint(1, 8))
                meta["assigned_at"] = recorded_at

                if status == "ASSIGNED":
                    kinds = []
                elif status == "IN_PROGRESS":
                    kinds = ["DIAGNOSTICS"] + (["REPAIR"] if rng.random() < 0.5 else [])
                else:
                    kinds = ["DIAGNOSTICS", "REPAIR", "TEST"]
                    if rng.random() < 0.35:
                        kinds.insert(2, "REPAIR")

                for kind in kinds:
                    duration = rng.randint(15, 240)
                    recorded_at += timedelta(minutes=duration)
                    meta["works"].append(
                        (
                            kind,
                            rng.choice(WORK_TEXTS[kind]),
                            duration,
                            recorded_at,
                        )
                    )

                if status == "CLOSED":
                    outcome = rng.choices(("SUCCESS", "FAILURE"), weights=(75, 25))[0]
                    meta["result"] = (
                        outcome,
                        (
                            CONCLUSION_SUCCESS
                            if outcome == "SUCCESS"
                            else CONCLUSION_FAILURE
                        ),
                        recorded_at + timedelta(minutes=rng.randint(5, 120)),
                    )

            requests_meta.append(meta)
            created_at += timedelta(days=rng.randint(5, 35))

        equipment_meta.append((inventory_number, type_id, room_id, model, is_active))
    return equipment_meta, requests_meta


def generate_benchmark(requests_target=100_000, seed=2026):
    fake = Faker("ru_RU")
    fake.seed_instance(seed)
    rng = random.Random(seed)
    started = time.monotonic()

    with admin_connection() as conn:
        # Одна транзакция на весь набор, сбой откатывает его полностью
        wipe_benchmark_data(conn)
        departments, rooms, types, faults = ensure_references(conn)
        employees = create_employees(conn, fake, departments)
        dispatchers, technicians = (
            employees[:DISPATCHERS],
            employees[DISPATCHERS : DISPATCHERS + TECHNICIANS],
        )

        equipment_count = ceil(requests_target / 4)
        equipment_meta, requests_meta = generate_meta(
            rng, equipment_count, types, faults, employees
        )

        with conn.cursor() as cur:
            with cur.copy(
                "COPY equipment (inventory_number, equipment_type_id, room_id, model_name, is_active) FROM STDIN"
            ) as copy:
                for (
                    inventory_number,
                    type_id,
                    room_id,
                    model,
                    is_active,
                ) in equipment_meta:
                    copy.write_row(
                        (
                            inventory_number,
                            type_id,
                            rooms[room_id],
                            model,
                            is_active,
                        )
                    )

            # Идентификаторы возвращаются в порядке вставки, identity нарастает построчно внутри одной команды COPY
            equipment_ids = [
                row[0]
                for row in cur.execute(
                    "SELECT equipment_id FROM equipment WHERE inventory_number LIKE 'BIG-%' "
                    "ORDER BY equipment_id"
                )
            ]

            max_request_id = cur.execute(
                "SELECT COALESCE(MAX(request_id), 0) FROM repair_requests"
            ).fetchone()[0]
            with cur.copy(
                "COPY repair_requests (equipment_id, fault_category_id, description, priority, status, created_at) FROM STDIN"
            ) as copy:
                for meta in requests_meta:
                    copy.write_row(
                        (
                            equipment_ids[meta["eq_index"]],
                            meta["fault_id"],
                            meta["description"],
                            meta["priority"],
                            meta["status"],
                            meta["created_at"],
                        )
                    )
            request_ids = [
                row[0]
                for row in cur.execute(
                    "SELECT request_id FROM repair_requests WHERE request_id > %s ORDER BY request_id",
                    (max_request_id,),
                )
            ]

            with cur.copy(
                "COPY request_participants (request_id, role_in_request, employee_id, recorded_at) FROM STDIN"
            ) as copy:
                for meta, request_id in zip(requests_meta, request_ids):
                    copy.write_row(
                        (
                            request_id,
                            "REPORTER",
                            employees[meta["reporter"]],
                            meta["created_at"],
                        )
                    )
                    if meta["status"] not in ("NEW", "CANCELLED"):
                        copy.write_row(
                            (
                                request_id,
                                "TECHNICIAN",
                                technicians[meta["technician"] - DISPATCHERS],
                                meta["assigned_at"],
                            )
                        )
                        copy.write_row(
                            (
                                request_id,
                                "DISPATCHER",
                                dispatchers[meta["dispatcher"]],
                                meta["assigned_at"],
                            )
                        )

            with cur.copy(
                "COPY repair_works (request_id, work_kind, description, duration_minutes, recorded_at) FROM STDIN"
            ) as copy:
                for meta, request_id in zip(requests_meta, request_ids):
                    for kind, description, duration, recorded_at in meta["works"]:
                        copy.write_row(
                            (
                                request_id,
                                kind,
                                description,
                                duration,
                                recorded_at,
                            )
                        )

            with cur.copy(
                "COPY repair_results (request_id, outcome, conclusion, completed_at) FROM STDIN"
            ) as copy:
                for meta, request_id in zip(requests_meta, request_ids):
                    if meta["result"] is not None:
                        outcome, conclusion, completed_at = meta["result"]
                        copy.write_row((request_id, outcome, conclusion, completed_at))

            # Заявки загружаются сразу в итоговом статусе, UPDATE-триггер
            # истории не срабатывает. Дата отмены нужна для исторической очереди Q7.
            with cur.copy(
                "COPY request_status_history "
                "(request_id, from_status, to_status, actor_id, changed_at) FROM STDIN"
            ) as copy:
                for meta, request_id in zip(requests_meta, request_ids):
                    if meta["cancelled_at"] is not None:
                        copy.write_row((
                            request_id, "NEW", "CANCELLED",
                            employees[meta["reporter"]], meta["cancelled_at"],
                        ))

        # Обновление входит в ту же транзакцию: снимок и исходные данные
        # становятся видны вместе; ошибка REFRESH откатывает всё наполнение.
        conn.execute("SELECT public.refresh_category_summary()")

    works_total = sum(len(meta["works"]) for meta in requests_meta)
    participants_total = len(requests_meta) + sum(
        2 for meta in requests_meta if meta["status"] not in ("NEW", "CANCELLED")
    )
    results_total = sum(1 for meta in requests_meta if meta["result"] is not None)
    total = (
        len(equipment_meta)
        + len(requests_meta)
        + participants_total
        + works_total
        + results_total
    )
    print(
        f"Большой набор создан за {time.monotonic() - started:.1f} с: "
        f"{len(equipment_meta)} оборудования, {len(requests_meta)} заявок, "
        f"{participants_total} участников, {works_total} работ, {results_total} результатов "
        f"(всего строк: {total})."
    )
    print("Почта сотрудников набора: big-disp001@big.example … ; пароль: big123")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Генерация демо-данных или набора для замеров производительности."
    )
    parser.add_argument("--mode", choices=("demo", "benchmark"), required=True, help="набор данных")
    parser.add_argument(
        "--requests",
        type=int,
        help="целевое число заявок для benchmark (по умолчанию 100 000)",
    )
    parser.add_argument("--seed", type=int, help="seed генератора (demo: 42, benchmark: 2026)")
    args = parser.parse_args(argv)
    if args.requests is not None and args.requests < 1:
        parser.error("--requests должно быть положительным числом")
    if args.mode == "demo":
        if args.requests is not None:
            parser.error("--requests доступно только для --mode benchmark")
        generate_demo(seed=args.seed if args.seed is not None else 42)
    else:
        generate_benchmark(
            requests_target=args.requests if args.requests is not None else 100_000,
            seed=args.seed if args.seed is not None else 2026,
        )


if __name__ == "__main__":
    main()
