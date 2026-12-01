import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from db import get_connection

st.title("Техсервис")
st.info("Тут будет обзор системы: новые заявки, текущие ремонты и последние события.")

st.subheader("Подключение к базе данных")
try:
    conn = get_connection()
    conn.query("SELECT 1;", ttl=0)
except (KeyError, ValueError, SQLAlchemyError):
    st.error("Не удалось подключиться к PostgreSQL. Проверьте .env и запуск базы данных.")
else:
    st.success("Подключение к PostgreSQL установлено.")
