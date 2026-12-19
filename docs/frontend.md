# Подготовка Streamlit к FastAPI

Переход завершён: все страницы, вход и выход работают через HTTP API.
Прямой доступ фронтенда к PostgreSQL удалён (`app/db.py` больше нет), сервис
`frontend` в Compose не получает `POSTGRES_*` / `APP_DB_*` и зависит
только от `backend`. Общий код с FastAPI — `app/reports_sql.py` и
`app/request_import.py`: их импортирует backend, удалять нельзя.

## Структура

| Файл | Назначение |
|---|---|
| `app/main.py` | Вход через сессию, выбор и запуск страницы |
| `app/navigation.py` | Список страниц, названия, порядок и видимость по ролям |
| `app/ui.py` | Общие элементы интерфейса, сортировка и пагинация списков через API |
| `app/config.py` | Адрес backend и HTTP-таймауты |
| `app/api_client.py` | HTTP-запросы, ошибки, пагинация и загрузка файлов, без Streamlit/SQL |
| `app/session.py` | Учётные данные сессии, вход/выход, показ ошибок API |
| `app/pages/auth.py` | Форма входа: проверка почты и пароля через `GET /auth/me` |

## Настройки

В Compose сервис `frontend` получает `BACKEND_URL=http://backend:8000`:
это внутренний адрес контейнера, не опубликованный порт хоста.
Для запуска Streamlit вне Docker можно задать в `.env`:

```dotenv
BACKEND_URL=http://localhost:8000
BACKEND_CONNECT_TIMEOUT=3
BACKEND_READ_TIMEOUT=35
```

Без `BACKEND_URL` используется `http://localhost:$BACKEND_PORT` (по умолчанию
8000). Значение `.env` не переопределяет уже заданные переменные процесса.
В Compose адрес фиксирован внутренним именем сервиса, а таймауты можно менять
через `.env`. Таймауты — положительные числа в секундах; read timeout немного
больше 30-секундного ограничения SQL-запросов backend.

Credentials не передаются в URL или переменных конфигурации.

## HTTP-клиент

Клиент синхронный: это соответствует выполнению страниц Streamlit.
Существующий `requests` уже входит в зависимости; асинхронный цикл не требуется.

Без авторизации доступен только healthcheck:

```python
from api_client import ApiClient

with ApiClient() as api:
    status = api.get("/health")
```

Пример вызова из кода страницы, где `email` и `password` получены от пользователя:

```python
from api_client import ApiClient, ApiError, BasicCredentials

try:
    with ApiClient(credentials=BasicCredentials(email, password)) as api:
        employee = api.get("/auth/me")
        result = api.get_page(
            "/requests", params={"status": "NEW"}, page=1, page_size=20,
        )
        rows = result.items
except ApiError as error:
    # Вызывающий код страницы решает, как отобразить ошибку/запросить повторный вход.
    message = str(error)
```

Основные методы: `get`, `post(json=...)`, `put(json=...)`, `delete`,
`get_page`, `upload(path, content, filename=...)`, `download`.
`get_page` возвращает `ApiPage(items, total, page, page_size)` с `total_pages`.
GET-фильтры передаются через `params`: `None` пропускается, даты превращаются
в ISO 8601, булевы значения — в `true`/`false`. JSON-тела должны быть
JSON-совместимыми словарями. Ответ `204` преобразуется в `None`.

Клиент следует контракту API с HTTP Basic и UTF-8 паролями.
**Не кешируйте авторизованный клиент через `st.cache_resource`**: это может
смешать credentials разных пользователей. Каждая страница получает отдельный
экземпляр через `session.api_client()` и закрывает его в конце блока `with`.
Клиент сам не сохраняет пароль в Streamlit, cookie, `.env` или на диск.

## Сессия и учётные данные

Streamlit выполняет скрипт страницы заново при каждом действии пользователя,
поэтому каждый запрос к API требует учётных данных. Backend принимает HTTP Basic
и не выдаёт токенов, поэтому сессия хранит `BasicCredentials` в
`st.session_state` — только в памяти процесса Streamlit и только на время
пользовательской сессии:

- форма входа проверяет почту и пароль через `GET /auth/me` и сохраняет
  их в сессии (`session.login`);
- при каждом запуске `app/main.py` обновляет профиль по `/auth/me`:
  отключение сотрудника или смена прав действует сразу, ответ 401
  сбрасывает сессию и показывает форму входа;
- кнопка «Выйти» удаляет учётные данные из сессии (`session.logout`).

Пароль не записывается в cookie, на диск, в `.env` или в логи; cookie
streamlit-authenticator больше не используется, `.streamlit/secrets.toml`
для входа не нужен. Компромисс осознанный: без серверной сессии или токенов
на стороне API учётные данные приходится предъявлять при каждом запросе.
Если backend получит эндпоинт сессии или токенов, переключение затронет
только `app/session.py`.

## Ошибки и повторные запросы

`ApiError` содержит безопасное сообщение, `status_code` (или `None` при сетевом
сбое) и `outcome_unknown`. Он не вызывает `st.error`, `st.stop` или logout:
представление и состояние сессии остаются ответственностью страницы.
Страницы показывают ошибки через `session.report_error` (одно сообщение +
предупреждение о непроверенном результате записи) или через `session.call`,
который возвращает `None` после показа.

Редиректы не выполняются, credentials из `~/.netrc` и proxy-настройки окружения
не подхватываются. Нет автоматических повторов запросов. После таймаута записи,
5xx или некорректного успешного ответа `outcome_unknown=True`: сервер мог успеть
зафиксировать данные. Перед повтором нужно проверить результат, особенно при
создании заявки, добавлении работы или CSV-импорте.

## Проверки

```bash
python -m pip install -r requirements-dev.txt
python -m unittest discover -s tests -p 'test_frontend*.py' -v
python -m unittest discover -s tests -p test_import_page.py -v
```

Тесты клиента, сессии и страниц не используют БД или работающий API:
HTTP-вызовы подменяются подставкой (`session.get_client`). Проверяются
рендеринг страниц, пагинация, обработка ошибок API и то, что интерфейс
не обращается к PostgreSQL напрямую.
