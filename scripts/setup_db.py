import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg import sql

ROOT = Path(__file__).resolve().parent.parent


def setup_db():
    load_dotenv(ROOT / ".env")
    with psycopg.connect(
        host=os.getenv("POSTGRES_HOST"), port=int(os.getenv("POSTGRES_PORT")),
        dbname=os.environ["POSTGRES_DB"], user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"], connect_timeout=5,
    ) as conn:
        conn.execute("SET LOCAL search_path TO public, pg_catalog")
        for name in ("schema", "request_creation", "functions", "triggers", "auth_sessions", "analytics"):
            conn.execute((ROOT / f"sql/core/{name}.sql").read_text(encoding="utf-8"))
        app_role = sql.Identifier(os.environ["APP_DB_USER"])
        conn.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
            app_role, sql.Literal(os.environ["APP_DB_PASSWORD"]),
        ))
        for path in ("core/roles.sql", "updates/security.sql"):
            settings = (ROOT / "sql" / path).read_text(encoding="utf-8")
            conn.execute(sql.SQL(settings).format(database=sql.Identifier(conn.info.dbname), app_role=app_role))


if __name__ == "__main__":
    setup_db()
    print("Таблицы и роль приложения созданы.")
