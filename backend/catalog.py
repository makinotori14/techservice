from pathlib import Path
from typing import Annotated

import bcrypt
from fastapi import APIRouter, Query, Response

from backend.auth import CurrentEmployee, Dispatcher, DispatcherWriter
from backend.db import Db, paginate, required
from backend.schemas import (
    Employee, EmployeeCreate, EmployeeFilters, EmployeeRecord, EmployeeWrite, Equipment, EquipmentFilters,
    EquipmentTypeWrite, EquipmentWrite, Id, NameWrite, NamedRecord, Page,
    PasswordWrite, Room, RoomWrite, SearchPagination,
)


router = APIRouter(tags=["Оборудование и справочники"])
SQL_DIR = Path(__file__).resolve().parent.parent / "sql" / "catalog"
EQUIPMENT_LIST = (SQL_DIR / "equipment_list.sql").read_text(encoding="utf-8")
EQUIPMENT_DETAIL = (SQL_DIR / "equipment_detail.sql").read_text(encoding="utf-8")
EMPLOYEE_LIST = (SQL_DIR / "employee_list.sql").read_text(encoding="utf-8")


@router.get("/equipment", response_model=Page[Equipment])
def list_equipment(db: Db, employee: CurrentEmployee, filters: Annotated[EquipmentFilters, Query()]):
    return paginate(
        db, EQUIPMENT_LIST, filters.model_dump(), filters,
        f"{filters.sort_by} {filters.direction.upper()}, equipment_id {filters.direction.upper()}",
    )


@router.get("/equipment/{equipment_id}", response_model=Equipment)
def get_equipment(equipment_id: Id, db: Db, employee: CurrentEmployee):
    return required(db.execute(EQUIPMENT_DETAIL, (equipment_id,)).fetchone())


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


@router.get("/references/departments", response_model=Page[NamedRecord])
def list_departments(db: Db, employee: CurrentEmployee, pagination: Annotated[SearchPagination, Query()]):
    return paginate(
        db, "SELECT department_id AS id, name FROM departments WHERE strpos(lower(name), lower(%(search)s)) > 0",
        {"search": pagination.search}, pagination, "name ASC, id ASC",
    )


@router.get("/references/departments/{record_id}", response_model=NamedRecord)
def get_departments(record_id: Id, db: Db, employee: CurrentEmployee):
    return required(db.execute(
        "SELECT department_id AS id, name FROM departments WHERE department_id = %s", (record_id,),
    ).fetchone())


@router.post("/references/departments", response_model=NamedRecord, status_code=201)
def create_departments(body: NameWrite, db: Db, employee: DispatcherWriter):
    return db.execute(
        "INSERT INTO departments (name) VALUES (%s) RETURNING department_id AS id, name", (body.name,),
    ).fetchone()


@router.put("/references/departments/{record_id}", response_model=NamedRecord)
def update_departments(record_id: Id, body: NameWrite, db: Db, employee: DispatcherWriter):
    return required(db.execute(
        "UPDATE departments SET name = %s WHERE department_id = %s RETURNING department_id AS id, name",
        (body.name, record_id),
    ).fetchone())


@router.delete("/references/departments/{record_id}", status_code=204)
def delete_departments(record_id: Id, db: Db, employee: DispatcherWriter):
    required(db.execute("DELETE FROM departments WHERE department_id = %s RETURNING department_id", (record_id,)).fetchone())
    return Response(status_code=204)


@router.get("/references/equipment-types", response_model=Page[NamedRecord])
def list_equipment_types(db: Db, employee: CurrentEmployee, pagination: Annotated[SearchPagination, Query()]):
    return paginate(
        db, "SELECT equipment_type_id AS id, name FROM equipment_types WHERE strpos(lower(name), lower(%(search)s)) > 0",
        {"search": pagination.search}, pagination, "name ASC, id ASC",
    )


@router.get("/references/equipment-types/{record_id}", response_model=NamedRecord)
def get_equipment_types(record_id: Id, db: Db, employee: CurrentEmployee):
    return required(db.execute(
        "SELECT equipment_type_id AS id, name FROM equipment_types WHERE equipment_type_id = %s", (record_id,),
    ).fetchone())


@router.post("/references/equipment-types", response_model=NamedRecord, status_code=201)
def create_equipment_types(body: EquipmentTypeWrite, db: Db, employee: DispatcherWriter):
    return db.execute(
        "INSERT INTO equipment_types (name) VALUES (%s) RETURNING equipment_type_id AS id, name", (body.name,),
    ).fetchone()


@router.put("/references/equipment-types/{record_id}", response_model=NamedRecord)
def update_equipment_types(record_id: Id, body: EquipmentTypeWrite, db: Db, employee: DispatcherWriter):
    return required(db.execute(
        "UPDATE equipment_types SET name = %s WHERE equipment_type_id = %s RETURNING equipment_type_id AS id, name",
        (body.name, record_id),
    ).fetchone())


