import os
from pathlib import Path

import pandas as pd
import psycopg
import streamlit as st
from dotenv import load_dotenv

st.title("Оборудование")

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

try:
    with psycopg.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=int(os.environ["POSTGRES_PORT"]),
        dbname=os.environ["POSTGRES_DB"],
        user=os.environ["APP_DB_USER"],
        password=os.environ["APP_DB_PASSWORD"],
        connect_timeout=5,
    ) as conn:
        with conn.cursor() as cursor:
            cursor.execute("SELECT * FROM equipment ORDER BY equipment_id")
            equipment = pd.DataFrame(
                cursor.fetchall(),
                columns=[column.name for column in cursor.description],
            )
except (KeyError, ValueError, psycopg.Error):
    st.error("Не удалось загрузить оборудование. Проверьте подключение к БД.")
else:
    st.dataframe(equipment, hide_index=True, width="stretch")

st.page_link("pages/requests.py", label="Подать заявку на ремонт")
