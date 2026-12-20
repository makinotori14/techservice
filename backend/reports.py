from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import Field

from backend import reports_sql
from backend.auth import current_employee
from backend.db import Db, paginate
from backend.requests import request_order
from backend.schemas import Id, Page, Pagination, ParticipantRole, Period, Person, RequestFilters, SearchPagination


router = APIRouter(prefix="/reports", tags=["Отчёты"], dependencies=[Depends(current_employee)])
Rows = Page[dict[str, Any]]
WORKLOAD_ORDER = "total_minutes DESC, request_id"


class EmployeeRequestsFilters(Pagination):
    employee_id: Id
    role: ParticipantRole = "REPORTER"


class CategoriesFilters(Period):
    threshold: int = Field(default=5, ge=0)


class EquipmentReportFilters(Pagination):
    search: str = Field(default="", max_length=180)
    has_active_request: bool = False


class DurationFilters(Period):
    sla_hours: int = Field(default=24, ge=1, le=2_147_483_647)


@router.get("/employees", response_model=Page[Person])
def report_employees(db: Db, pagination: Annotated[SearchPagination, Query()]):
    return paginate(
        db, """SELECT employee_id, full_name, email FROM employees WHERE is_active
               AND (strpos(lower(full_name), lower(%(search)s)) > 0 OR strpos(lower(email), lower(%(search)s)) > 0)""",
        {"search": pagination.search}, pagination, "full_name, employee_id",
    )


@router.get("/request-cards", response_model=Rows)
def request_cards(db: Db, filters: Annotated[RequestFilters, Query()]):
    return paginate(
        db, reports_sql.REQUEST_CARD + """
        AND (%(date_from)s::date IS NULL OR created_at >= %(date_from)s::date)
        AND (%(date_to)s::date IS NULL OR created_at < %(date_to)s::date + 1)
        """, filters.model_dump(), filters, request_order(filters),
    )


@router.get("/employee-requests", response_model=Rows)
def employee_requests(db: Db, filters: Annotated[EmployeeRequestsFilters, Query()]):
    return paginate(
        db, reports_sql.EMPLOYEE_REQUESTS, filters.model_dump(), filters, "created_at DESC, request_id DESC",
    )


@router.get("/categories", response_model=Rows)
def categories(db: Db, filters: Annotated[CategoriesFilters, Query()]):
    return paginate(db, reports_sql.CATEGORY_OVER_THRESHOLD, filters.model_dump(), filters, "requests_cnt DESC, category")


@router.get("/equipment", response_model=Rows)
def equipment(db: Db, filters: Annotated[EquipmentReportFilters, Query()]):
    statement = (
        reports_sql.EQUIPMENT_WITH_ACTIVE_REQUEST if filters.has_active_request
        else reports_sql.EQUIPMENT_WITHOUT_ACTIVE_REQUEST
    )
    return paginate(
        db, statement, {"search": filters.search, "limit": 2_147_483_647}, filters, "inventory_number",
    )


@router.get("/workload", response_model=Rows)
def workload(db: Db, filters: Annotated[Period, Query()]):
    return paginate(db, reports_sql.WORKLOAD_PERIOD, filters.model_dump(), filters, WORKLOAD_ORDER)


@router.get("/technicians", response_model=Rows)
def technicians(db: Db, filters: Annotated[Period, Query()]):
    return paginate(db, reports_sql.TECHNICIAN_RATING, filters.model_dump(), filters, "closed_cnt DESC, work_minutes DESC, full_name, employee_id")


@router.get("/monthly", response_model=Rows)
def monthly(db: Db, filters: Annotated[Period, Query()]):
    return paginate(db, reports_sql.MONTHLY_FLOW, filters.model_dump(), filters, "month")


@router.get("/closed-durations", response_model=Rows)
def closed_durations(db: Db, filters: Annotated[DurationFilters, Query()]):
    return paginate(
        db, reports_sql.CLOSED_DURATION, filters.model_dump(), filters,
        "CASE WHEN priority = 'ИТОГО' THEN 1 ELSE 0 END, priority",
    )


@router.get("/category-summary", response_model=Rows)
def category_summary(db: Db, pagination: Annotated[Pagination, Query()]):
    return paginate(db, reports_sql.CATEGORY_SUMMARY, {}, pagination, "requests_total DESC, category")


@router.post("/category-summary/refresh", response_model=dict[str, datetime | None])
def refresh_summary(db: Db):
    return db.execute("SELECT public.refresh_category_summary() AS refreshed_at").fetchone()
