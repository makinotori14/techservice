import streamlit as st
import streamlit_authenticator as stauth
from sqlalchemy.exc import SQLAlchemyError

from db import get_connection


AUTH_COOKIE_NAME = "techservice_auth"


def get_authenticator():
    try:
        employees = get_connection().query(
            """
            SELECT employee_id, email, full_name, password_hash,
                   can_assign, can_repair, is_active
            FROM employees
            """,
            ttl=0,
        ).set_index("email").to_dict("index")
    except (KeyError, ValueError, SQLAlchemyError):
        st.error("Не удалось загрузить сотрудников. Проверьте подключение к БД.")
        st.stop()

    credentials = {
        "usernames": {
            email: {"name": employee["full_name"], "password": employee["password_hash"]}
            for email, employee in employees.items()
        }
    }
    auth = stauth.Authenticate(
        credentials,
        cookie_name=AUTH_COOKIE_NAME,
        cookie_key=st.secrets["auth"]["cookie_key"],
        cookie_expiry_days=1,
        auto_hash=False,
    )
    return auth, employees