@router.delete("/references/equipment-types/{record_id}", status_code=204)
def delete_equipment_types(record_id: Id, db: Db, employee: DispatcherWriter):
    required(db.execute(
        "DELETE FROM equipment_types WHERE equipment_type_id = %s RETURNING equipment_type_id", (record_id,),
    ).fetchone())
    return Response(status_code=204)


@router.get("/references/fault-categories", response_model=Page[NamedRecord])
def list_fault_categories(db: Db, employee: CurrentEmployee, pagination: Annotated[SearchPagination, Query()]):
    return paginate(
        db, "SELECT fault_category_id AS id, name FROM fault_categories WHERE strpos(lower(name), lower(%(search)s)) > 0",
        {"search": pagination.search}, pagination, "name ASC, id ASC",
    )


@router.get("/references/fault-categories/{record_id}", response_model=NamedRecord)
def get_fault_categories(record_id: Id, db: Db, employee: CurrentEmployee):
    return required(db.execute(
        "SELECT fault_category_id AS id, name FROM fault_categories WHERE fault_category_id = %s", (record_id,),
    ).fetchone())


@router.post("/references/fault-categories", response_model=NamedRecord, status_code=201)
def create_fault_categories(body: NameWrite, db: Db, employee: DispatcherWriter):
    return db.execute(
        "INSERT INTO fault_categories (name) VALUES (%s) RETURNING fault_category_id AS id, name", (body.name,),
    ).fetchone()


@router.put("/references/fault-categories/{record_id}", response_model=NamedRecord)
def update_fault_categories(record_id: Id, body: NameWrite, db: Db, employee: DispatcherWriter):
    return required(db.execute(
        "UPDATE fault_categories SET name = %s WHERE fault_category_id = %s RETURNING fault_category_id AS id, name",
        (body.name, record_id),
    ).fetchone())


@router.delete("/references/fault-categories/{record_id}", status_code=204)
def delete_fault_categories(record_id: Id, db: Db, employee: DispatcherWriter):
    required(db.execute(
        "DELETE FROM fault_categories WHERE fault_category_id = %s RETURNING fault_category_id", (record_id,),
    ).fetchone())
    return Response(status_code=204)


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


@router.get("/employees", response_model=Page[EmployeeRecord], tags=["Сотрудники"])
def list_employees(db: Db, employee: Dispatcher, filters: Annotated[EmployeeFilters, Query()]):
    return paginate(
        db, EMPLOYEE_LIST, filters.model_dump(), filters, "full_name, employee_id",
    )


@router.get("/employees/{employee_id}", response_model=Employee, tags=["Сотрудники"])
def get_employee(employee_id: Id, db: Db, employee: Dispatcher):
    return required(db.execute(
        """SELECT employee_id, department_id, full_name, email, can_assign, can_repair, is_active
           FROM employees WHERE employee_id = %s""", (employee_id,),
    ).fetchone())


def password_hash(body):
    return bcrypt.hashpw(body.password.get_secret_value().encode("utf-8"), bcrypt.gensalt()).decode("ascii")


@router.post("/employees", response_model=Employee, status_code=201, tags=["Сотрудники"])
def create_employee(body: EmployeeCreate, db: Db, employee: DispatcherWriter):
    values = body.model_dump(exclude={"password"})
    values["password_hash"] = password_hash(body)
    return db.execute(
        """INSERT INTO employees (department_id, full_name, email, password_hash, can_assign, can_repair, is_active)
        VALUES (%(department_id)s, %(full_name)s, %(email)s, %(password_hash)s, %(can_assign)s, %(can_repair)s, %(is_active)s)
        RETURNING employee_id, department_id, full_name, email, can_assign, can_repair, is_active""", values,
    ).fetchone()


@router.put("/employees/{employee_id}", response_model=Employee, tags=["Сотрудники"])
def update_employee(employee_id: Id, body: EmployeeWrite, db: Db, employee: DispatcherWriter):
    return required(db.execute(
        """UPDATE employees SET department_id = %(department_id)s, full_name = %(full_name)s,
                  can_assign = %(can_assign)s, can_repair = %(can_repair)s, is_active = %(is_active)s
        WHERE employee_id = %(id)s
        RETURNING employee_id, department_id, full_name, email, can_assign, can_repair, is_active""",
        dict(body.model_dump(), id=employee_id),
    ).fetchone())


@router.put("/employees/{employee_id}/password", status_code=204, tags=["Сотрудники"])
def reset_password(employee_id: Id, body: PasswordWrite, db: Db, employee: DispatcherWriter):
    required(db.execute(
        "UPDATE employees SET password_hash = %s WHERE employee_id = %s RETURNING employee_id",
        (password_hash(body), employee_id),
    ).fetchone())
    return Response(status_code=204)
