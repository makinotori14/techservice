"""Одноразовое создание таблиц и выделенной роли приложения.

SQL-файлы читаются с кодировкой utf-8-sig: она снимает BOM, который
Windows-редакторы добавляют в начало файла. PostgreSQL такой символ
считает частью команды и отвечает синтаксической ошибкой 42601.
"""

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
        conn.execute(
            (ROOT / "sql" / "core" / "schema.sql").read_text(encoding="utf-8-sig")
        )
        conn.execute(
            (ROOT / "sql" / "core" / "request_creation.sql").read_text(encoding="utf-8-sig")
        )
        conn.execute(
            (ROOT / "sql" / "core" / "functions.sql").read_text(encoding="utf-8-sig")
        )
        conn.execute(
            (ROOT / "sql" / "core" / "triggers.sql").read_text(encoding="utf-8-sig")
        )
        conn.execute((ROOT / "sql" / "core" / "auth_sessions.sql").read_text(encoding="utf-8-sig"))
        # Аналитические представления и сводка по категориям
        conn.execute(
            (ROOT / "sql" / "core" / "analytics.sql").read_text(encoding="utf-8-sig")
        )
        conn.execute(
            sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                sql.Identifier(os.environ["APP_DB_USER"]),
                sql.Literal(os.environ["APP_DB_PASSWORD"]),
            )
        )
        for path in ("core/roles.sql", "updates/security.sql"):
            settings = (ROOT / "sql" / path).read_text(encoding="utf-8-sig")
            conn.execute(
                sql.SQL(settings).format(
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
        diag = exc.diag
        extras = []
        if diag.message_hint:
            extras.append(f"подсказка: {diag.message_hint}")
        if diag.statement_position:
            extras.append(f"позиция символа в SQL: {diag.statement_position}")
        raise SystemExit(
            f"Настройка БД не выполнена (SQLSTATE: {exc.sqlstate or 'нет'}: "
            f"{diag.message_primary or exc}"
            + ("; " + "; ".join(extras) if extras else "")
            + "). Транзакция отменена. Скрипт предназначен только для первоначальной настройки."
        ) from None
    print("Таблицы и роль приложения созданы.")
