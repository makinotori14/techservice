import base64
import binascii
from typing import Annotated

import bcrypt
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.security.utils import get_authorization_scheme_param

from backend.db import Db
from backend.schemas import Employee


class UTF8HTTPBasic(HTTPBasic):
    """RFC 7617: поддержка тех же UTF-8 паролей, что и в Streamlit."""

    def make_authenticate_headers(self):
        return {"WWW-Authenticate": 'Basic realm="techservice", charset="UTF-8"'}

    async def __call__(self, request: Request) -> HTTPBasicCredentials:
        scheme, value = get_authorization_scheme_param(request.headers.get("Authorization"))
        if scheme.lower() != "basic" or len(value) > 2048:
            raise self.make_not_authenticated_error()
        try:
            decoded = base64.b64decode(value, validate=True).decode("utf-8")
        except (ValueError, UnicodeDecodeError, binascii.Error):
            raise self.make_not_authenticated_error() from None
        username, separator, password = decoded.partition(":")
        if not separator:
            raise self.make_not_authenticated_error()
        return HTTPBasicCredentials(username=username, password=password)


router = APIRouter(prefix="/auth", tags=["Авторизация"])
security = UTF8HTTPBasic(realm="techservice", scheme_name="HTTPBasic")
EMPLOYEE_COLUMNS = "employee_id, department_id, full_name, email, can_assign, can_repair, is_active"
# Неизвестный пользователь также проходит bcrypt-проверку.
DUMMY_HASH = bcrypt.hashpw(b"not-a-real-password", bcrypt.gensalt())


def current_employee(credentials: Annotated[HTTPBasicCredentials, Depends(security)], db: Db) -> Employee:
    row = db.execute(
        f"SELECT {EMPLOYEE_COLUMNS}, password_hash FROM employees WHERE email = %s",
        (credentials.username.strip().lower(),),
    ).fetchone()
    try:
        valid = bcrypt.checkpw(
            credentials.password.encode("utf-8"),
            row["password_hash"].encode("utf-8") if row else DUMMY_HASH,
        )
    except (ValueError, TypeError):
        valid = False
    if not valid or not row or not row["is_active"]:
        raise HTTPException(401, "Неверная почта или пароль.", headers=security.make_authenticate_headers())
    return Employee(**{key: row[key] for key in Employee.model_fields})


CurrentEmployee = Annotated[Employee, Depends(current_employee)]


def dispatcher(employee: CurrentEmployee) -> Employee:
    if not employee.can_assign:
        raise HTTPException(403, "Операция доступна только диспетчеру.")
    return employee


def technician(employee: CurrentEmployee) -> Employee:
    if not employee.can_repair:
        raise HTTPException(403, "Операция доступна только технику.")
    return employee


def write_employee(employee: CurrentEmployee, db: Db) -> Employee:
    # Права не могут измениться до commit записи; автор берётся из HTTP-аутентификации.
    row = db.execute(
        f"SELECT {EMPLOYEE_COLUMNS} FROM employees WHERE employee_id = %s AND is_active FOR NO KEY UPDATE",
        (employee.employee_id,),
    ).fetchone()
    if not row:
        raise HTTPException(401, "Учётная запись отключена.", headers=security.make_authenticate_headers())
    db.execute("SELECT set_config('app.employee_id', %s, TRUE)", (str(employee.employee_id),))
    return Employee(**row)


def dispatcher_write(employee: Annotated[Employee, Depends(write_employee)]) -> Employee:
    return dispatcher(employee)


def technician_write(employee: Annotated[Employee, Depends(write_employee)]) -> Employee:
    return technician(employee)


Dispatcher = Annotated[Employee, Depends(dispatcher)]
Technician = Annotated[Employee, Depends(technician)]
Writer = Annotated[Employee, Depends(write_employee)]
DispatcherWriter = Annotated[Employee, Depends(dispatcher_write)]
TechnicianWriter = Annotated[Employee, Depends(technician_write)]


@router.get("/me", response_model=Employee)
def me(employee: CurrentEmployee):
    return employee
