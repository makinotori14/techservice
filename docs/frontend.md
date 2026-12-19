# Подготовка Streamlit к FastAPI

Текущие страницы, роли, вход и cookie сохранены. **Страницы ещё не переведены
на API**: они продолжают читать и изменять PostgreSQL напрямую. HTTP-клиент
не вызывается при запуске приложения и не добавляет зависимости доступности
интерфейса от backend.

## Структура

| Файл | Назначение |
|---|---|
| `app/main.py` | Текущая авторизация, выбор и запуск страницы |
| `app/navigation.py` | Список страниц, названия, порядок и видимость по ролям |
| `app/ui.py` | Общие элементы интерфейса и выбор сортировки |
| `app/config.py` | Адрес backend и HTTP-таймауты |
| `app/api_client.py` | HTTP-запросы, ошибки, пагинация и загрузка файлов, без Streamlit/SQL |
| `app/db.py` | Временный прямой доступ к БД и SQL-пагинация текущих страниц |
| `app/auth.py` | Существующий вход через Streamlit Authenticator и БД |

`app/reports_sql.py` и `app/request_import.py` пока общие для старого интерфейса
и FastAPI; их нельзя удалять вместе с будущим удалением frontend-доступа к БД.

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

Пример для будущего обработчика входа/страницы, где `email` и `password`
получены от пользователя:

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

Клиент следует текущему контракту API с HTTP Basic и UTF-8 паролями.
**Не кешируйте авторизованный клиент через `st.cache_resource`**: это может
смешать credentials разных пользователей. Используйте отдельный экземпляр,
закрывайте его через `with` или `close()`. Клиент сам не сохраняет пароль
в Streamlit, cookie, `.env` или на диск.

## Ошибки и повторные запросы

`ApiError` содержит безопасное сообщение, `status_code` (или `None` при сетевом
сбое) и `outcome_unknown`. Он не вызывает `st.error`, `st.stop` или logout:
представление и состояние сессии остаются ответственностью страницы.

Редиректы не выполняются, credentials из `~/.netrc` и proxy-настройки окружения
не подхватываются. Нет автоматических повторов запросов. После таймаута записи,
5xx или некорректного успешного ответа `outcome_unknown=True`: сервер мог успеть
зафиксировать данные. Перед повтором нужно проверить результат, особенно при
создании заявки, добавлении работы или CSV-импорте.

## Дальнейший переход

1. Согласовать API-авторизацию и срок жизни сессии. Текущая подписанная cookie
   Streamlit не является credential FastAPI, из неё нельзя получить пароль.
   Сейчас мы не начинаем хранить пароли в `st.session_state` ради автоматического
   подключения клиента. Возможный следующий шаг — серверная сессия или токен.
2. По одной переводить страницы на методы клиента. Для API-сортировки использовать
   `ui.select_sort()` с именами полей API (`priority`, а не SQL CASE);
   `ui.list_order()` пока оставлен для старых SQL-страниц.
3. Сохранить обработку rerun: отправлять изменения только по нажатию кнопки,
   не повторять POST при перерисовке, сбрасывать выбор при изменении фильтров.
4. Когда все страницы и вход используют API, удалить прямые обращения frontend
   к БД и убрать его `POSTGRES_*` / `APP_DB_*` из Compose.

До завершения перехода доступ frontend к PostgreSQL и прежние secrets для
Streamlit Authenticator необходимы. FastAPI и его авторизация в этом этапе
не менялись.

## Проверки

```bash
python -m pip install -r requirements-dev.txt
python -m unittest discover -s tests -p 'test_frontend*.py' -v
python -m unittest discover -s tests -p test_import_page.py -v
```

Тесты клиента и конфигурации не используют БД или работающий API. Проверки страниц
через Streamlit AppTest подменяют старые запросы и проверяют, что подготовка
HTTP-клиента не изменила прежний интерфейс и не начала отправлять HTTP-запросы.
