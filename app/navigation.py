"""Описание страниц в одном месте, без Streamlit и обращения к данным."""

from dataclasses import dataclass
from typing import Mapping


@dataclass(frozen=True)
class PageSpec:
    path: str
    title: str
    permission: str | None = None
    default: bool = False


PAGES = (
    PageSpec("pages/home.py", "Главная", default=True),
    PageSpec("pages/equipment.py", "Оборудование"),
    PageSpec("pages/requests.py", "Мои заявки"),
    PageSpec("pages/dispatch.py", "Диспетчерская", "can_assign"),
    PageSpec("pages/import_requests.py", "Импорт заявок", "can_assign"),
    PageSpec("pages/repairs.py", "Мои ремонты", "can_repair"),
    PageSpec("pages/references.py", "Справочники", "can_assign"),
    PageSpec("pages/reports.py", "Отчёты"),
)


def available_pages(employee: Mapping) -> list[PageSpec]:
    return [page for page in PAGES if page.permission is None or employee.get(page.permission)]
