"""Одноразовое создание таблиц и выделенной роли приложения."""

import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg import sql

ROOT = Path(__file__).resolve().parent.parent


def setup_db() -> None:
    load_dotenv(ROOT / ".env")
    with psycopg.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=int(os.environ["POSTGRES_PORT"]),
        dbname=os.environ["POSTGRES_DB"],
        user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        connect_timeout=5,
    ) as conn:
        conn.execute("SET LOCAL search_path TO public, pg_catalog")
        # Единая миграция: схема, затем бизнес-функции и триггеры, затем права
        conn.execute((ROOT / "sql" / "core" / "schema.sql").read_text(encoding="utf-8"))
        conn.execute(
            (ROOT / "sql" / "core" / "functions.sql").read_text(encoding="utf-8")
        )
        conn.execute(
            (ROOT / "sql" / "core" / "triggers.sql").read_text(encoding="utf-8")
        )
        conn.execute(
            sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                sql.Identifier(os.environ["APP_DB_USER"]),
                sql.Literal(os.environ["APP_DB_PASSWORD"]),
            )
        )
        privileges = (ROOT / "sql" / "core" / "roles.sql").read_text(encoding="utf-8")
        conn.execute(
            sql.SQL(privileges).format(
                database=sql.Identifier(conn.info.dbname),
                app_role=sql.Identifier(os.environ["APP_DB_USER"]),
            )
        )


if __name__ == "__main__":
    try:
        setup_db()
    except (KeyError, ValueError) as exc:
        raise SystemExit(str(exc)) from None
    except psycopg.Error as exc:
        raise SystemExit(
            f"Настройка БД не выполнена (SQLSTATE: {exc.sqlstate or 'нет'}). "
            "Транзакция отменена. Скрипт предназначен только для первоначальной настройки."
        ) from None
    print("Таблицы и роль приложения созданы.")
