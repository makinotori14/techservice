import streamlit as st

import session

st.title("Техсервис")

if st.session_state.get(session.CREDENTIALS_KEY):
    if st.session_state.get(session.PENDING_KEY):
        session.finish_cookie_login()
    else:
        st.info("Вы уже вошли в систему. Выберите страницу в боковой панели.")
    st.stop()

with st.form("login", clear_on_submit=True):
    email = st.text_input("Почта")
    password = st.text_input("Пароль", type="password")
    submitted = st.form_submit_button("Войти")

if submitted:
    if not email.strip() or not password:
        st.error("Укажите почту и пароль.")
    else:
        try:
            session.login(email, password)
        except session.ApiError as error:
            st.error(str(error))
        else:
            session.finish_cookie_login()
