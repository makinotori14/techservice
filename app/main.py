import streamlit as st

import session
from navigation import available_pages

st.set_page_config(page_title="Техсервис", layout="wide")

auth = session.init_authenticator()
if error := st.session_state.pop("auth_error", None):
    session.forget(auth)
    st.error(error)

try:
    session.restore(auth)

    if not st.session_state.get(session.CREDENTIALS_KEY) or st.session_state.get(session.PENDING_KEY):
        st.navigation(
            [st.Page("views/auth.py", title="Вход", default=True)],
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
    
    # тут аккуратно - если сразу выйти куки не успеют удалиться и мы не выйдем

    if not st.session_state.get(session.CREDENTIALS_KEY):
        st.navigation([st.Page("views/auth.py", title="Вход", default=True)], position="hidden").run()
        st.success("Вы вышли из системы.")
        if warning := st.session_state.pop("logout_warning", None):
            st.warning(warning)
        st.stop()

    pages = [
        st.Page(page.path, title=page.title, default=page.default)
        for page in available_pages(employee)
    ]
    st.navigation(pages).run()
except session.ApiError as error:
    if error.status_code == 401:
        st.session_state["auth_error"] = str(error)
        st.rerun()
    st.error(str(error))
    if error.outcome_unknown:
        st.warning("Перед повтором проверьте результат: операция могла уже сохраниться.")
