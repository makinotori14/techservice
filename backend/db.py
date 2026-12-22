import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

import psycopg
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request
from psycopg import sql
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from starlette.concurrency import run_in_threadpool


logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    with ConnectionPool(
        kwargs={
            "host": os.getenv("POSTGRES_HOST", "localhost"),
            "port": int(os.getenv("POSTGRES_PORT", "5432")),
            "dbname": os.environ["POSTGRES_DB"],
            "user": os.environ["APP_DB_USER"],
            "password": os.environ["APP_DB_PASSWORD"],
            "row_factory": dict_row,
            "connect_timeout": 5,
            "options": "-c statement_timeout=30000 -c lock_timeout=5000",
        },
        min_size=5, max_size=5, timeout=5, open=False,
    ) as pool:
        await run_in_threadpool(pool.wait)
        app.state.db_pool = pool
        yield


def get_db(request: Request):
    with request.app.state.db_pool.connection() as conn:
        yield conn


# Commit/rollback завершается до отправки успешного ответа, в том числе при импорте.
Db = Annotated[psycopg.Connection, Depends(get_db, scope="function")]


def required(row):
    if row is None:
        raise HTTPException(404, "Запись не найдена.")
    return row


def pagination_queries(statement, params, pagination, order_by):
    source = sql.SQL(statement) if isinstance(statement, str) else statement
    return {
        "count": (sql.SQL("SELECT count(*) AS total FROM ({}) AS source").format(source), params),
        "page": (
            sql.SQL("SELECT * FROM ({}) AS source ORDER BY {} LIMIT %(page_limit)s OFFSET %(page_offset)s")
            .format(source, sql.SQL(order_by)),
            dict(params, page_limit=pagination.page_size, page_offset=(pagination.page - 1) * pagination.page_size),
        ),
    }


def paginate(conn, statement, params, pagination, order_by):
    queries = pagination_queries(statement, params, pagination, order_by)
    total = conn.execute(*queries["count"]).fetchone()["total"]
    items = conn.execute(*queries["page"]).fetchall()
    return {"items": items, "total": total, "page": pagination.page, "page_size": pagination.page_size}


def database_error(error):
    if isinstance(error, psycopg.errors.UniqueViolation):
        return 409, "Запись с таким значением уже существует или у оборудования есть активная заявка."
    if isinstance(error, (psycopg.errors.ForeignKeyViolation, psycopg.errors.RestrictViolation)):
        return 409, "Связанная запись не существует или используется другими объектами."
    if isinstance(error, (psycopg.errors.CheckViolation, psycopg.errors.NotNullViolation,
                          psycopg.errors.StringDataRightTruncation, psycopg.errors.InvalidTextRepresentation)):
        return 422, "Данные не соответствуют ограничениям базы данных."
    if isinstance(error, psycopg.errors.RaiseException):
        return 409, error.diag.message_primary or "Операция недоступна в текущем состоянии."
    if isinstance(error, (psycopg.errors.DeadlockDetected, psycopg.errors.SerializationFailure,
                          psycopg.errors.LockNotAvailable)):
        return 409, "Конкурентное изменение данных. Повторите операцию."
    logger.error("Ошибка PostgreSQL: %s, SQLSTATE %s", type(error).__name__, error.sqlstate)
    if isinstance(error, (psycopg.OperationalError, psycopg.errors.InsufficientPrivilege)):
        return 503, "База данных недоступна или у роли приложения недостаточно прав."
    return 500, "Не удалось выполнить операцию с базой данных."
