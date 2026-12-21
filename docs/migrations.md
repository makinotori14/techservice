# Миграции существующей БД

`scripts/setup_db.py` предназначен для первоначальной установки в пустой БД. Он создаёт схему, функции, триггеры и роль приложения и применяет `roles.sql` и `security.sql` одной транзакцией. Создаваемая схема уже включает актуальный приоритет и индексы. [Порядок установки](../scripts/setup_db.py)

На существующей БД сначала выясните, какие объекты уже установлены, и проверьте миграцию на копии с данными. Выполняйте от владельца объектов (для изменения настроек роли нужен администратор с соответствующими полномочиями), по одному файлу в транзакции с остановкой на первой ошибке. Между тремя адресными миграциями нет обязательной зависимости. При проверке повторного применения используйте тот же порядок.

| Миграция | Предпосылки и действие | Проверка, сохранение данных и повтор |
|---|---|---|
| [`request_priority_default.sql`](../sql/updates/request_priority_default.sql) | Требуется существующая `public.create_request(bigint,bigint,bigint,text,varchar)`. На схеме с `create_request_as` восстанавливает делегирование общей функции и её `FOR SHARE`. Для схемы до импорта без этой функции сохраняет самостоятельную реализацию. | `CREATE OR REPLACE` сохраняет OID, владельца и ACL. Тест сравнивает строки, `SECURITY DEFINER` и `search_path` после двух запусков. При тестовом `DEFAULT LOW` пропуск и `NULL` дают `LOW`, явное значение сохраняется. На современной схеме проверяются блокировки заявителя и оборудования. |
| [`analytics_indexes.sql`](../sql/updates/analytics_indexes.sql) | Нужны `repair_requests`, `repair_works`, `request_participants` и соответствующие поля. Создаёт индексы очереди активных заявок, работ по заявке и участия по сотруднику. Обычный `CREATE INDEX` может ждать блокировок и задерживать запись. | Сверьте определения в `pg_indexes`, количество строк и результаты запросов. Меняются только индексы. `IF NOT EXISTS` допускает повтор, но не заменяет одноимённый индекс с другим определением. |
| [`security.sql`](../sql/updates/security.sql) | Требуются установленная схема с `fn_audit_row()`, `audit_log` и его последовательностью, `employees`, `equipment` и существующая выделенная роль приложения. После выдачи штатных прав укрепляет аудит и ограничивает логирование для роли в выбранной базе. | Проверьте владельца, `SECURITY DEFINER` и `search_path` аудита, прямую запись и эффективные ACL. После переподключения приложения проверьте `SHOW log_error_verbosity` (`terse`), `SHOW log_parameter_max_length` и `SHOW log_parameter_max_length_on_error` (оба `0`). Строки не меняются. Повтор `ALTER` и `REVOKE` приводит к тем же настройкам. |

Для первых двух файлов из корня проекта в Bash. Укажите файл, который нужен схеме.

```bash
migration=sql/updates/request_priority_default.sql
docker compose exec -T postgres sh -c 'psql -X -v ON_ERROR_STOP=1 -1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SET LOCAL search_path TO public, pg_catalog" -f -' < "$migration"

migration=sql/updates/analytics_indexes.sql
docker compose exec -T postgres sh -c 'psql -X -v ON_ERROR_STOP=1 -1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SET LOCAL search_path TO public, pg_catalog" -f -' < "$migration"
```

`security.sql` — шаблон psycopg. `{app_role}` берётся из `APP_DB_USER`, `{database}` — имя фактической БД текущего подключения. Это SQL-идентификаторы. Экранируйте их через `psycopg.sql.Identifier` так же, как при чистой установке. Передайте шаблон обработчику, поскольку прямой `psql -f` не подставляет фигурные скобки.

```bash
docker compose run --rm -T setup python - <<'PY'
import os
from psycopg import sql
from scripts.db import ROOT, admin_connection

role = os.environ["APP_DB_USER"]
with admin_connection() as conn:
    if role == conn.info.user:
        raise ValueError("APP_DB_USER должен отличаться от владельца схемы")
    if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone():
        raise ValueError("Роль APP_DB_USER отсутствует")
    template = (ROOT / "sql/updates/security.sql").read_text(encoding="utf-8")
    conn.execute(sql.SQL(template).format(
        database=sql.Identifier(conn.info.dbname),
        app_role=sql.Identifier(role),
    ))
PY
```

