from dataclasses import dataclass
from typing import Mapping


@dataclass(frozen=True)
class PageSpec:
    path: str
    title: str
    permission: str | None = None
    default: bool = False


PAGES = (
    PageSpec("views/home.py", "Главная", default=True),
    PageSpec("views/equipment.py", "Оборудование"),
    PageSpec("views/requests.py", "Мои заявки"),
    PageSpec("views/dispatch.py", "Диспетчерская", "can_assign"),
    PageSpec("views/import_requests.py", "Импорт заявок", "can_assign"),
    PageSpec("views/repairs.py", "Мои ремонты", "can_repair"),
    PageSpec("views/references.py", "Справочники", "can_assign"),
    PageSpec("views/reports.py", "Отчёты"),
)


def available_pages(employee: Mapping) -> list[PageSpec]:
    return [page for page in PAGES if page.permission is None or employee.get(page.permission)]
