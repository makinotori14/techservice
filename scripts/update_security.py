"""Обновление прав и настроек журналирования существующей БД."""

import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg import sql


ROOT = Path(__file__).resolve().parent.parent


def update_security():
    load_dotenv(ROOT / ".env")
    app_user = os.environ["APP_DB_USER"]
    admin_user = os.environ["POSTGRES_USER"]
    if app_user == admin_user:
        raise ValueError("APP_DB_USER должен отличаться от POSTGRES_USER.")
    with psycopg.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=int(os.environ["POSTGRES_PORT"]),
        dbname=os.environ["POSTGRES_DB"],
        user=admin_user,
        password=os.environ["POSTGRES_PASSWORD"],
        connect_timeout=5,
    ) as conn:
        settings = (ROOT / "sql" / "updates" / "security.sql").read_text(encoding="utf-8-sig")
        conn.execute(sql.SQL(settings).format(
            database=sql.Identifier(conn.info.dbname),
            app_role=sql.Identifier(app_user),
        ))


if __name__ == "__main__":
    try:
        update_security()
    except (KeyError, ValueError) as error:
        raise SystemExit(str(error)) from None
    except psycopg.Error as error:
        raise SystemExit(
            f"Обновление прав отменено (SQLSTATE {error.sqlstate or 'нет'}): {error.diag.message_primary}"
        ) from None
    print("Права и настройки журнала обновлены. Переподключите приложение к БД.")
