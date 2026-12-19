"""Настройки HTTP-клиента. Не зависят от Streamlit и не открывают соединения."""

from dataclasses import dataclass
import math
import os
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv


@dataclass(frozen=True)
class ApiSettings:
    base_url: str = "http://localhost:8000"
    connect_timeout: float = 3.0
    read_timeout: float = 35.0

    def __post_init__(self):
        try:
            url = urlsplit(self.base_url)
            valid = (
                url.scheme in {"http", "https"} and url.hostname and url.port != 0
                and url.username is None and url.password is None and not url.query and not url.fragment
                and not any(char.isspace() for char in self.base_url)
                and "\\" not in self.base_url
            )
        except ValueError:
            valid = False
        if not valid:
            raise ValueError("BACKEND_URL должен быть HTTP(S)-адресом без credentials, query и fragment.")
        for value in (self.connect_timeout, self.read_timeout):
            if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) or value <= 0:
                raise ValueError("Таймауты backend должны быть положительными конечными числами.")
        object.__setattr__(self, "base_url", self.base_url.rstrip("/"))

    @property
    def timeout(self):
        return self.connect_timeout, self.read_timeout


def api_settings() -> ApiSettings:
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    try:
        connect_timeout = float(os.getenv("BACKEND_CONNECT_TIMEOUT", "3"))
        read_timeout = float(os.getenv("BACKEND_READ_TIMEOUT", "35"))
    except ValueError:
        raise ValueError("Таймауты backend должны быть числами.") from None
    return ApiSettings(
        base_url=os.getenv("BACKEND_URL", f"http://localhost:{os.getenv('BACKEND_PORT', '8000')}"),
        connect_timeout=connect_timeout, read_timeout=read_timeout,
    )
