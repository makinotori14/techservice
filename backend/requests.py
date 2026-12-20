from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from backend.auth import CurrentEmployee, Dispatcher, DispatcherWriter, Technician, TechnicianWriter, Writer
from backend.db import Db, paginate, required
from backend.schemas import (
    Assignment, Completion, Id, Page, Pagination, Person, RequestCard, RequestCreate,
    RequestFilters, RequestId, RequestListFilters, Result, SearchPagination, Work, WorkCreate, WorkId,
)


router = APIRouter(tags=["Заявки и ремонты"])
PRIORITY_ORDER = "CASE priority WHEN 'LOW' THEN 1 WHEN 'MEDIUM' THEN 2 WHEN 'HIGH' THEN 3 END"
FILTERS = """
    AND (%(status)s::text IS NULL OR status = %(status)s)
    AND (%(priority)s::text IS NULL OR priority = %(priority)s)
    AND strpos(lower(inventory_number), lower(%(inventory)s)) > 0
    AND (%(date_from)s::date IS NULL OR created_at >= %(date_from)s::date)
    AND (%(date_to)s::date IS NULL OR created_at < %(date_to)s::date + 1)
"""
QUEUE_SQL = "SELECT * FROM v_request_card WHERE status IN ('NEW', 'ASSIGNED', 'IN_PROGRESS')" + FILTERS
REPAIRS_SQL = "SELECT * FROM v_request_card WHERE technician_id = %(employee_id)s" + FILTERS


def request_order(filters):
    column = PRIORITY_ORDER if filters.sort_by == "priority" else filters.sort_by
    direction = filters.direction.upper()
    return f"{column} {direction}, request_id {direction}"


def request_list(db, employee, filters, scope):
    if scope == "all":
        if not employee.can_assign:
            raise HTTPException(403, "Общая очередь доступна только диспетчеру.")
        statement = "SELECT * FROM v_request_card WHERE TRUE" + FILTERS
    elif scope == "repairs":
        if not employee.can_repair:
            raise HTTPException(403, "Ремонты доступны только технику.")
        statement = REPAIRS_SQL
    else:
        statement = "SELECT * FROM v_request_card WHERE reporter_id = %(employee_id)s" + FILTERS
    return paginate(
        db, statement,
        dict(filters.model_dump(), employee_id=employee.employee_id), filters, request_order(filters),
    )


def request_access(db, employee, request_id, role=None):
    card = required(db.execute("SELECT * FROM v_request_card WHERE request_id = %s", (request_id,)).fetchone())
    if role:
        allowed = card[f"{role}_id"] == employee.employee_id
    else:
        allowed = employee.can_assign or employee.employee_id in (
            card["reporter_id"], card["technician_id"], card["dispatcher_id"],
        )
    if not allowed:
        raise HTTPException(404, "Заявка не найдена.")
    return card


@router.get("/requests", response_model=Page[RequestCard])
def list_requests(
    db: Db, employee: CurrentEmployee, filters: Annotated[RequestListFilters, Query()],
):
    return request_list(db, employee, filters, filters.scope)


@router.post("/requests", response_model=RequestId, status_code=201)
def create_request(body: RequestCreate, db: Db, employee: Writer):
    return db.execute(
        "SELECT public.create_request(%s, %s, %s, %s, %s) AS request_id",
        (employee.employee_id, body.equipment_id, body.fault_category_id, body.description, body.priority),
    ).fetchone()


@router.get("/requests/{request_id}", response_model=RequestCard)
def get_request(request_id: Id, db: Db, employee: CurrentEmployee):
    return request_access(db, employee, request_id)


@router.post("/requests/{request_id}/cancel", response_model=RequestId)
def cancel_request(request_id: Id, db: Db, employee: Writer):
    request_access(db, employee, request_id, "reporter")
    return db.execute(
        "SELECT public.cancel_request(%s, %s) AS request_id", (request_id, employee.employee_id),
    ).fetchone()


@router.post("/requests/{request_id}/assign", response_model=RequestId)
def assign_request(request_id: Id, body: Assignment, db: Db, employee: DispatcherWriter):
    request_access(db, employee, request_id)
    return db.execute(
        "SELECT public.assign_request(%s, %s, %s) AS request_id",
        (request_id, employee.employee_id, body.technician_id),
    ).fetchone()


@router.get("/requests/{request_id}/works", response_model=Page[Work])
def list_works(
    request_id: Id, db: Db, employee: CurrentEmployee, pagination: Annotated[Pagination, Query()],
):
    request_access(db, employee, request_id)
    return paginate(
        db, "SELECT * FROM repair_works WHERE request_id = %(request_id)s",
        {"request_id": request_id}, pagination, "recorded_at ASC, work_id ASC",
    )


@router.post("/requests/{request_id}/works", response_model=WorkId, status_code=201)
def add_work(request_id: Id, body: WorkCreate, db: Db, employee: TechnicianWriter):
    request_access(db, employee, request_id, "technician")
    return db.execute(
        "SELECT public.add_repair_work(%s, %s, %s, %s, %s) AS work_id",
        (request_id, employee.employee_id, body.work_kind, body.description, body.duration_minutes),
    ).fetchone()


@router.post("/requests/{request_id}/complete", response_model=RequestId)
def complete_request(request_id: Id, body: Completion, db: Db, employee: TechnicianWriter):
    request_access(db, employee, request_id, "technician")
    return db.execute(
        "SELECT public.complete_request(%s, %s, %s, %s) AS request_id",
        (request_id, employee.employee_id, body.outcome, body.conclusion),
    ).fetchone()


@router.get("/requests/{request_id}/result", response_model=Result)
def get_result(request_id: Id, db: Db, employee: CurrentEmployee):
    request_access(db, employee, request_id)
    return required(db.execute("SELECT * FROM repair_results WHERE request_id = %s", (request_id,)).fetchone())


@router.get("/repairs", response_model=Page[RequestCard])
def list_repairs(db: Db, employee: Technician, filters: Annotated[RequestFilters, Query()]):
    return request_list(db, employee, filters, "repairs")


@router.get("/dispatch/queue", response_model=Page[RequestCard], tags=["Диспетчерская"])
def dispatch_queue(db: Db, employee: Dispatcher, filters: Annotated[RequestFilters, Query()]):
    return paginate(
        db, QUEUE_SQL,
        filters.model_dump(), filters, request_order(filters),
    )


@router.get("/dispatch/technicians", response_model=Page[Person], tags=["Диспетчерская"])
def dispatch_technicians(db: Db, employee: Dispatcher, pagination: Annotated[SearchPagination, Query()]):
    return paginate(
        db, """SELECT employee_id, full_name, email FROM employees WHERE is_active AND can_repair
               AND (strpos(lower(full_name), lower(%(search)s)) > 0 OR strpos(lower(email), lower(%(search)s)) > 0)""",
        {"search": pagination.search}, pagination, "full_name ASC, employee_id ASC",
    )
