"""Первоначальная настройка БД и роли приложения одной транзакцией."""

import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg import sql

ROOT = Path(__file__).resolve().parent.parent


def setup_db() -> None:
    load_dotenv(ROOT / ".env")
    with psycopg.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"), port=int(os.getenv("POSTGRES_PORT", "5432")),
        dbname=os.environ["POSTGRES_DB"], user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"], connect_timeout=5,
    ) as conn:
        conn.execute("SET LOCAL search_path TO public, pg_catalog")
        for name in ("schema", "request_creation", "functions", "triggers", "auth_sessions", "analytics"):
            conn.execute((ROOT / f"sql/core/{name}.sql").read_text(encoding="utf-8-sig"))
        app_role = sql.Identifier(os.environ["APP_DB_USER"])
        conn.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
            app_role, sql.Literal(os.environ["APP_DB_PASSWORD"]),
        ))
        for path in ("core/roles.sql", "updates/security.sql"):
            settings = (ROOT / "sql" / path).read_text(encoding="utf-8-sig")
            conn.execute(sql.SQL(settings).format(database=sql.Identifier(conn.info.dbname), app_role=app_role))


if __name__ == "__main__":
    try:
        setup_db()
    except (KeyError, ValueError) as exc:
        raise SystemExit(str(exc)) from None
    except psycopg.Error as exc:
        raise SystemExit(
            f"Настройка БД отменена (SQLSTATE {exc.sqlstate or 'нет'}): "
            f"{exc.diag.message_primary or 'Не удалось подключиться к PostgreSQL.'}"
        ) from None
    print("Таблицы и роль приложения созданы.")
