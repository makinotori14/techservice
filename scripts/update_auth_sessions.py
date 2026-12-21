"""Обновление БД версии c3d2d76 для API-сессий FastAPI."""

import os

import psycopg
from psycopg import sql

from .db import ROOT, admin_connection


def update_auth_sessions():
    with admin_connection() as conn:
        app_role = os.environ["APP_DB_USER"]
        login_role = conn.execute(
            "SELECT rolcanlogin AND NOT rolsuper FROM pg_roles WHERE rolname = %s",
            (app_role,),
        ).fetchone()
        if app_role == conn.info.user or login_role != (True,):
            raise ValueError("APP_DB_USER должен указывать на существующую отдельную роль приложения с LOGIN.")

        conn.execute((ROOT / "sql/core/auth_sessions.sql").read_text(encoding="utf-8"))
        roles = (ROOT / "sql/core/roles.sql").read_text(encoding="utf-8")
        conn.execute(sql.SQL(roles).format(
            database=sql.Identifier(conn.info.dbname),
            app_role=sql.Identifier(app_role),
        ))


if __name__ == "__main__":
    try:
        update_auth_sessions()
    except (KeyError, ValueError) as error:
        raise SystemExit(str(error)) from None
    except psycopg.Error as error:
        detail = error.diag.message_primary or "проверьте параметры подключения"
        raise SystemExit(f"Миграция отменена (SQLSTATE {error.sqlstate or 'нет'}): {detail}") from None
    print("Схема и права API-сессий готовы.")
