# Бизнес-логика и жизненный цикл заявки

Серверная обработка бизнес-правил сосредоточена в PostgreSQL: функции, триггеры и ограничения.
Приложение (FastAPI и Streamlit) правила не дублирует — оно передаёт данные, а отказ БД переводит
в понятный ответ API. Правило меняется в одном месте (SQL) и действует для любого клиента.
Реализация: [функции](../sql/core/functions.sql), [создание заявки](../sql/core/request_creation.sql),
[триггеры](../sql/core/triggers.sql), [схема](../sql/core/schema.sql), [права](../sql/core/roles.sql).

## Жизненный цикл заявки

```
NEW ── assign_request (диспетчер) ──► ASSIGNED ── add_repair_work (техник) ──► IN_PROGRESS
 │                                                                              │
 └── cancel_request (заявитель)                                       complete_request (техник)
                                                                          ▼
                                                                      CLOSED
```

- `NEW → ASSIGNED` — диспетчер (`can_assign`) назначает техника; записываются участники `TECHNICIAN` и `DISPATCHER`.
- `ASSIGNED → IN_PROGRESS` — назначенный техник записывает первую работу.
- `IN_PROGRESS → CLOSED` — техник фиксирует результат ремонта (требуется хотя бы одна работа).
- `NEW → CANCELLED` — заявитель отменяет заявку, пока не назначен техник.
- `CLOSED` и `CANCELLED` — терминальные статусы; изменение отклоняется.

Последовательность переходов и запрет переноса заявки на другое оборудование проверяет
триггер `fn_request_transition` ([triggers.sql](../sql/core/triggers.sql)). Обходной путь через
SQL в обход приложения получит тот же отказ, что и запрос через API.

| Переход | Операция | Кто | Что записывается |
|---|---|---|---|
| подача | `create_request` / `create_request_as` | сотрудник; за другого — диспетчер | заявка `NEW` + участник `REPORTER` |
| назначение | `assign_request` | диспетчер | участники, статус `ASSIGNED` |
| работа | `add_repair_work` | назначенный техник | строка `repair_works`, при первой работе статус `IN_PROGRESS` |
| завершение | `complete_request` | назначенный техник | `repair_results`, статус `CLOSED` |
| отмена | `cancel_request` | заявитель | статус `CANCELLED` |

Аудит и история статусов пишутся триггерами автоматически, отдельного кода в операциях нет.

## Уровни серверной логики

1. **Ограничения таблиц** ([schema.sql](../sql/core/schema.sql)) — домены значений (`CHECK`),
   внешние ключи с `RESTRICT`/`CASCADE`, уникальность и частичный уникальный индекс
   `uq_equipment_active_request`: у единицы оборудования максимум одна активная заявка
   (`NEW`, `ASSIGNED`, `IN_PROGRESS`).
2. **Бизнес-функции** ([request_creation.sql](../sql/core/request_creation.sql),
   [functions.sql](../sql/core/functions.sql)) — `SECURITY DEFINER` с фиксированным
   `search_path = public, pg_temp`. Роль приложения не имеет прав записи в таблицы заявок
   ([roles.sql](../sql/core/roles.sql)), поэтому запись возможна только через функции.
   Тело функции выполняется в транзакции вызывающего, отказ — исключение, откатывающее
   всю операцию, включая связанные таблицы.
3. **Триггеры** ([triggers.sql](../sql/core/triggers.sql)) — аудит, история статусов
   и запрет недопустимых изменений независимо от источника запроса.

## Функции жизненного цикла

| Функция | Проверяет | Пишет |
|---|---|---|
| `create_request_as(actor, reporter, …)` | автор активен; заявка за другого — только диспетчер (`can_assign`); заявитель и оборудование активны (`FOR SHARE`) | заявка + участник `REPORTER`; пустой приоритет берёт `DEFAULT` столбца (`MEDIUM`) |
| `create_request(reporter, …)` | обёртка: подача от своего имени | то же |
| `assign_request` | диспетчер активен и `can_assign`; техник активен и `can_repair`; статус ровно `NEW` после блокировки строки | участники `TECHNICIAN` и `DISPATCHER`, статус `ASSIGNED` |
| `add_repair_work` | техник назначен заявке; статус `ASSIGNED` или `IN_PROGRESS` | работа; первая работа переводит в `IN_PROGRESS` |
| `complete_request` | техник назначен заявке; статус `IN_PROGRESS`; есть ≥ 1 работа; результат ещё не зафиксирован | `repair_results`, статус `CLOSED` |
| `cancel_request` | заявитель — участник `REPORTER`; статус ровно `NEW` | статус `CANCELLED` |
| `refresh_category_summary` | — | `REFRESH MATERIALIZED VIEW mv_category_summary` |

