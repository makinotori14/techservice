import streamlit as st

st.set_page_config(page_title="Техсервис", layout="wide")

page = st.navigation(
    [
        st.Page("pages/home.py", title="Главная", default=True),
        st.Page("pages/equipment.py", title="Оборудование"),
        st.Page("pages/requests.py", title="Мои заявки"),
        st.Page("pages/dispatch.py", title="Диспетчерская"),
        st.Page("pages/repairs.py", title="Мои ремонты"),
        st.Page("pages/references.py", title="Справочники"),
        st.Page("pages/reports.py", title="Отчёты"),
    ],
    position="sidebar",
)
page.run()
