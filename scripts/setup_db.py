"""Первоначальная настройка БД; повторный запуск не удаляет данные."""

import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg import sql

ROOT = Path(__file__).resolve().parent.parent
TABLES = (
    "departments", "employees", "rooms", "equipment_types", "equipment",
    "fault_categories", "repair_requests", "request_participants",
    "repair_works", "repair_results",
)


def required(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise ValueError(f"Задайте {name} в .env или окружении.")
    return value


def connect_admin() -> psycopg.Connection:
    return psycopg.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=int(required("POSTGRES_PORT")),
        dbname=required("POSTGRES_DB"),
        user=required("POSTGRES_USER"),
        password=required("POSTGRES_PASSWORD"),
        connect_timeout=5,
    )


def ensure_schema(conn: psycopg.Connection) -> None:
    existing = conn.execute(
        """
        SELECT count(*) FROM information_schema.tables
        WHERE table_schema = 'public' AND table_name = ANY(%s)
        """,
        (list(TABLES),),
    ).fetchone()[0]
    if existing == 0:
        conn.execute((ROOT / "data" / "schema.sql").read_text(encoding="utf-8"))
    elif existing != len(TABLES):
        raise ValueError("Обнаружена неполная схема. Исправьте её миграцией; данные не изменены.")


def setup_app_role(conn: psycopg.Connection) -> None:
    """Настройка выделенной роли проекта, не произвольной существующей роли."""
    app_user = required("APP_DB_USER")
    if app_user == conn.info.user:
        raise ValueError("APP_DB_USER должен отличаться от POSTGRES_USER.")
    if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (app_user,)).fetchone():
        conn.execute(sql.SQL("CREATE ROLE {} LOGIN").format(sql.Identifier(app_user)))

    conn.execute(sql.SQL(
        "ALTER ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
        "NOREPLICATION NOBYPASSRLS PASSWORD {}"
    ).format(sql.Identifier(app_user), sql.Literal(required("APP_DB_PASSWORD"))))
    privileges = (ROOT / "data" / "roles.sql").read_text(encoding="utf-8")
    conn.execute(sql.SQL(privileges).format(
        database=sql.Identifier(conn.info.dbname), app_role=sql.Identifier(app_user),
    ))


def setup_db() -> None:
    load_dotenv(ROOT / ".env")
    with connect_admin() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(20261201, 1)")
        conn.execute("SET LOCAL search_path TO public, pg_catalog")
        ensure_schema(conn)
        setup_app_role(conn)


if __name__ == "__main__":
    try:
        setup_db()
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    except psycopg.Error as exc:
        # Не выводим SQL или параметры подключения, которые могут содержать секреты.
        raise SystemExit(
            f"Настройка БД не выполнена (SQLSTATE: {exc.sqlstate or 'нет'}). "
            "Проверьте подключение и права администратора. Транзакция отменена."
        ) from None
    print("База данных и роль приложения настроены. Существующие данные сохранены.")
