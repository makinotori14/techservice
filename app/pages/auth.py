import streamlit as st
from streamlit_authenticator.utilities.exceptions import LoginError

from auth import get_authenticator

st.title("Техсервис")
auth, employees = get_authenticator()
was_authenticated = bool(st.session_state.get("authentication_status"))

try:
    auth.login(
        fields={
            "Form name": "Вход",
            "Username": "Почта",
            "Password": "Пароль",
            "Login": "Войти",
        },
        clear_on_submit=True,
    )
except LoginError:
    # Например, cookie осталась от сотрудника, которого больше нет в БД.
    auth.cookie_controller.delete_cookie()
    st.session_state["logout"] = True
    st.error("Сохранённый вход недействителен. Войдите заново.")
    st.stop()

if st.session_state.get("authentication_status"):
    employee = employees.get(st.session_state["username"])
    if employee and employee["is_active"]:
        if auth.cookie_controller.get_cookie():
            st.session_state["auth_cookie_pending"] = False
            st.rerun()
        # Не убираем компонент записи cookie до подтверждения от браузера.
        # При первом входе его уже отрисовал auth.login().
        if was_authenticated:
            auth.cookie_controller.set_cookie()
        if st.session_state.get("set"):
            st.session_state["auth_cookie_pending"] = False
            st.rerun()
        st.session_state["auth_cookie_pending"] = True
        st.info("Сохраняем вход…")
    else:
        auth.logout(location="unrendered")
        st.session_state["auth_cookie_pending"] = False
        st.error("Учётная запись отключена.")
elif st.session_state.get("authentication_status") is False:
    st.error("Неверная почта или пароль.")
