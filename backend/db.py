"""Подключение и транзакция на HTTP-запрос, без зависимости от Streamlit."""

import logging
import os
from pathlib import Path
from typing import Annotated

import psycopg
from dotenv import load_dotenv
from fastapi import Depends, HTTPException
from psycopg import sql
from psycopg.rows import dict_row


logger = logging.getLogger(__name__)


def get_db():
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    try:
        settings = {
            "host": os.getenv("POSTGRES_HOST", "localhost"),
            "port": int(os.getenv("POSTGRES_PORT", "5432")),
            "dbname": os.environ["POSTGRES_DB"],
            "user": os.environ["APP_DB_USER"],
            "password": os.environ["APP_DB_PASSWORD"],
        }
    except (KeyError, ValueError):
        raise HTTPException(503, "Не настроено подключение к PostgreSQL.") from None
    with psycopg.connect(
        **settings, row_factory=dict_row, connect_timeout=5,
        options="-c statement_timeout=30000 -c lock_timeout=5000",
    ) as conn:
        yield conn


# Commit/rollback завершается до отправки успешного ответа, в том числе при импорте.
Db = Annotated[psycopg.Connection, Depends(get_db, scope="function")]


def required(row):
    if row is None:
        raise HTTPException(404, "Запись не найдена.")
    return row


def paginate(conn, statement, params, pagination, order_by):
    """order_by задаётся только кодом сервера, не строкой из HTTP-запроса."""
    source = sql.SQL(statement) if isinstance(statement, str) else statement
    total = conn.execute(
        sql.SQL("SELECT count(*) AS total FROM ({}) AS source").format(source), params,
    ).fetchone()["total"]
    items = conn.execute(
        sql.SQL("SELECT * FROM ({}) AS source ORDER BY {} LIMIT %(page_limit)s OFFSET %(page_offset)s")
        .format(source, sql.SQL(order_by)),
        dict(params, page_limit=pagination.page_size, page_offset=(pagination.page - 1) * pagination.page_size),
    ).fetchall()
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
