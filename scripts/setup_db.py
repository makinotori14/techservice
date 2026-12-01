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


def setup_db() -> bool:
    load_dotenv(ROOT / ".env")
    database = required("POSTGRES_DB")
    admin_user = required("POSTGRES_USER")
    app_user = required("APP_DB_USER")
    app_password = required("APP_DB_PASSWORD")
    if app_user == admin_user or len(app_user.encode("utf-8")) > 63:
        raise ValueError("APP_DB_USER должен быть отдельной ролью с именем до 63 байт.")

    with psycopg.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=int(required("POSTGRES_PORT")),
        dbname=database,
        user=admin_user,
        password=required("POSTGRES_PASSWORD"),
        connect_timeout=5,
    ) as conn:
        # Два одновременных запуска настройки не должны создавать одни объекты.
        conn.execute("SELECT pg_advisory_xact_lock(20261201, 1)")
        conn.execute("SET LOCAL search_path TO public, pg_catalog")
        existing = {
            row[0] for row in conn.execute(
                """
                SELECT table_name FROM information_schema.tables
                WHERE table_schema = 'public' AND table_name = ANY(%s)
                """,
                (list(TABLES),),
            )
        }
        if existing and existing != set(TABLES):
            raise ValueError(
                "Обнаружена неполная схема. Исправьте её миграцией; "
                "существующие данные не изменены."
            )
        created_schema = not existing
        if created_schema:
            conn.execute((ROOT / "data" / "schema.sql").read_text(encoding="utf-8"))

        role = conn.execute(
            """
            SELECT rolsuper OR rolcreatedb OR rolcreaterole
                   OR rolreplication OR rolbypassrls
            FROM pg_roles WHERE rolname = %s
            """,
            (app_user,),
        ).fetchone()
        if role is not None and role[0]:
            raise ValueError("APP_DB_USER уже имеет расширенные права. Выберите отдельную роль.")
        if role is not None and conn.execute(
            """
            SELECT EXISTS (
                SELECT 1 FROM pg_auth_members m
                JOIN pg_roles r ON r.oid = m.member WHERE r.rolname = %s
            )
            """,
            (app_user,),
        ).fetchone()[0]:
            raise ValueError("APP_DB_USER не должен состоять в других ролях.")
        if role is not None and conn.execute(
            """
            SELECT EXISTS (
                SELECT 1 FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                JOIN pg_roles r ON r.oid = c.relowner
                WHERE r.rolname = %s AND n.nspname = 'public'
                  AND c.relname = ANY(%s)
            )
            """,
            (app_user, list(TABLES)),
        ).fetchone()[0]:
            raise ValueError("APP_DB_USER не должен владеть таблицами проекта.")
        if role is None:
            conn.execute(sql.SQL("CREATE ROLE {} LOGIN").format(sql.Identifier(app_user)))

        # ALTER ROLE не принимает пароль как bind-параметр: Literal экранирует его.
        conn.execute(
            sql.SQL(
                "ALTER ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
                "NOREPLICATION NOBYPASSRLS PASSWORD {}"
            ).format(sql.Identifier(app_user), sql.Literal(app_password))
        )
        privileges = (ROOT / "data" / "roles.sql").read_text(encoding="utf-8")
        conn.execute(sql.SQL(privileges).format(
            database=sql.Identifier(database), app_role=sql.Identifier(app_user),
        ))
        if conn.execute(
            "SELECT has_schema_privilege(%s, 'public', 'CREATE')", (app_user,),
        ).fetchone()[0]:
            raise ValueError("APP_DB_USER не должен владеть схемой public или создавать в ней объекты.")
    return created_schema


if __name__ == "__main__":
    try:
        created = setup_db()
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    except psycopg.Error as exc:
        # Не выводим SQL или параметры подключения, которые могут содержать секреты.
        raise SystemExit(
            f"Настройка БД не выполнена (SQLSTATE: {exc.sqlstate or 'нет'}). "
            "Проверьте подключение и права администратора. Транзакция отменена."
        ) from None
    print("Схема создана." if created else "Схема уже существует, данные сохранены.")
    print("Роль приложения и её права настроены.")
