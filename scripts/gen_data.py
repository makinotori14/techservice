import argparse
import random
from datetime import datetime, timedelta, timezone
from math import ceil

import bcrypt
from faker import Faker
from psycopg import sql

if __package__:
    from .db import ROOT, admin_connection
else:
    from db import ROOT, admin_connection

INSERTS = {
    path.stem.removeprefix("insert_"): path.read_text(encoding="utf-8")
    for path in (ROOT / "sql/data").glob("insert_*.sql")
}
SEED_DATE = datetime(2025, 1, 6, tzinfo=timezone.utc)
END_DATE = datetime(2026, 11, 20, tzinfo=timezone.utc)
DEPARTMENTS = ("ИТ-служба", "Бухгалтерия", "Отдел кадров", "Маркетинг", "Логистика")
EQUIPMENT_TYPES = (
    ("Компьютер", ("Lenovo ThinkCentre M70s", "HP ProDesk 400", "Acer Veriton X2630")),
    ("Ноутбук", ("Lenovo ThinkPad E14", "HP ProBook 450", "ASUS VivoBook 15")),
    ("Монитор", ("Dell P2422H", "Samsung S24R350", "LG 24MK400")),
    ("Принтер", ("HP LaserJet Pro M404", "Canon i-SENSYS LBP6030", "Brother HL-L2350DW")),
    ("Проектор", ("Epson EB-X49", "BenQ MS550", "ViewSonic PA503W")),
)
FAULTS = (
    ("Не включается", ("Оборудование не реагирует на кнопку включения.",
                      "При нажатии кнопки питания нет признаков работы.")),
    ("Самопроизвольное отключение", ("Оборудование отключается во время работы.",
                                   "Устройство периодически перезагружается без видимых причин.")),
    ("Нестабильная работа", ("При работе периодически возникают сбои.",
                           "Наблюдаются ошибки и зависания в процессе работы.")),
)
WORK_TEXTS = {
    "DIAGNOSTICS": ("Проведена диагностика неисправности.", "Выполнена аппаратная диагностика узлов."),
    "REPAIR": ("Выполнены ремонтные работы.", "Заменены изношенные компоненты.",
               "Восстановлены настройки и соединения."),
    "TEST": ("Проверена работа оборудования после ремонта.", "Проведено тестирование под нагрузкой."),
}
CONCLUSIONS = {
    "SUCCESS": "Неисправность устранена, оборудование исправно.",
    "FAILURE": "Устранить неисправность не удалось, требуется замена оборудования.",
}
COPY_COLUMNS = {
    "equipment": ("inventory_number", "equipment_type_id", "room_id", "model_name", "is_active"),
    "repair_requests": ("equipment_id", "fault_category_id", "description", "priority", "status", "created_at"),
    "request_participants": ("request_id", "role_in_request", "employee_id", "recorded_at"),
    "repair_works": ("request_id", "work_kind", "description", "duration_minutes", "recorded_at"),
    "repair_results": ("request_id", "outcome", "conclusion", "completed_at"),
    "request_status_history": ("request_id", "from_status", "to_status", "actor_id", "changed_at"),
}


def insert(conn, query_name, **values):
    return conn.execute(INSERTS[query_name], values).fetchone()[0]


def references(conn, demo):
    def add(query_name, select, **values):
        row = None if demo else conn.execute(select, values).fetchone()
        return row[0] if row else insert(conn, query_name, **values)

    departments = [
        add("department", "SELECT department_id FROM departments WHERE name = %(name)s", name=name)
        for name in DEPARTMENTS
    ]
    rooms = [
        add("room", "SELECT room_id FROM rooms WHERE building = %(building)s AND room_number = %(room_number)s",
            building=f"Корпус {building}", room_number=str(number))
        for building in range(1, 4) for number in range(101, 111)
    ]
    types = [
        (add("equipment_type", "SELECT equipment_type_id FROM equipment_types WHERE name = %(name)s", name=name),
         models[:2] if demo else models)
        for name, models in EQUIPMENT_TYPES
    ]
    faults = [
        (add("fault_category", "SELECT fault_category_id FROM fault_categories WHERE name = %(name)s", name=name),
         descriptions[:1] if demo else descriptions)
        for name, descriptions in FAULTS
    ]
    return departments, rooms, types, faults


