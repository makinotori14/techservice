import streamlit as st

import session

st.title("Техсервис")
employee = st.session_state["employee"]
st.text(f"Здравствуйте, {employee['full_name']}!")
st.write("Здесь можно подать заявку на ремонт оборудования, отменить её до назначения техника и посмотреть результат ремонта.")

st.page_link("views/requests.py", label="Мои заявки")
st.page_link("views/equipment.py", label="Оборудование")
st.page_link("views/reports.py", label="Отчёты")

if employee["can_assign"]:
    st.write("Вы можете назначать техников, импортировать заявки и управлять оборудованием, справочниками и сотрудниками.")
    st.page_link("views/dispatch.py", label="Диспетчерская")
    st.page_link("views/import_requests.py", label="Импорт заявок")
    st.page_link("views/references.py", label="Справочники")

if employee["can_repair"]:
    st.write("Вы можете добавлять работы и завершать назначенные вам ремонты.")
    st.page_link("views/repairs.py", label="Мои ремонты")

st.subheader("Подключение к API")
with session.api_client() as api:
    api.get("/health/db")
st.success("Backend доступен, PostgreSQL отвечает.")
