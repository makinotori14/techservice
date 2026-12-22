import argparse
import os

from psycopg import sql
from psycopg.rows import tuple_row

if __package__:
    from .db import ROOT, admin_connection
else:
    from db import ROOT, admin_connection


MIGRATIONS = (
    (
        "core/schema.sql", "core/request_creation.sql", "core/functions.sql",
        "core/triggers.sql", "core/auth_sessions.sql", "core/analytics.sql",
        "core/roles.sql", "updates/security.sql",
    ),
    ("updates/analytics_indexes.sql",),
)


def current_version(conn):
    with conn.cursor(row_factory=tuple_row) as cur:
        versions = [row[0] for row in cur.execute(
            "SELECT version FROM public.schema_migrations ORDER BY version"
        ).fetchall()]
    if versions != list(range(1, len(versions) + 1)) or len(versions) > len(MIGRATIONS):
        raise ValueError("История миграций не соответствует этой версии приложения.")
    return len(versions)


def migrate(conn, target=len(MIGRATIONS)):
    if not 1 <= target <= len(MIGRATIONS):
        raise ValueError("Неизвестная версия схемы.")
    with conn.transaction(), conn.cursor(row_factory=tuple_row) as cur:
        cur.execute("SELECT pg_advisory_xact_lock(20261222)")
        cur.execute("SET LOCAL search_path TO public, pg_catalog")
        cur.execute("""
            CREATE TABLE IF NOT EXISTS public.schema_migrations (
                version INTEGER PRIMARY KEY,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        version = current_version(conn)
        if target < version:
            raise ValueError("Откат миграций не поддерживается.")
        if version == 0 and cur.execute("SELECT to_regclass('public.repair_requests')").fetchone()[0]:
            raise ValueError("У существующей схемы нет истории миграций. Используйте новую БД.")
        for number in range(version + 1, target + 1):
            app_role = sql.Identifier(os.environ["APP_DB_USER"])
            if number == 1:
                cur.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                    app_role, sql.Literal(os.environ["APP_DB_PASSWORD"]),
                ))
            for path in MIGRATIONS[number - 1]:
                statement = (ROOT / "sql" / path).read_text(encoding="utf-8")
                if path in ("core/roles.sql", "updates/security.sql"):
                    statement = sql.SQL(statement).format(
                        database=sql.Identifier(conn.info.dbname), app_role=app_role,
                    )
                cur.execute(statement)
            cur.execute("INSERT INTO public.schema_migrations (version) VALUES (%s)", (number,))


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", type=int, choices=range(1, len(MIGRATIONS) + 1), default=len(MIGRATIONS))
    args = parser.parse_args(argv)
    with admin_connection() as conn:
        migrate(conn, args.target)
    print(f"Схема обновлена до версии {args.target}.")


if __name__ == "__main__":
    main()
