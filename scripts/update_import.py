"""Адресное обновление операций создания заявки для существующей БД."""

import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg import sql


ROOT = Path(__file__).resolve().parent.parent


def update_import():
    load_dotenv(ROOT / ".env")
    with psycopg.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=int(os.environ["POSTGRES_PORT"]),
        dbname=os.environ["POSTGRES_DB"],
        user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        connect_timeout=5,
    ) as conn:
        if conn.execute(
            "SELECT to_regprocedure('public.create_request(bigint,bigint,bigint,text,character varying)')"
        ).fetchone()[0] is None:
            raise ValueError("Сначала подготовьте схему БД через setup_db.py.")
        conn.execute((ROOT / "sql" / "core" / "request_creation.sql").read_text(encoding="utf-8-sig"))
        conn.execute(
            "REVOKE ALL ON FUNCTION public.create_request_as(bigint,bigint,bigint,bigint,text,varchar) FROM PUBLIC"
        )
        conn.execute(sql.SQL(
            "GRANT EXECUTE ON FUNCTION public.create_request_as(bigint,bigint,bigint,bigint,text,varchar) TO {}"
        ).format(sql.Identifier(os.environ["APP_DB_USER"])))
        conn.execute(sql.SQL("GRANT TEMPORARY ON DATABASE {} TO {}").format(
            sql.Identifier(conn.info.dbname), sql.Identifier(os.environ["APP_DB_USER"]),
        ))


if __name__ == "__main__":
    try:
        update_import()
    except (KeyError, ValueError) as error:
        raise SystemExit(str(error)) from None
    except psycopg.Error as error:
        raise SystemExit(
            f"Обновление импорта отменено (SQLSTATE {error.sqlstate or 'нет'}): {error.diag.message_primary}"
        ) from None
    print("Функции создания заявок обновлены. Существующие заявки не изменены.")