def create_employees(conn, fake, departments, demo):
    employees = []
    technician_end = 15 if demo else 20
    password_hash = bcrypt.hashpw(b"demo123" if demo else b"big123", bcrypt.gensalt()).decode()
    for i in range(60 if demo else 100):
        if i < 5:
            kind = "disp"
        elif i < technician_end:
            kind = "tech"
        else:
            kind = "empl"
        email = f"employee{i + 1}@demo.example" if demo else f"big-{kind}{i + 1:03d}@big.example"
        employees.append(insert(
            conn, "employee",
            department_id=departments[0] if demo and i < 15 else fake.random_element(departments),
            full_name=fake.name() if demo else fake.unique.name(), email=email,
            password_hash=password_hash, can_assign=i < 5, can_repair=5 <= i < technician_end, is_active=True,
        ))
    return employees


def generate_rows(rng, equipment_count, types, faults, rooms, employees, demo=False):
    data = {table: [] for table in COPY_COLUMNS}
    start = datetime(2026, 1, 1, tzinfo=timezone.utc) if demo else SEED_DATE
    span = 243 * 86400 if demo else int((END_DATE - SEED_DATE).total_seconds()) - 220 * 86400
    for index in range(equipment_count):
        type_id, models = rng.choice(types)
        fault_id, descriptions = rng.choice(faults)
        room = rng.randrange(30)
        active = demo or rng.random() >= 0.03
        inventory = f"DEMO-{index + 1:05d}" if demo else f"BIG-{index + 1:06d}"
        model = rng.choice(models)
        created_at = start + timedelta(seconds=rng.randrange(span))
        count = 5 if demo else rng.randint(4, 6)

        for position in range(count):
            if position != count - 1 or not active:
                status = rng.choices(("CLOSED", "CANCELLED"), weights=(88, 12))[0]
            elif demo:
                status = ("NEW", "ASSIGNED", "IN_PROGRESS", "CLOSED", "CANCELLED")[index % 5]
            else:
                status = rng.choices(
                    ("CLOSED", "CANCELLED", "NEW", "ASSIGNED", "IN_PROGRESS"), weights=(60, 12, 15, 8, 5),
                )[0]
            description = rng.choice(descriptions)
            priority = rng.choices(("LOW", "MEDIUM", "HIGH"), weights=(20, 55, 25))[0]
            reporter = employees[rng.randrange(len(employees))]
            request_index = len(data["repair_requests"])
            # Индексы оборудования и заявок заменяются на ID после COPY.
            data["repair_requests"].append((index, fault_id, description, priority, status, created_at))
            data["request_participants"].append((request_index, "REPORTER", reporter, created_at))
            if status == "CANCELLED":
                data["request_status_history"].append((
                    request_index, "NEW", "CANCELLED", reporter, created_at + timedelta(hours=1),
                ))
            if status not in ("NEW", "CANCELLED"):
                dispatcher = employees[rng.randrange(5)]
                technician = employees[rng.randrange(5, 15 if demo else 20)]
                recorded_at = created_at + timedelta(hours=rng.randint(1, 8))
                data["request_participants"].extend((
                    (request_index, "TECHNICIAN", technician, recorded_at),
                    (request_index, "DISPATCHER", dispatcher, recorded_at),
                ))
                kinds = []
                if status == "IN_PROGRESS":
                    kinds = ["DIAGNOSTICS"] + (["REPAIR"] if rng.random() < 0.5 else [])
                elif status == "CLOSED":
                    kinds = ["DIAGNOSTICS", "REPAIR", "TEST"]
                    if rng.random() < 0.35:
                        kinds.insert(2, "REPAIR")
                for kind in kinds:
                    duration = rng.randint(15, 240)
                    recorded_at += timedelta(minutes=duration)
                    data["repair_works"].append((
                        request_index, kind, rng.choice(WORK_TEXTS[kind]), duration, recorded_at,
                    ))
                if status == "CLOSED":
                    outcome = rng.choices(("SUCCESS", "FAILURE"), weights=(75, 25))[0]
                    data["repair_results"].append((
                        request_index, outcome, CONCLUSIONS[outcome],
                        recorded_at + timedelta(minutes=rng.randint(5, 120)),
                    ))
            created_at += timedelta(days=7 if demo else rng.randint(5, 35))
        data["equipment"].append((inventory, type_id, rooms[room], model, active))
    return data


