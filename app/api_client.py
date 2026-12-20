import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Mapping
from urllib.parse import urlsplit

import requests

if __package__:
    from .config import ApiSettings, api_settings
else:
    from config import ApiSettings, api_settings


class ApiError(Exception):
    def __init__(self, message, *, status_code=None, outcome_unknown=False):
        super().__init__(message)
        self.status_code = status_code
        # После сбоя записи сервер мог успеть сделать commit. Не повторять автоматически.
        self.outcome_unknown = outcome_unknown


@dataclass(frozen=True)
class BearerCredentials:
    token: str = field(repr=False)

    def __post_init__(self):
        if not re.fullmatch(r"[0-9a-f]{64}", self.token):
            raise ValueError("Некорректный токен API-сессии.")


@dataclass(frozen=True)
class ApiPage:
    items: list[dict[str, Any]]
    total: int
    page: int
    page_size: int

    @classmethod
    def from_payload(cls, payload):
        if not isinstance(payload, dict):
            raise ApiError("Backend вернул некорректную страницу списка.")
        items = payload.get("items")
        numbers = [payload.get(key) for key in ("total", "page", "page_size")]
        if (
            not isinstance(items, list) or not all(isinstance(item, dict) for item in items)
            or not all(type(value) is int for value in numbers)
            or numbers[0] < 0 or numbers[1] < 1 or not 1 <= numbers[2] <= 100
            or len(items) > numbers[2]
        ):
            raise ApiError("Backend вернул некорректную страницу списка.")
        return cls(items, *numbers)

    @property
    def total_pages(self):
        return max(1, (self.total + self.page_size - 1) // self.page_size)


def _query_value(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, date):
        return value.isoformat()
    return value


def _error_message(status, payload):
    # Не показываем HTML прокси, request body и технический текст requests.
    defaults = {
        401: "Войдите в API заново: учётные данные недействительны.",
        403: "Недостаточно прав для этой операции.",
        404: "Запись не найдена или недоступна.",
        409: "Данные уже изменены или операция недоступна в текущем состоянии.",
        413: "Размер файла превышает допустимый.",
        422: "Проверьте введённые данные.",
        503: "Backend или база данных временно недоступны.",
    }
    if 300 <= status < 400:
        return "Backend вернул перенаправление. Проверьте BACKEND_URL."
    # Не раскрываем необработанные исключения сервера при 5xx.
    if status >= 500:
        return defaults.get(status, "Backend не смог выполнить запрос.")
    detail = payload.get("detail") if isinstance(payload, dict) else None
    if isinstance(detail, str) and detail:
        return detail
    if isinstance(detail, list):
        messages = []
        for error in detail:
            if isinstance(error, dict) and isinstance(error.get("msg"), str):
                messages.append(error["msg"])
        if messages:
            return " ".join(dict.fromkeys(messages))
    return defaults.get(status, "Не удалось выполнить запрос к backend.")


class ApiClient:
    def __init__(self, settings: ApiSettings | None = None, credentials: BearerCredentials | None = None):
        self.settings = settings if settings is not None else api_settings()
        self._session = requests.Session()
        # Не используем случайные credentials из ~/.netrc или HTTP_PROXY окружения.
        self._session.trust_env = False
        self._session.headers["Accept"] = "application/json"
        if credentials is not None:
            self._session.headers["Authorization"] = "Bearer " + credentials.token

    def close(self):
        self._session.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _url(self, path):
        url = urlsplit(path)
        if (
            not path.startswith("/") or path.startswith("//") or "\\" in path
            or url.scheme or url.netloc or url.query or url.fragment
            or any(part in {".", ".."} for part in path.split("/"))
        ):
            raise ValueError("Нужен путь API вида /requests; фильтры передаются через params.")
        return self.settings.base_url + path

    def _request(self, method, path, *, params=None, json=None, files=None, binary=False):
        write = method not in {"GET", "HEAD", "OPTIONS"}
        url = self._url(path)
        query = {key: _query_value(value) for key, value in (params or {}).items() if value is not None}
        try:
            response = self._session.request(
                method, url, params=query, json=json, files=files,
                timeout=self.settings.timeout, allow_redirects=False,
            )
        except requests.RequestException:
            raise ApiError("Не удалось отправить запрос к backend.", outcome_unknown=write) from None
        with response:
            if response.status_code == 204:
                return None
            success = 200 <= response.status_code < 300
            if binary and success:
                return response.content
            try:
                payload = response.json()
            except ValueError:
                if success:
                    raise ApiError("Backend вернул некорректный JSON.", outcome_unknown=write) from None
                payload = None
            if not success:
                raise ApiError(
                    _error_message(response.status_code, payload), status_code=response.status_code,
                    outcome_unknown=write and response.status_code >= 500,
                )
            return payload

    def get(self, path, *, params: Mapping | None = None):
        return self._request("GET", path, params=params)

    def post(self, path, *, json=None):
        return self._request("POST", path, json=json)

    def put(self, path, *, json=None):
        return self._request("PUT", path, json=json)

    def delete(self, path):
        return self._request("DELETE", path)

    def get_page(self, path, *, params=None, page=1, page_size=20) -> ApiPage:
        if type(page) is not int or not 1 <= page <= 1_000_000 or type(page_size) is not int or not 1 <= page_size <= 100:
            raise ValueError("Номер страницы — от 1 до 1000000, размер — от 1 до 100.")
        if params and {"page", "page_size"}.intersection(params):
            raise ValueError("Пагинация передаётся отдельными аргументами page и page_size.")
        payload = self.get(path, params=dict(params or {}, page=page, page_size=page_size))
        return ApiPage.from_payload(payload)

    def upload(self, path, content: bytes, *, filename="requests.csv", params=None):
        return self._request("POST", path, params=params, files={"file": (filename, content, "text/csv")})

    def download(self, path) -> bytes:
        return self._request("GET", path, binary=True)
