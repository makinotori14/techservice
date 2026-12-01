# techservice

> mai db course autumn '26 cp

| № | Имя и фамилия |
|:---:|:---|
| 1 | Хан Альберт |
| 2 | Иванов Иван |
| 3 | Бурмакин Михаил |

---

## Запуск в Docker

Нужен Docker Compose. Если `.env` ещё нет:

```bash
cp .env.example .env
```

В `.env` задайте пароли; существующий файл не перезаписывайте. Затем:

```bash
docker compose up --build
```

Интерфейс: <http://localhost:8501> (порт меняется через `APP_PORT`).
PostgreSQL → `setup` создаёт схему и роль → Streamlit. Завершившийся
`setup` с кодом 0 — нормальное состояние. Повторная настройка сохраняет данные;
изменения существующей структуры требуют миграций, а не редактирования `schema.sql`.

`POSTGRES_USER` / `POSTGRES_PASSWORD` — админ.
`APP_DB_USER` / `APP_DB_PASSWORD` — приложение.
Секреты передаются через окружение, не попадают в образ. Административные
реквизиты получает только `setup`, не Streamlit. Внутри Docker адрес БД —
`postgres:5432`; `POSTGRES_HOST` и `POSTGRES_PORT` из `.env` нужны для локального
Python и внешнего подключения. Оба опубликованных порта доступны только на localhost.

## Во время разработки

Код `app/` подключён через volume: сохранение Python-файла вызывает rerun
без пересборки контейнера. SQL читается при следующем выполнении скрипта.
Скрипты настройки и SQL-схемы также подключены с компьютера, но сами не запускаются
при изменениях. Все подключения файлов в контейнеры — только для чтения.

```bash
docker compose logs -f app           # Логи интерфейса
docker compose logs setup            # Результат настройки
docker compose up -d --build app     # После изменения зависимостей / Dockerfile
```

При смене пароля приложения в `.env`:

```bash
docker compose run --rm setup
docker compose up -d --no-deps --force-recreate app
```

`POSTGRES_PASSWORD` и другие параметры инициализации PostgreSQL не меняют
уже существующую учётную запись в томе: пароль администратора меняется отдельно.

Остановка: `docker compose down`. Данные сохраняются в томе;
**не добавляйте `-v`**, если не хотите их удалить. Не используйте тот же
Compose-проект одновременно для старой и новой версии приложения: ключ `-p`
меняет имя проекта, но также создаёт отдельный том БД. При занятых портах
задайте свободные `APP_PORT` / `POSTGRES_PORT`.

## Запуск Python локально

```bash
pip install -r requirements.txt
docker compose up -d --wait postgres
python scripts/setup_db.py
streamlit run app/main.py
```

Решения и требования: [docs/README.md](docs/README.md).
