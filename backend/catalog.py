from typing import Annotated

import bcrypt
from fastapi import APIRouter, Query, Response
from psycopg import sql

from backend.auth import CurrentEmployee, Dispatcher, DispatcherWriter, EMPLOYEE_COLUMNS
from backend.db import Db, paginate, required
from backend.schemas import (
    Employee, EmployeeCreate, EmployeeFilters, EmployeeWrite, Equipment, EquipmentFilters,
    EquipmentTypeWrite, EquipmentWrite, Id, NameWrite, NamedRecord, Page,
    PasswordWrite, Room, RoomWrite, SearchPagination,
)


router = APIRouter(tags=["Оборудование и справочники"])
EQUIPMENT_SELECT = """
    SELECT e.equipment_id, e.inventory_number, e.model_name, e.equipment_type_id,
           e.room_id, e.is_active, t.name AS equipment_type, r.building, r.room_number
    FROM equipment e
    JOIN equipment_types t ON t.equipment_type_id = e.equipment_type_id
    JOIN rooms r ON r.room_id = e.room_id
"""


@router.get("/equipment", response_model=Page[Equipment])
def list_equipment(db: Db, employee: CurrentEmployee, filters: Annotated[EquipmentFilters, Query()]):
    return paginate(
        db, EQUIPMENT_SELECT + """
        WHERE (%(equipment_type_id)s::bigint IS NULL OR e.equipment_type_id = %(equipment_type_id)s)
          AND (%(is_active)s::boolean IS NULL OR e.is_active = %(is_active)s)
          AND (strpos(lower(e.inventory_number), lower(%(search)s)) > 0
               OR strpos(lower(e.model_name), lower(%(search)s)) > 0)
        """,
        filters.model_dump(), filters,
        f"{filters.sort_by} {filters.direction.upper()}, equipment_id {filters.direction.upper()}",
    )


@router.get("/equipment/{equipment_id}", response_model=Equipment)
def get_equipment(equipment_id: Id, db: Db, employee: CurrentEmployee):
    return required(db.execute(EQUIPMENT_SELECT + " WHERE e.equipment_id = %s", (equipment_id,)).fetchone())


@router.post("/equipment", response_model=Equipment, status_code=201)
def create_equipment(body: EquipmentWrite, db: Db, employee: DispatcherWriter):
    row = db.execute(
        """INSERT INTO equipment (inventory_number, model_name, equipment_type_id, room_id, is_active)
           VALUES (%(inventory_number)s, %(model_name)s, %(equipment_type_id)s, %(room_id)s, %(is_active)s)
           RETURNING equipment_id""", body.model_dump(),
    ).fetchone()
    return get_equipment(row["equipment_id"], db, employee)


@router.put("/equipment/{equipment_id}", response_model=Equipment)
def update_equipment(equipment_id: Id, body: EquipmentWrite, db: Db, employee: DispatcherWriter):
    required(db.execute(
        """UPDATE equipment SET inventory_number = %(inventory_number)s, model_name = %(model_name)s,
                  equipment_type_id = %(equipment_type_id)s, room_id = %(room_id)s, is_active = %(is_active)s
           WHERE equipment_id = %(id)s RETURNING equipment_id""", dict(body.model_dump(), id=equipment_id),
    ).fetchone())
    return get_equipment(equipment_id, db, employee)


def named_reference(path, table, id_column, body_model):
    """Регистрирует одинаковый CRUD для трёх фиксированных справочников."""
    table_sql = sql.Identifier(table)
    id_sql = sql.Identifier(id_column)

    def list_records(db: Db, employee: CurrentEmployee, pagination: Annotated[SearchPagination, Query()]):
        return paginate(
            db, sql.SQL("SELECT {} AS id, name FROM {} WHERE strpos(lower(name), lower(%(search)s)) > 0").format(id_sql, table_sql),
            {"search": pagination.search}, pagination, "name ASC, id ASC",
        )

    def get_record(record_id: Id, db: Db, employee: CurrentEmployee):
        return required(db.execute(
            sql.SQL("SELECT {} AS id, name FROM {} WHERE {} = %s").format(id_sql, table_sql, id_sql),
            (record_id,),
        ).fetchone())

    def create_record(body: body_model, db: Db, employee: DispatcherWriter):
        return db.execute(
            sql.SQL("INSERT INTO {} (name) VALUES (%s) RETURNING {} AS id, name").format(table_sql, id_sql),
            (body.name,),
        ).fetchone()

    def update_record(record_id: Id, body: body_model, db: Db, employee: DispatcherWriter):
        return required(db.execute(
            sql.SQL("UPDATE {} SET name = %s WHERE {} = %s RETURNING {} AS id, name")
            .format(table_sql, id_sql, id_sql), (body.name, record_id),
        ).fetchone())

    def delete_record(record_id: Id, db: Db, employee: DispatcherWriter):
        required(db.execute(
            sql.SQL("DELETE FROM {} WHERE {} = %s RETURNING {}").format(table_sql, id_sql, id_sql),
            (record_id,),
        ).fetchone())
        return Response(status_code=204)

    base = f"/references/{path}"
    router.add_api_route(base, list_records, methods=["GET"], response_model=Page[NamedRecord], name=f"list_{table}")
    router.add_api_route(base + "/{record_id}", get_record, methods=["GET"], response_model=NamedRecord, name=f"get_{table}")
    router.add_api_route(base, create_record, methods=["POST"], response_model=NamedRecord, status_code=201, name=f"create_{table}")
    router.add_api_route(base + "/{record_id}", update_record, methods=["PUT"], response_model=NamedRecord, name=f"update_{table}")
    router.add_api_route(base + "/{record_id}", delete_record, methods=["DELETE"], status_code=204, name=f"delete_{table}")


