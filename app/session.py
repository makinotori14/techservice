"""Сессия Streamlit: учётные данные HTTP API и профиль сотрудника.

Пароль хранится только в памяти процесса Streamlit (st.session_state) на время
пользовательской сессии. Он не сохраняется в cookie, на диск, в .env или в
конфигурацию; кнопка «Выйти» и закрытие сессии удаляют его.
"""

import streamlit as st
from contextlib import contextmanager

if __package__:
    from .api_client import ApiClient, ApiError, BasicCredentials
else:
    from api_client import ApiClient, ApiError, BasicCredentials

CREDENTIALS_KEY = "api_credentials"
EMPLOYEE_KEY = "employee"


def get_client() -> ApiClient:
    """Клиент с учётными данными текущего пользователя; новый объект на вызов."""
    credentials = st.session_state.get(CREDENTIALS_KEY)
    if not credentials:
        raise ApiError("Требуется вход в систему.", status_code=401)
    return ApiClient(credentials=credentials)


def login(email: str, password: str) -> None:
    """Проверяет почту и пароль через /auth/me и сохраняет их в сессии."""
    credentials = BasicCredentials(email=email, password=password)
    with ApiClient(credentials=credentials) as api:
        employee = api.get("/auth/me")
    st.session_state[CREDENTIALS_KEY] = credentials
    st.session_state[EMPLOYEE_KEY] = dict(employee)


def refresh_employee() -> dict:
    """Обновляет профиль по /auth/me; 401 означает недействительный вход."""
    with get_client() as api:
        employee = api.get("/auth/me")
    st.session_state[EMPLOYEE_KEY] = dict(employee)
    return st.session_state[EMPLOYEE_KEY]


def logout() -> None:
    """Забывает учётные данные и профиль текущей сессии."""
    for key in (CREDENTIALS_KEY, EMPLOYEE_KEY):
        st.session_state.pop(key, None)


def report_error(error: ApiError) -> None:
    """Единый показ безопасного сообщения об ошибке API в интерфейсе."""
    st.error(str(error))
    if error.outcome_unknown:
        st.warning("Перед повтором проверьте результат: операция могла уже сохраниться.")


@contextmanager
def api_client():
    """Авторизованный клиент сессии, закрываемый после блока использования."""
    client = get_client()
    try:
        yield client
    finally:
        client.close()


def call(fn):
    """Выполняет запрос к API; ошибка показывается в интерфейсе, вернётся None."""
    try:
        return fn()
    except ApiError as error:
        report_error(error)
        return None