def copy_rows(cur, table, rows):
    statement = sql.SQL("COPY {} ({}) FROM STDIN").format(
        sql.Identifier(table),
        sql.SQL(", ").join(sql.Identifier(column) for column in COPY_COLUMNS[table]),
    )
    with cur.copy(statement) as copy:
        for row in rows:
            copy.write_row(row)


def save_data(conn, data):
    with conn.cursor() as cur:
        copy_rows(cur, "equipment", data["equipment"])
        equipment_ids = [row[0] for row in cur.execute(
            "SELECT equipment_id FROM equipment WHERE inventory_number = ANY(%s) ORDER BY equipment_id",
            ([row[0] for row in data["equipment"]],),
        )]
        copy_rows(cur, "repair_requests", (
            (equipment_ids[index], *fields) for index, *fields in data["repair_requests"]
        ))
        request_ids = [row[0] for row in cur.execute(
            "SELECT request_id FROM repair_requests WHERE equipment_id = ANY(%s) ORDER BY request_id",
            (equipment_ids,),
        )]
        # Исторические отмены загружаются явно: COPY не вызывает UPDATE-триггер истории.
        for table in (
            "request_participants", "repair_works", "repair_results", "request_status_history",
        ):
            copy_rows(cur, table, (
                (request_ids[index], *fields) for index, *fields in data[table]
            ))


def generate(mode, requests=None, seed=None):
    demo = mode == "demo"
    if seed is None:
        seed = 42 if demo else 2026
    fake = Faker("ru_RU")
    fake.seed_instance(seed)
    with admin_connection() as conn:
        if not demo:
            conn.execute("""
                DELETE FROM repair_requests WHERE equipment_id IN (
                    SELECT equipment_id FROM equipment WHERE inventory_number LIKE 'BIG-%'
                )
            """)
            conn.execute("DELETE FROM equipment WHERE inventory_number LIKE 'BIG-%'")
            conn.execute("DELETE FROM employees WHERE email LIKE '%@big.example'")
        departments, rooms, types, faults = references(conn, demo)
        employees = create_employees(conn, fake, departments, demo)
        equipment_count = 200 if demo else ceil((requests or 100_000) / 4)
        data = generate_rows(random.Random(seed), equipment_count, types, faults, rooms, employees, demo)
        save_data(conn, data)
        conn.execute("SELECT public.refresh_category_summary()")
    print(f"{mode}: {len(employees)} сотрудников, {len(data['equipment'])} оборудования, {len(data['repair_requests'])} заявок.")
    print("employee1@demo.example … employee60@demo.example; пароль: demo123" if demo else
          "big-disp001@big.example … ; пароль: big123")


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("demo", "benchmark"), required=True)
    parser.add_argument("--requests", type=int, help="число заявок для benchmark (100000)")
    parser.add_argument("--seed", type=int, help="demo: 42, benchmark: 2026")
    args = parser.parse_args(argv)
    if args.requests is not None and (args.requests < 1 or args.mode == "demo"):
        parser.error("--requests: положительное число только для benchmark")
    generate(**vars(args))


if __name__ == "__main__":
    main()