named_reference("departments", "departments", "department_id", NameWrite)
named_reference("equipment-types", "equipment_types", "equipment_type_id", EquipmentTypeWrite)
named_reference("fault-categories", "fault_categories", "fault_category_id", NameWrite)


@router.get("/references/rooms", response_model=Page[Room])
def list_rooms(db: Db, employee: CurrentEmployee, pagination: Annotated[SearchPagination, Query()]):
    return paginate(
        db, """SELECT room_id, building, room_number FROM rooms
               WHERE strpos(lower(building || ' ' || room_number), lower(%(search)s)) > 0""",
        {"search": pagination.search}, pagination, "building, room_number, room_id",
    )


@router.get("/references/rooms/{room_id}", response_model=Room)
def get_room(room_id: Id, db: Db, employee: CurrentEmployee):
    return required(db.execute("SELECT room_id, building, room_number FROM rooms WHERE room_id = %s", (room_id,)).fetchone())


@router.post("/references/rooms", response_model=Room, status_code=201)
def create_room(body: RoomWrite, db: Db, employee: DispatcherWriter):
    return db.execute(
        "INSERT INTO rooms (building, room_number) VALUES (%s, %s) RETURNING room_id, building, room_number",
        (body.building, body.room_number),
    ).fetchone()


@router.put("/references/rooms/{room_id}", response_model=Room)
def update_room(room_id: Id, body: RoomWrite, db: Db, employee: DispatcherWriter):
    return required(db.execute(
        "UPDATE rooms SET building = %s, room_number = %s WHERE room_id = %s RETURNING room_id, building, room_number",
        (body.building, body.room_number, room_id),
    ).fetchone())


@router.delete("/references/rooms/{room_id}", status_code=204)
def delete_room(room_id: Id, db: Db, employee: DispatcherWriter):
    required(db.execute("DELETE FROM rooms WHERE room_id = %s RETURNING room_id", (room_id,)).fetchone())
    return Response(status_code=204)


@router.get("/employees", response_model=Page[Employee], tags=["Сотрудники"])
def list_employees(db: Db, employee: Dispatcher, filters: Annotated[EmployeeFilters, Query()]):
    return paginate(
        db, f"""SELECT {EMPLOYEE_COLUMNS} FROM employees
        WHERE (%(is_active)s::boolean IS NULL OR is_active = %(is_active)s)
          AND (%(can_repair)s::boolean IS NULL OR can_repair = %(can_repair)s)
          AND (strpos(lower(full_name), lower(%(search)s)) > 0
               OR strpos(lower(email), lower(%(search)s)) > 0)""",
        filters.model_dump(), filters, "full_name, employee_id",
    )


@router.get("/employees/{employee_id}", response_model=Employee, tags=["Сотрудники"])
def get_employee(employee_id: Id, db: Db, employee: Dispatcher):
    return required(db.execute(
        f"SELECT {EMPLOYEE_COLUMNS} FROM employees WHERE employee_id = %s", (employee_id,),
    ).fetchone())


def password_hash(body):
    return bcrypt.hashpw(body.password.get_secret_value().encode("utf-8"), bcrypt.gensalt()).decode("ascii")


@router.post("/employees", response_model=Employee, status_code=201, tags=["Сотрудники"])
def create_employee(body: EmployeeCreate, db: Db, employee: DispatcherWriter):
    values = body.model_dump(exclude={"password"})
    values["password_hash"] = password_hash(body)
    return db.execute(
        f"""INSERT INTO employees (department_id, full_name, email, password_hash, can_assign, can_repair, is_active)
        VALUES (%(department_id)s, %(full_name)s, %(email)s, %(password_hash)s, %(can_assign)s, %(can_repair)s, %(is_active)s)
        RETURNING {EMPLOYEE_COLUMNS}""", values,
    ).fetchone()


@router.put("/employees/{employee_id}", response_model=Employee, tags=["Сотрудники"])
def update_employee(employee_id: Id, body: EmployeeWrite, db: Db, employee: DispatcherWriter):
    return required(db.execute(
        f"""UPDATE employees SET department_id = %(department_id)s, full_name = %(full_name)s,
                  can_assign = %(can_assign)s, can_repair = %(can_repair)s, is_active = %(is_active)s
        WHERE employee_id = %(id)s RETURNING {EMPLOYEE_COLUMNS}""", dict(body.model_dump(), id=employee_id),
    ).fetchone())


@router.put("/employees/{employee_id}/password", status_code=204, tags=["Сотрудники"])
def reset_password(employee_id: Id, body: PasswordWrite, db: Db, employee: DispatcherWriter):
    required(db.execute(
        "UPDATE employees SET password_hash = %s WHERE employee_id = %s RETURNING employee_id",
        (password_hash(body), employee_id),
    ).fetchone())
    return Response(status_code=204)
