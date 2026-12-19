import base64
import binascii
import hashlib
import re
import secrets
from typing import Annotated

import bcrypt
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBasic, HTTPBasicCredentials, HTTPBearer
from fastapi.security.utils import get_authorization_scheme_param

from backend.db import Db
from backend.schemas import Employee, LoginInput, LoginResult


class UTF8HTTPBasic(HTTPBasic):
    """RFC 7617: поддержка тех же UTF-8 паролей, что и в Streamlit."""

    def make_authenticate_headers(self):
        return {"WWW-Authenticate": 'Basic realm="techservice", charset="UTF-8"'}

    async def __call__(self, request: Request) -> HTTPBasicCredentials | None:
        scheme, value = get_authorization_scheme_param(request.headers.get("Authorization"))
        if scheme.lower() != "basic":
            if not self.auto_error:
                return None
            raise self.make_not_authenticated_error()
        if len(value) > 2048:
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
public_router = APIRouter(prefix="/auth", tags=["Авторизация"])
basic_security = UTF8HTTPBasic(realm="techservice", scheme_name="HTTPBasic", auto_error=False)
bearer_security = HTTPBearer(auto_error=False)
EMPLOYEE_COLUMNS = "employee_id, department_id, full_name, email, can_assign, can_repair, is_active"
# Неизвестный пользователь также проходит bcrypt-проверку.
DUMMY_HASH = bcrypt.hashpw(b"not-a-real-password", bcrypt.gensalt())


def unauthorized():
    return HTTPException(401, "Вход недействителен. Войдите заново.", headers={"WWW-Authenticate": "Bearer"})


def security(
    basic: Annotated[HTTPBasicCredentials | None, Depends(basic_security)],
    bearer: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_security)],
):
    if bearer:
        if not re.fullmatch(r"[0-9a-f]{64}", bearer.credentials):
            raise unauthorized()
        return bearer
    if basic:
        return basic
    raise unauthorized()


def verify_password(db, email, password, *, lock=False):
    row = db.execute(
        f"SELECT {EMPLOYEE_COLUMNS}, password_hash FROM employees WHERE email = %s" + (" FOR SHARE" if lock else ""),
        (email.strip().lower(),),
    ).fetchone()
    try:
        valid = bcrypt.checkpw(
            password.encode("utf-8"),
            row["password_hash"].encode("utf-8") if row else DUMMY_HASH,
        )
    except (ValueError, TypeError):
        valid = False
    if not valid or not row or not row["is_active"]:
        raise HTTPException(401, "Неверная почта или пароль.", headers=basic_security.make_authenticate_headers())
    return row


def token_hash(token):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def current_employee(credentials: Annotated[HTTPBasicCredentials | HTTPAuthorizationCredentials, Depends(security)], db: Db) -> Employee:
    if isinstance(credentials, HTTPBasicCredentials):
        row = verify_password(db, credentials.username, credentials.password)
    else:
        columns = ", ".join(f"e.{name.strip()}" for name in EMPLOYEE_COLUMNS.split(","))
        row = db.execute(
            f"""SELECT {columns} FROM auth_sessions s JOIN employees e USING (employee_id)
                WHERE s.token_hash = %s AND s.expires_at > CURRENT_TIMESTAMP AND e.is_active""",
            (token_hash(credentials.credentials),),
        ).fetchone()
        if not row:
            raise unauthorized()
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
        raise unauthorized()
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


@public_router.post("/login", response_model=LoginResult)
def login(body: LoginInput, db: Db, response: Response):
    row = verify_password(db, body.email, body.password.get_secret_value(), lock=True)
    token = secrets.token_hex(32)
    db.execute("DELETE FROM auth_sessions WHERE expires_at <= CURRENT_TIMESTAMP")
    result = db.execute(
        """INSERT INTO auth_sessions (token_hash, employee_id, expires_at)
           VALUES (%s, %s, CURRENT_TIMESTAMP + interval '1 day') RETURNING expires_at""",
        (token_hash(token), row["employee_id"]),
    ).fetchone()
    response.headers["Cache-Control"] = "no-store"
    return {
        "access_token": token, "expires_at": result["expires_at"],
        "employee": {key: row[key] for key in Employee.model_fields},
    }


@router.post("/logout", status_code=204)
def logout(db: Db, employee: CurrentEmployee, credentials: Annotated[HTTPBasicCredentials | HTTPAuthorizationCredentials, Depends(security)]):
    if not isinstance(credentials, HTTPAuthorizationCredentials):
        raise HTTPException(400, "Для выхода передайте Bearer-токен API-сессии.")
    db.execute("DELETE FROM auth_sessions WHERE token_hash = %s", (token_hash(credentials.credentials),))
    return Response(status_code=204, headers={"Cache-Control": "no-store"})
