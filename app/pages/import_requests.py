from pathlib import Path

import streamlit as st


if not st.session_state.get("employee", {}).get("can_assign"):
    st.error("Импорт заявок доступен только активному диспетчеру.")
    st.stop()

st.title("Импорт заявок")
st.write("Скачайте шаблон, заполните его и загрузите CSV-файл.")
st.caption("Формат: CSV в UTF-8, разделитель — точка с запятой (;).")

template = Path(__file__).resolve().parents[2] / "data" / "requests_example.csv"
st.download_button(
    "Скачать шаблон",
    data=template.read_bytes(),
    file_name="requests_example.csv",
    mime="text/csv",
)

uploaded_file = st.file_uploader("Загрузите CSV-файл", type=["csv"])
if uploaded_file is not None:
    st.info("пока импорт не работает :p")

st.caption("Загруженный файл не сохраняется на диск, данные в БД не изменяются.")
