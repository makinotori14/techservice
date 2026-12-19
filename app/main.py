import streamlit as st
from streamlit_authenticator.utilities.exceptions import LoginError

from auth import AUTH_COOKIE_NAME, get_authenticator
from navigation import available_pages

st.set_page_config(page_title="Техсервис", layout="wide")

auth = None
if (
    not st.session_state.get("authentication_status")
    and not st.session_state.get("logout")
    and AUTH_COOKIE_NAME in st.context.cookies
):
    auth, employees = get_authenticator()
    try:
        # Проверяем cookie до выбора маршрута, без задержки формы входа.
        if token := auth.cookie_controller.get_cookie():
            auth.authentication_controller.login(token=token)
    except LoginError:
        # Страница входа покажет ошибку и удалит cookie удалённого сотрудника.
        pass

if not st.session_state.get("authentication_status") or st.session_state.get("auth_cookie_pending"):
    st.session_state.pop("employee", None)
    st.navigation(
        [st.Page("pages/auth.py", title="Вход", default=True)],
        position="hidden",
    ).run()
    st.stop()

if auth is None:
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

pages = [
    st.Page(page.path, title=page.title, default=page.default)
    for page in available_pages(employee)
]
st.navigation(pages).run()