В ошибочной транзакции изменения файла откатываются. Для контрольных проверок на отдельной подготовленной БД используйте [тесты миграций](../tests/test_migration.py), [регрессии приоритета](../tests/test_regressions.py) и [тесты прав](../tests/test_privileges.py).

## Переход старой БД на FastAPI

Поддерживается БД, штатно подготовленная в версии `c3d2d76` на PostgreSQL 18, с уже существующей ролью `APP_DB_USER` и настройками `security.sql`. Модель, бизнес-функции, триггеры и представления этой версии совместимы с текущими. Для более ранних схем и схем с ручными изменениями сначала нужна отдельная проверка совместимости.

Сделайте резервную копию и остановите приложение. С текущим кодом оставьте прежние параметры подключения к БД и имя её роли приложения. Запустите команду от имени администратора.

```bash
docker compose run --rm --build setup python -m scripts.update_auth_sessions
```

[Скрипт](../scripts/update_auth_sessions.py) использует `admin_connection` и проверяет, что роль приложения существует, имеет `LOGIN`, отличается от администратора подключения и не является суперпользователем. [Штатный SQL](../sql/core/auth_sessions.sql) создаёт таблицу сессий, индекс срока действия, функцию и триггер отзыва сессий. Затем [roles.sql](../sql/core/roles.sql) применяет стандартные права, включая `SELECT`, `INSERT` и `DELETE` на `auth_sessions` для роли приложения. Оба файла выполняются в одной транзакции. Ошибка на этапе прав откатывает и создание объектов.

Повтор команды допустим. `IF NOT EXISTS` сохраняет таблицу и индекс, `CREATE OR REPLACE` обновляет функцию и триггер, `GRANT` и `REVOKE` приводят права к штатному виду. Записи предметных таблиц и действующие API-сессии сохраняются. Миграция предполагает, что уже существующие одноимённые объекты имеют штатную структуру. Учётные записи сотрудников сохраняются, после перехода требуется войти через FastAPI.

### Демонстрация миграции

1. В отдельном пустом Compose-проекте с собственным томом, ролями, секретами и свободными портами загрузите историческую схему и демоданные. Команды ниже рассчитаны на Bash и выполняются из корня текущего проекта.

   ```bash
   legacy=$(mktemp -d)
   git archive c3d2d76 scripts/setup_db.py scripts/demo.py sql | tar -xf - -C "$legacy"
   docker compose run --rm --build -v "$legacy:/legacy:ro" setup python /legacy/scripts/setup_db.py
   docker compose run --rm -v "$legacy:/legacy:ro" setup python /legacy/scripts/demo.py
   ```

2. Проверьте количество заявок и состояние объектов до миграции.

   ```bash
   docker compose exec -T postgres sh -c 'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'SQL'
   SELECT count(*) AS requests, min(request_id), max(request_id) FROM public.repair_requests;
   SELECT to_regclass('public.auth_sessions'),
          to_regclass('public.idx_auth_sessions_expires_at'),
          to_regprocedure('public.invalidate_auth_sessions()');
   SELECT tgname FROM pg_trigger
   WHERE tgrelid = 'public.employees'::regclass AND tgname = 'tr_employees_auth_sessions';
   SQL
   ```

3. Выполните `python -m scripts.update_auth_sessions` через команду Compose выше дважды. Повторите SQL-проверку. Количество и диапазон номеров заявок должны совпасть, объекты сессий должны появиться.
4. Запустите текущий backend через `docker compose up -d --build backend`. В Swagger войдите существующим демосотрудником через `POST /auth/login`, вызовите `GET /auth/me` с полученным Bearer-токеном и выйдите через `POST /auth/logout`. Повторный `GET /auth/me` с тем же токеном должен дать `401`.
5. Для демонстрации отката на подготовленной тестовой БД запустите `python -m unittest discover -s tests -p test_migration.py -k auth_sessions -v` с обеими тестовыми строками подключения. Тест вызывает ошибку в шаблоне прав после DDL и проверяет, что новые объекты исчезли, а прежняя заявка сохранилась.
