"""Добавление API-сессий в существующую БД, без изменения прикладных данных."""

import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg import sql


ROOT = Path(__file__).resolve().parent.parent


def update_auth():
    load_dotenv(ROOT / ".env")
    with psycopg.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"), port=int(os.environ["POSTGRES_PORT"]),
        dbname=os.environ["POSTGRES_DB"], user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"], connect_timeout=5,
    ) as conn:
        if conn.execute("SELECT to_regclass('public.employees')").fetchone()[0] is None:
            raise ValueError("Сначала подготовьте схему БД через setup_db.py.")
        conn.execute((ROOT / "sql/core/auth_sessions.sql").read_text(encoding="utf-8-sig"))
        role = sql.Identifier(os.environ["APP_DB_USER"])
        conn.execute(sql.SQL("REVOKE ALL ON TABLE public.auth_sessions FROM {}").format(role))
        conn.execute(sql.SQL("GRANT SELECT, INSERT, DELETE ON TABLE public.auth_sessions TO {}").format(role))


if __name__ == "__main__":
    try:
        update_auth()
    except (KeyError, ValueError) as error:
        raise SystemExit(str(error)) from None
    except psycopg.Error as error:
        raise SystemExit(f"Обновление авторизации отменено (SQLSTATE {error.sqlstate or 'нет'}).") from None
    print("API-сессии настроены. Прикладные данные сохранены.")
