from datetime import date, datetime
from typing import Annotated, Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator


Id = Annotated[int, Field(gt=0, le=9_223_372_036_854_775_807)]
Priority = Literal["LOW", "MEDIUM", "HIGH"]
Status = Literal["NEW", "ASSIGNED", "IN_PROGRESS", "CLOSED", "CANCELLED"]
ParticipantRole = Literal["REPORTER", "TECHNICIAN"]
T = TypeVar("T")


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Pagination(Input):
    page: int = Field(default=1, ge=1, le=1_000_000)
    page_size: int = Field(default=20, ge=1, le=100)


class SearchPagination(Pagination):
    search: str = Field(default="", max_length=255)


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int


class Period(Pagination):
    date_from: date
    date_to: date

    @model_validator(mode="after")
    def valid_period(self):
        if self.date_from > self.date_to:
            raise ValueError("Начало периода должно быть не позже окончания.")
        return self


class RequestFilters(Pagination):
    status: Status | None = None
    priority: Priority | None = None
    inventory: str = Field(default="", max_length=60)
    date_from: date | None = None
    date_to: date | None = None
    sort_by: Literal["created_at", "request_id", "priority"] = "created_at"
    direction: Literal["asc", "desc"] = "desc"

    @model_validator(mode="after")
    def valid_period(self):
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError("Начало периода должно быть не позже окончания.")
        return self


class EquipmentFilters(Pagination):
    search: str = Field(default="", max_length=180)
    equipment_type_id: Id | None = None
    is_active: bool | None = None
    sort_by: Literal["inventory_number", "equipment_id"] = "inventory_number"
    direction: Literal["asc", "desc"] = "asc"


class RequestListFilters(RequestFilters):
    scope: Literal["mine", "repairs", "all"] = "mine"


class EmployeeFilters(Pagination):
    search: str = Field(default="", max_length=255)
    is_active: bool | None = None
    can_repair: bool | None = None


class Employee(BaseModel):
    employee_id: int
    department_id: int
    full_name: str
    email: str
    can_assign: bool
    can_repair: bool
    is_active: bool


class EmployeeRecord(Employee):
    department: str


class Person(BaseModel):
    employee_id: int
    full_name: str
    email: str


class EmployeeWrite(Input):
    department_id: Id
    full_name: str = Field(min_length=1, max_length=180)
    can_assign: bool = False
    can_repair: bool = False
    is_active: bool = True


class PasswordWrite(Input):
    password: SecretStr

    @field_validator("password")
    @classmethod
    def valid_password(cls, value):
        if not 1 <= len(value.get_secret_value().encode("utf-8")) <= 72:
            raise ValueError("Пароль должен содержать от 1 до 72 байт в UTF-8.")
        return value


class EmployeeCreate(EmployeeWrite, PasswordWrite):
    email: str = Field(min_length=3, max_length=255, pattern=r"^[^\s@]+@[^\s@]+[.][^\s@]+$")

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value):
        return value.strip().lower() if isinstance(value, str) else value


class LoginInput(PasswordWrite):
    email: str = Field(min_length=1, max_length=255)


class LoginResult(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_at: datetime
    employee: Employee


class EquipmentWrite(Input):
    inventory_number: str = Field(min_length=1, max_length=60)
    model_name: str = Field(min_length=1, max_length=180)
    equipment_type_id: Id
    room_id: Id
    is_active: bool = True


class Equipment(EquipmentWrite):
    equipment_id: int
    equipment_type: str
    building: str
    room_number: str


class NameWrite(Input):
    name: str = Field(min_length=1, max_length=120)


class EquipmentTypeWrite(NameWrite):
    name: str = Field(min_length=1, max_length=100)


class NamedRecord(BaseModel):
    id: int
    name: str


class RoomWrite(Input):
    building: str = Field(min_length=1, max_length=100)
    room_number: str = Field(min_length=1, max_length=30)


class Room(RoomWrite):
    room_id: int


class RequestCreate(Input):
    equipment_id: Id
    fault_category_id: Id
    description: str = Field(min_length=1)
    priority: Priority | None = None


class Assignment(Input):
    technician_id: Id


class WorkCreate(Input):
    work_kind: Literal["DIAGNOSTICS", "REPAIR", "TEST"]
    description: str = Field(min_length=1)
    duration_minutes: int = Field(gt=0, le=2_147_483_647)


class Completion(Input):
    outcome: Literal["SUCCESS", "FAILURE"]
    conclusion: str = Field(min_length=1)


class RequestId(BaseModel):
    request_id: int


class WorkId(BaseModel):
    work_id: int


class RequestCard(BaseModel):
    request_id: int
    status: Status
    priority: Priority
    description: str
    created_at: datetime
    inventory_number: str
    model_name: str
    equipment_type: str
    building: str
    room_number: str
    category: str
    reporter_id: int | None
    reporter: str | None
    dispatcher_id: int | None
    dispatcher: str | None
    technician_id: int | None
    technician: str | None
    outcome: str | None
    conclusion: str | None
    completed_at: datetime | None
    close_hours: float | None


class Work(BaseModel):
    work_id: int
    request_id: int
    work_kind: str
    description: str
    duration_minutes: int
    recorded_at: datetime


class Result(BaseModel):
    request_id: int
    outcome: str
    conclusion: str
    completed_at: datetime


class ImportPreview(BaseModel):
    total: int
    rows: list[dict[str, Any]]


class ImportAccepted(BaseModel):
    line: int
    inventory_number: str
    request_id: int


class ImportRejected(BaseModel):
    line: int
    inventory_number: str
    reason: str


class ImportResult(BaseModel):
    accepted: list[ImportAccepted]
    rejected: list[ImportRejected]
