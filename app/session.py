"""Streamlit Authenticator хранит cookie; личность и права проверяет HTTP API."""

import streamlit as st
import streamlit_authenticator as stauth
import jwt
from contextlib import contextmanager

if __package__:
    from .api_client import ApiClient, ApiError, BearerCredentials
else:
    from api_client import ApiClient, ApiError, BearerCredentials

CREDENTIALS_KEY = "api_credentials"
EMPLOYEE_KEY = "employee"
AUTH_KEY = "_authenticator"
COOKIE_NAME = "techservice_api_auth"
PENDING_KEY = "auth_cookie_pending"


def init_authenticator():
    """Новый объект на каждый rerun, только для текущей пользовательской сессии."""
    try:
        key = st.secrets["auth"]["cookie_key"]
    except (KeyError, FileNotFoundError):
        raise ApiError("Задайте [auth].cookie_key в .streamlit/secrets.toml.", status_code=503) from None
    if not isinstance(key, str) or len(key.encode("utf-8")) < 32:
        raise ApiError("Для cookie_key нужен случайный секрет длиной не менее 32 байт.", status_code=503)
    auth = stauth.Authenticate(
        {"usernames": {}}, cookie_name=COOKIE_NAME, cookie_key=key,
        cookie_expiry_days=1, auto_hash=False,
    )
    st.session_state[AUTH_KEY] = auth
    return auth


def get_authenticator():
    auth = st.session_state.get(AUTH_KEY)
    return auth if auth is not None else init_authenticator()


def _accept(auth, credentials, employee):
    # В стандартном поле username cookie лежит НЕ почта, а непрозрачный токен.
    # Библиотека управляет cookie/состоянием, но доступ разрешается только после /auth/me.
    users = auth.authentication_controller.authentication_model.credentials["usernames"]
    users.clear()
    users[credentials.token] = {"name": employee["full_name"], "email": employee["email"]}
    auth.authentication_controller.login(token={"username": credentials.token})
    st.session_state["logout"] = False
    st.session_state[CREDENTIALS_KEY] = credentials
    st.session_state[EMPLOYEE_KEY] = dict(employee)


def restore(auth):
    """Cookie сама по себе не даёт прав: токен всегда проверяется backend."""
    credentials = st.session_state.get(CREDENTIALS_KEY)
    if isinstance(credentials, BearerCredentials):
        _accept(auth, credentials, refresh_employee())
        return
    st.session_state.pop(CREDENTIALS_KEY, None)  # Не сохраняем старый Basic-пароль.
    st.session_state.pop(EMPLOYEE_KEY, None)
    if st.session_state.get("logout"):
        return
    try:
        cookie = auth.cookie_controller.get_cookie()
        if not cookie:
            return
        credentials = BearerCredentials(cookie["username"])
    except (jwt.PyJWTError, KeyError, TypeError, ValueError):
        auth.cookie_controller.delete_cookie()
        return
    with ApiClient(credentials=credentials) as api:
        employee = api.get("/auth/me")
    _accept(auth, credentials, employee)


def get_client() -> ApiClient:
    """Клиент с учётными данными текущего пользователя; новый объект на вызов."""
    credentials = st.session_state.get(CREDENTIALS_KEY)
    if not isinstance(credentials, BearerCredentials):
        raise ApiError("Требуется вход в систему.", status_code=401)
    return ApiClient(credentials=credentials)


def login(email: str, password: str) -> None:
    """Пароль используется только для /auth/login и не сохраняется в состоянии."""
    auth = get_authenticator()
    with ApiClient() as api:
        result = api.post("/auth/login", json={"email": email, "password": password})
    _accept(auth, BearerCredentials(result["access_token"]), result["employee"])
    st.session_state.pop("set", None)
    st.session_state[PENDING_KEY] = True


def finish_cookie_login():
    """Не убираем iframe записи cookie до подтверждения от браузера."""
    if st.session_state.get("set"):
        st.session_state[PENDING_KEY] = False
        st.rerun()
    get_authenticator().cookie_controller.set_cookie()
    st.info("Сохраняем вход…")


def refresh_employee() -> dict:
    """Обновляет профиль по /auth/me; 401 означает недействительный вход."""
    with get_client() as api:
        employee = api.get("/auth/me")
    st.session_state[EMPLOYEE_KEY] = dict(employee)
    return st.session_state[EMPLOYEE_KEY]


def forget(auth):
    """Удаляет локальный вход, например при истёкшем/отозванном токене."""
    if st.session_state.get("authentication_status"):
        auth.logout(location="unrendered")
    else:
        auth.cookie_controller.delete_cookie()
    auth.authentication_controller.authentication_model.credentials["usernames"].clear()
    auth.cookie_controller.cookie_model.token = None
    st.session_state.clear()
    st.session_state[AUTH_KEY] = auth
    st.session_state["logout"] = True


def logout(_event=None) -> None:
    """Callback кнопки библиотеки: отзывает токен API и очищает данные пользователя."""
    try:
        with get_client() as api:
            api.post("/auth/logout")
    except ApiError as error:
        if error.status_code != 401:
            st.session_state["logout_warning"] = "Серверный выход не подтверждён: токен может действовать до истечения суток."
    finally:
        warning = st.session_state.get("logout_warning")
        st.session_state.clear()
        st.session_state["logout"] = True
        if warning:
            st.session_state["logout_warning"] = warning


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
