import streamlit as st

from auth import get_authenticator

st.set_page_config(page_title="Техсервис", layout="wide")

if not st.session_state.get("authentication_status") or st.session_state.get("auth_cookie_pending"):
    st.session_state.pop("employee", None)
    st.navigation(
        [st.Page("pages/auth.py", title="Вход", default=True)],
        position="hidden",
    ).run()
    st.stop()

auth, employees = get_authenticator()
employee = employees.get(st.session_state.get("username"))
if not employee or not employee["is_active"]:
    st.session_state.pop("employee", None)
    auth.logout(location="unrendered")
    st.navigation([st.Page("pages/auth.py", title="Вход", default=True)], position="hidden")
    st.error("Учётная запись отключена или удалена.")
    st.stop()

st.session_state["employee"] = {
    key: employee[key]
    for key in ("employee_id", "full_name", "can_assign", "can_repair")
}
st.sidebar.write(employee["full_name"])
auth.logout("Выйти", location="sidebar")
if not st.session_state.get("authentication_status"):
    st.session_state.pop("employee", None)
    st.navigation([st.Page("pages/auth.py", title="Вход", default=True)], position="hidden")
    st.success("Вы вышли из системы.")
    st.stop()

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
