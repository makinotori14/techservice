# techservice

Курсовой проект по базам данных: учёт заявок на ремонт оборудования.
Сотрудник создаёт заявку, диспетчер назначает техника, техник записывает работы и завершает ремонт.
Стек: Streamlit → FastAPI → psycopg → PostgreSQL 18.

Команда: Хан Альберт, Иванов Иван, Бурмакин Михаил.

## Запуск

Нужен Docker Compose. Если `.env` ещё нет:

```bash
cp .env.example .env
```

Задайте в `.env` пароли. `APP_DB_USER` — новая ограниченная роль, отличная от `POSTGRES_USER`.
Создайте `.streamlit/secrets.toml` по образцу `.streamlit/secrets.example.toml`.
Для `[auth].cookie_key` сгенерируйте ключ:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

Существующие `.env` и `secrets.toml` не перезаписывайте; ключ cookie сохраняйте между запусками.

Только для новой БД, один раз:

```bash
docker compose run --rm --build setup
docker compose run --rm setup python scripts/gen_data.py --mode demo
```

Обычный запуск и пересборка после изменений:

```bash
docker compose up --build
```

- Интерфейс: <http://localhost:8501>.
- API и документация Swagger: <http://localhost:8000/docs>.
- OpenAPI: <http://localhost:8000/openapi.json>.

Остановка — `docker compose down`. Не добавляйте `-v`: он удалит данные PostgreSQL.
Повторять первоначальную настройку существующей БД не нужно.
Для существующей БД версии `c3d2d76` используйте [миграцию API-сессий](docs/migrations.md#переход-старой-бд-на-fastapi).

## Демонстрация

Демо создаёт 1 000 заявок, 200 единиц оборудования и 60 сотрудников.
Пароль всех демо-сотрудников — `demo123` (только для локальной демонстрации).

| Роль | Почта |
|---|---|
| Сотрудник | `employee16@demo.example` |
| Диспетчер | `employee1@demo.example` |
| Техник | `employee6@demo.example` |

1. Создайте заявку сотрудником.
2. Назначьте на неё техника из учётной записи диспетчера.
3. Войдите назначенным техником, добавьте работу и завершите ремонт.
4. Проверьте результат сотрудником и откройте отчёты.

[Сценарий проверки интерфейса и CRUD](docs/crud_demo.md) связывает действия в Streamlit с API и SQL.

CSV-импорт доступен диспетчеру: скачайте шаблон на странице импорта, заполните и загрузите его.
Формат — UTF-8, разделитель `;`, до 5 МБ и 10 000 строк. Перед повтором импорта после сбоя проверьте, не сохранились ли заявки.

## Проверки и замеры

Для запуска Python-команд на хосте установите зависимости:

```bash
python -m pip install -r requirements.txt
```

Полный набор тестов требует отдельной подготовленной БД с пустыми основными таблицами и сегментом `test` в имени.
Для изоляции используйте отдельное имя Compose-проекта, собственный том и свободные порты. Подготовьте схему командой `docker compose run --rm --build setup` в этом проекте и запускайте тесты до загрузки демоданных.
Укажите `TEST_DATABASE_URL` для ограниченной роли приложения и `TEST_DATABASE_ADMIN_URL` для администратора той же БД. Используйте её фактический порт. Пароли задавайте локально или через `pgpass`.

```bash
export TEST_DATABASE_URL='postgresql://test_app@127.0.0.1:5432/techservice_test'
export TEST_DATABASE_ADMIN_URL='postgresql://test_admin@127.0.0.1:5432/techservice_test'
python -m unittest discover -s tests -v
```

Для полного `unittest discover` нужны обе переменные. При отсутствии `TEST_DATABASE_URL` проверки интеграции и прав завершаются ошибками настройки, а часть тестов с явным условием пропуска помечается как `skipped`. Рабочую БД для тестов не используйте.
[Проверка транзакций](docs/transactions.md) демонстрирует успех, откат и конкурентное назначение.

Большой набор и замеры — только на отдельной подготовленной БД, задав её подключение через `POSTGRES_*` и `APP_DB_*`:

```bash
python scripts/gen_data.py --mode benchmark --requests 100000
python scripts/measure_indexes.py --output ../techservice-index-measurements-local.md
```

[Миграции существующей БД](docs/migrations.md) описывают предпосылки, запуск, проверку и границы поддержки старых схем.

## Материалы по ТЗ

- [Оригинальное ТЗ](docs/task.pdf) и [краткие требования](docs/cp_constraints.md).
- [ER-диаграмма](docs/er.svg) ([исходник](docs/er.mmd)), [функциональные зависимости и обоснование модели](docs/data_model_explanation.md).
- [Бизнес-логика и жизненный цикл заявки](docs/business_logic.md): функции, триггеры, аудит.
- [Роли и безопасность PostgreSQL](docs/postgresql_security.md) — права приложения, аудит и граница API.
- [Отчёты Q1–Q8, VIEW и MATERIALIZED VIEW](docs/reports.md).
- [Транзакции и конкурентный доступ](docs/transactions.md).
- [Планы и результаты оптимизации](docs/index_measurements.md).