Каждая операция блокирует строку заявки `FOR UPDATE` и повторно проверяет статус после
блокировки: два конкурентных назначения (или назначение и отмена) не могут оба пройти —
второе получает отказ. Конкурентные сценарии описаны в [transactions.md](transactions.md).

**Автор операции.** Функции устанавливают `set_config('app.employee_id', …, TRUE)` — параметр
действует до конца транзакции. Триггеры читают его через `current_actor_id()`. Вне приложения
(генераторы данных, работа администратора) автор в журналах — `NULL`.

## Триггеры и журналы

| Триггер | Таблица | Назначение |
|---|---|---|
| `tr_repair_requests_audit` | `repair_requests` | аудит INSERT/UPDATE/DELETE: автор, данные до/после (JSONB) |
| `tr_employees_audit` | `employees` | аудит сотрудников; `password_hash` в журнал не попадает |
| `tr_repair_requests_status_history` | `repair_requests` | история смен статусов (`request_status_history`) |
| `tr_repair_requests_transition` | `repair_requests` | контроль переходов, терминальные статусы, запрет смены оборудования |
| `tr_request_participants_immutable` | `request_participants` | участники неизменяемы, удаляются только вместе с заявкой |
| `tr_repair_works_guard` | `repair_works` | работу нельзя перенести на другую заявку; история закрытых и отменённых заявок неизменяема |
| `tr_repair_results_immutable` | `repair_results` | результат фиксируется однократно |

Журналы `audit_log` и `request_status_history` — служебные таблицы вне десяти предметных.
`actor_id` хранится снимком без FK: журнал не зависит от жизненного цикла справочника
сотрудников. Роль приложения читает журналы, но записи в них выполняют только триггеры:
у журнала истории статусов роль записи не выдаётся вовсе, а `INSERT` в журнал аудита
дополнительно отозван в [updates/security.sql](../sql/updates/security.sql) — триггер аудита
работает с правами владельца (`SECURITY DEFINER`), и роль приложения не может привязать
его к своей таблице. Отдельно смена пароля или отключение сотрудника отзывают
его API-сессии (`auth_sessions`, триггер `tr_employees_auth_sessions`).

## Бизнес-правила: где реализованы

| Правило | Реализация |
|---|---|
| Приоритет — `LOW/MEDIUM/HIGH`, статус — из пяти значений | `CHECK` в schema.sql |
| Одна активная заявка на единицу оборудования | частичный уникальный индекс `uq_equipment_active_request` |
| Цепочка статусов и терминальные состояния | триггер `fn_request_transition` |
| Заявка не переносится на другое оборудование | триггер `fn_request_transition` |
| Участники фиксируются при подаче и назначении | триггер `fn_participants_immutable` + функция `assign_request` |
| Работы добавляет только назначенный техник, история закрытой заявки неизменяема | `add_repair_work` + триггер `fn_work_guard` |
| Закрытие требует хотя бы одной работы, результат однократен | `complete_request` + триггер `fn_result_immutable` |
| Назначает только диспетчер, работы и закрытие — техник, отмена — заявитель в `NEW`, подача за другого — диспетчер | проверки в функциях + права роли ([roles.sql](../sql/core/roles.sql)) |
| Аудит заявок и сотрудников с автором операции | GUC `app.employee_id` + `fn_audit_row` |
| История статусов заявки | `fn_status_history` |
| Справочники защищены от удаления используемых записей | `ON DELETE RESTRICT`, удаление справочников — только диспетчеру через API |

## Вызов функций из API

| Эндпоинт | Функция БД | Права на входе |
|---|---|---|
| `POST /requests` | `create_request` | активный сотрудник |
| `POST /requests/{id}/cancel` | `cancel_request` | заявитель заявки |
| `POST /requests/{id}/assign` | `assign_request` | диспетчер |
| `POST /requests/{id}/works` | `add_repair_work` | техник заявки |
| `POST /requests/{id}/complete` | `complete_request` | техник заявки |
| `POST /imports/requests` | `create_request_as` | диспетчер |
| `POST /reports/category-summary/refresh` | `refresh_category_summary` | активный сотрудник |

Проверки прав на входе (`DispatcherWriter`, `TechnicianWriter` в [backend/auth.py](../backend/auth.py))
отфильтровывают недопустимые запросы до открытия транзакции; окончательная гарантия —
те же проверки внутри `SECURITY DEFINER`-функций. Отказ БД переводится в HTTP-коды
в [backend/db.py](../backend/db.py): нарушение уникальности — 409, ограничений — 422,
бизнес-исключение `RAISE EXCEPTION` — 409 с текстом функции.
