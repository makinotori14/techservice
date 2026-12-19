import streamlit as st

import session
from navigation import available_pages

st.set_page_config(page_title="Техсервис", layout="wide")

if st.session_state.get(session.CREDENTIALS_KEY):
    try:
        # Профиль обновляется при каждом запуске: права и активность
        # сотрудника всегда актуальны, недействительный вход сбрасывается.
        session.refresh_employee()
    except session.ApiError as error:
        if error.status_code == 401:
            session.logout()
        else:
            st.error(str(error))
            st.stop()

if not st.session_state.get(session.CREDENTIALS_KEY):
    st.session_state.pop("employee", None)
    st.navigation(
        [st.Page("pages/auth.py", title="Вход", default=True)],
        position="hidden",
    ).run()
    if notice := st.session_state.pop("logout_notice", None):
        st.success(notice)
    st.stop()

employee = st.session_state["employee"]
st.sidebar.write(employee["full_name"])
if st.sidebar.button("Выйти"):
    session.logout()
    st.session_state["logout_notice"] = "Вы вышли из системы."
    st.rerun()

pages = [
    st.Page(page.path, title=page.title, default=page.default)
    for page in available_pages(employee)
]
st.navigation(pages).run()
