import streamlit as st

import session
from navigation import available_pages

st.set_page_config(page_title="Техсервис", layout="wide")

try:
    auth = session.init_authenticator()
    session.restore(auth)
except session.ApiError as error:
    if error.status_code == 401:
        session.forget(auth)
        st.warning("Сохранённый вход истёк или отозван. Войдите заново.")
    else:
        st.error(str(error))
        st.stop()

if not st.session_state.get(session.CREDENTIALS_KEY) or st.session_state.get(session.PENDING_KEY):
    st.navigation(
        [st.Page("pages/auth.py", title="Вход", default=True)],
        position="hidden",
    ).run()
    if notice := st.session_state.pop("logout_notice", None):
        st.success(notice)
    if warning := st.session_state.pop("logout_warning", None):
        st.warning(warning)
    st.stop()

employee = st.session_state["employee"]
st.sidebar.write(employee["full_name"])
auth.logout("Выйти", location="sidebar", callback=session.logout)
if not st.session_state.get(session.CREDENTIALS_KEY):
    # Не обрываем текущий render: iframe библиотеки должен успеть удалить cookie.
    st.navigation([st.Page("pages/auth.py", title="Вход", default=True)], position="hidden").run()
    st.success("Вы вышли из системы.")
    if warning := st.session_state.pop("logout_warning", None):
        st.warning(warning)
    st.stop()

pages = [
    st.Page(page.path, title=page.title, default=page.default)
    for page in available_pages(employee)
]
st.navigation(pages).run()
