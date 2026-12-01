from pathlib import Path

import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from db import get_connection

st.write("Hello World!")

try:
    conn = get_connection()
    conn.query("SELECT 1;", ttl=0)
except (KeyError, ValueError, SQLAlchemyError):
    st.error("Не удалось подключиться к PostgreSQL. Проверьте .env и запуск базы данных.")
    st.stop()

st.success("Подключение к PostgreSQL установлено.")
