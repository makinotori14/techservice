import os
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv
from streamlit.connections import SQLConnection


def get_connection() -> SQLConnection:
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")

    return st.connection(
        "postgresql",
        type="sql",
        dialect="postgresql",
        driver="psycopg",
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=int(os.environ["POSTGRES_PORT"]),
        database=os.environ["POSTGRES_DB"],
        username=os.environ["APP_DB_USER"],
        password=os.environ["APP_DB_PASSWORD"],
        pool_pre_ping=True,
        connect_args={"connect_timeout": 5},
    )
