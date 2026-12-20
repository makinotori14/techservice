# Отчёты Q1–Q8, VIEW и MATERIALIZED VIEW

Аналитический слой: два `VIEW`, материализованное представление и восемь запросов чек-листа
(Q1–Q8). SQL-тексты хранятся отдельными файлами в `sql/reports/` с параметрами `%(name)s`
и загружаются [backend/reports_sql.py](../backend/reports_sql.py) — SQL отделён от Python-кода.
Все запросы выполняются только через эндпоинты `/reports/*` с SQL-пагинацией
(`count(*)` + `LIMIT/OFFSET` в [backend/db.py](../backend/db.py)); страница «Отчёты»
([app/views/reports.py](../app/views/reports.py)) показывает их с подписями Q1–Q8.

## Представления ([analytics.sql](../sql/core/analytics.sql))

- **`v_request_card`** — карточка заявки: оборудование, место установки, участники
  (`REPORTER`, `DISPATCHER`, `TECHNICIAN`) и результат. JOIN справочников, LEFT JOIN
  участников и результата сохраняет неназначенные заявки и заявки без результата.
  Считает `close_hours` — длительность закрытия в часах.
- **`v_request_workload`** — трудозатраты по заявкам: число работ, суммарные минуты,
  время первой и последней работы; заявки без работ входят с нулями.
- **`mv_category_summary`** — снимок сводки по категориям: заявки по статусам,
  неудачные ремонты, средние трудозатраты и среднее время закрытия. Уникальный индекс
  `uq_mv_category_summary` разрешает `REFRESH CONCURRENTLY` и ускоряет чтение.

Снимок обновляет функция `refresh_category_summary()` (`SECURITY DEFINER`): владелец
представления — администратор БД, поэтому роль приложения обновляет сводку только через
эту функцию. Время обновления видно в колонке `refreshed_at` — `now()` переоценивается
при каждом `REFRESH`.

## Восемь запросов чек-листа

| № | Отчёт | SQL-файл | Эндпоинт | Техника |
|---|---|---|---|---|
| Q1 | Карточки заявок с фильтрами | [request_card.sql](../sql/reports/request_card.sql) | `GET /reports/request-cards` | `VIEW v_request_card`, JOIN, фильтры/сортировка/пагинация на backend |
| Q2 | Заявки сотрудника по роли | [employee_requests.sql](../sql/reports/employee_requests.sql) | `GET /reports/employee-requests` | `LEFT JOIN` внутри VIEW, роль `REPORTER`/`TECHNICIAN` |
| Q3 | Категории выше порога за период | [category_over_threshold.sql](../sql/reports/category_over_threshold.sql) | `GET /reports/categories` | `LEFT JOIN`, `GROUP BY/HAVING`; условие периода в `ON` сохраняет нулевые группы |
| Q4 | Оборудование с/без активной заявки | [equipment_with_active_request.sql](../sql/reports/equipment_with_active_request.sql), [equipment_without_active_request.sql](../sql/reports/equipment_without_active_request.sql) | `GET /reports/equipment?has_active_request=` | `EXISTS` / `NOT EXISTS` |
| Q5 | Трудозатраты по заявкам за период | [workload_period.sql](../sql/reports/workload_period.sql) | `GET /reports/workload` | `VIEW v_request_workload`, `SUM`/`COUNT`, доля периода скалярным подзапросом |
| Q6 | Загрузка и рейтинг техников | [technician_rating.sql](../sql/reports/technician_rating.sql) | `GET /reports/technicians` | CTE, агрегаты, `RANK` и `DENSE_RANK` |
| Q7 | Движение заявок по месяцам | [monthly_flow.sql](../sql/reports/monthly_flow.sql) | `GET /reports/monthly` | комплексный: CTE, `generate_series`, `LAG`, накопленный `SUM OVER` |
| Q8 | Сроки закрытых заявок | [closed_duration.sql](../sql/reports/closed_duration.sql) | `GET /reports/closed-durations` | комплексный: CTE, `percentile_cont` (медиана), доля в срок, `ROLLUP` (строка «ИТОГО») |

Сводка по категориям — [category_summary.sql](../sql/reports/category_summary.sql):
`GET /reports/category-summary` читает снимок, `POST /reports/category-summary/refresh`
вызывает `refresh_category_summary()` (на странице — кнопка «Обновить сводку»).

## Покрытие требований ТЗ

- **JOIN и LEFT JOIN** — Q1, Q2, Q5 (через VIEW).
- **Агрегаты, GROUP BY/HAVING** — Q3, Q6, сводка MV.
- **Подзапросы** — Q5 (доля от трудозатрат периода).
- **EXISTS / NOT EXISTS** — Q4 (оба направления).
- **CTE** — Q6, Q7, Q8.
- **Оконные функции** — Q6 (`RANK`, `DENSE_RANK`), Q7 (`LAG`, накопленный `SUM OVER`).
- **Два комплексных отчёта** — Q7 и Q8.
- **≥ 2 VIEW и MV с обновлением** — `v_request_card`, `v_request_workload`,
  `mv_category_summary` + `refresh_category_summary()`.

## Параметры и особенности

- Период включителен: `created_at >= date_from` и `created_at < date_to + 1`.
- Все параметры передаются как `%(name)s` — конкатенации пользовательских значений нет.
- Q7: начальный остаток включает заявки, созданные до начала периода; закрытия берутся
  из `repair_results`, отмены — из истории статусов. Для старых отменённых заявок без
  даты отмены остаток неизвестен: соответствующие ячейки пустые (`NULL`), накопитель
  `unknown_cancellations` показывает их число, страница выводит предупреждение.
- Q8: строка «ИТОГО» формируется `ROLLUP` и сортируется последней; целевой срок
  (`sla_hours`) задаётся параметром отчёта.
- Пагинация общая для всех отчётов: сначала `count(*)` источника, затем страница строк;
  сортировка — только по валидированным полям из [backend/schemas.py](../backend/schemas.py).

Контрольные расчёты Q3, Q6 и Q8 на заранее рассчитанных результатах —
[test_reports_control.py](../tests/test_reports_control.py); порог Q3 проверяется
строгим `HAVING`, нулевые группы и границы периода, совпадение рангов и поведение
`ROLLUP` на пустом периоде. Условия запуска — в [README](../README.md).
