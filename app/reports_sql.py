"""SQL-запросы отчётов Q1–Q8.

Только константы с параметризованными запросами, без зависимостей и побочных
эффектов: модуль общий для backend (backend/reports.py) и автотестов,
которые могут выполнять те же запросы напрямую. Все параметры именованные
(%(...)s), выполнение через psycopg.

Нумерация Q1-Q8 соответствует чек-листу в docs/check_list.md.
"""

# Q1: карточки заявок через VIEW v_request_card: JOIN оборудования, места
# установки, участников и результата. Фильтры, сортировка и SQL-пагинация
# накладываются backend.db.paginate поверх этого набора
REQUEST_CARD = """
    SELECT request_id, status, priority, inventory_number, model_name,
           equipment_type, building, room_number, category, reporter,
           dispatcher, technician, created_at, outcome, conclusion, close_hours
    FROM v_request_card
    WHERE (%(status)s::text IS NULL OR status = %(status)s)
      AND (%(priority)s::text IS NULL OR priority = %(priority)s)
      AND strpos(lower(inventory_number), lower(%(inventory)s)) > 0
"""

# Q2: заявки сотрудника в роли заявителя или техника, включая неназначенные
# заявки и заявки без результата - LEFT JOIN внутри v_request_card
EMPLOYEE_REQUESTS = """
    SELECT request_id, status, priority, inventory_number, model_name,
           building, room_number, category, reporter, technician,
           created_at, outcome, conclusion
    FROM v_request_card
    WHERE (%(role)s = 'REPORTER' AND reporter_id = %(employee_id)s)
       OR (%(role)s = 'TECHNICIAN' AND technician_id = %(employee_id)s)
    ORDER BY created_at DESC, request_id DESC
"""

# Q3: категории неисправностей с числом заявок за период выше порога -
# COUNT, GROUP BY, HAVING; условие периода в ON сохраняет нулевые группы
CATEGORY_OVER_THRESHOLD = """
    SELECT c.name AS category, count(r.request_id) AS requests_cnt
    FROM fault_categories c
    LEFT JOIN repair_requests r
        ON r.fault_category_id = c.fault_category_id
       AND r.created_at >= %(date_from)s::date
       AND r.created_at < %(date_to)s::date + 1
    GROUP BY c.fault_category_id, c.name
    HAVING count(r.request_id) > %(threshold)s
    ORDER BY requests_cnt DESC, c.name
"""

# Q4: действующее оборудование с активной заявкой или без неё
_EQUIPMENT_BY_ACTIVE_REQUEST = """
    SELECT e.inventory_number, e.model_name, t.name AS equipment_type,
           rm.building, rm.room_number
    FROM equipment e
    JOIN equipment_types t ON t.equipment_type_id = e.equipment_type_id
    JOIN rooms rm ON rm.room_id = e.room_id
    WHERE e.is_active
      AND {existence_check} (
          SELECT 1 FROM repair_requests r
          WHERE r.equipment_id = e.equipment_id
            AND r.status IN ('NEW', 'ASSIGNED', 'IN_PROGRESS')
      )
      AND (strpos(lower(e.inventory_number), lower(%(search)s)) > 0
           OR strpos(lower(e.model_name), lower(%(search)s)) > 0)
    ORDER BY e.inventory_number, e.equipment_id
    LIMIT %(limit)s
"""
EQUIPMENT_WITHOUT_ACTIVE_REQUEST = _EQUIPMENT_BY_ACTIVE_REQUEST.format(existence_check="NOT EXISTS")
EQUIPMENT_WITH_ACTIVE_REQUEST = _EQUIPMENT_BY_ACTIVE_REQUEST.format(existence_check="EXISTS")

# Q5: работы и затраченное время по заявкам за период - данные
# VIEW v_request_workload, доля от трудозатрат периода через подзапрос
WORKLOAD_PERIOD = """
    SELECT request_id, status, priority, category, technician,
           works_count, total_minutes, first_work_at, last_work_at,
           round(total_minutes * 100.0
                 / NULLIF((SELECT sum(v2.total_minutes)
                           FROM v_request_workload v2
                           WHERE v2.created_at >= %(date_from)s::date
                             AND v2.created_at < %(date_to)s::date + 1), 0), 1) AS share_percent
    FROM v_request_workload
    WHERE created_at >= %(date_from)s::date
      AND created_at < %(date_to)s::date + 1
    ORDER BY total_minutes DESC, request_id
"""

# Q6: загрузка и рейтинг техников за период - CTE, агрегаты, RANK и DENSE_RANK
TECHNICIAN_RATING = """
    WITH tech_load AS (
        SELECT e.employee_id, e.full_name,
               count(*) AS assigned_cnt,
               count(*) FILTER (WHERE r.status = 'CLOSED') AS closed_cnt,
               count(*) FILTER (WHERE r.status IN ('NEW', 'ASSIGNED', 'IN_PROGRESS')) AS active_cnt,
               COALESCE(sum(ws.total_minutes), 0) AS work_minutes,
               round(avg(EXTRACT(epoch FROM (res.completed_at - r.created_at)) / 3600.0)
                     FILTER (WHERE r.status = 'CLOSED'), 1) AS avg_close_hours
        FROM request_participants p
        JOIN employees e ON e.employee_id = p.employee_id
        JOIN repair_requests r ON r.request_id = p.request_id
        LEFT JOIN repair_results res ON res.request_id = r.request_id
        LEFT JOIN (
            SELECT request_id, sum(duration_minutes) AS total_minutes
            FROM repair_works
            GROUP BY request_id
        ) ws ON ws.request_id = r.request_id
        WHERE p.role_in_request = 'TECHNICIAN'
          AND r.created_at >= %(date_from)s::date
          AND r.created_at < %(date_to)s::date + 1
        GROUP BY e.employee_id, e.full_name
    )
    SELECT employee_id, full_name, assigned_cnt, closed_cnt, active_cnt, work_minutes, avg_close_hours,
           RANK() OVER (ORDER BY closed_cnt DESC) AS rank_closed,
           DENSE_RANK() OVER (ORDER BY assigned_cnt DESC) AS rank_assigned
    FROM tech_load
    ORDER BY closed_cnt DESC, work_minutes DESC, full_name, employee_id
"""

# Q7: поток заявок и очередь на конец каждого месячного интервала.
# Начальный остаток учитывает заявки до date_from; выбытие - закрытия по
# repair_results и отмены по истории статусов. Для старых отмен без даты
# точная очередь неизвестна: NULL вместо выдуманного времени отмены.
MONTHLY_FLOW = """
    WITH months AS (
        SELECT generate_series(
            date_trunc('month', %(date_from)s::date),
            date_trunc('month', %(date_to)s::date),
            '1 month'
        )::date AS month_start
    ),
    lifecycle AS (
        SELECT r.request_id, r.created_at, res.completed_at, h.cancelled_at,
               r.status = 'CANCELLED' AND h.cancelled_at IS NULL AS undated_cancelled
        FROM repair_requests r
        LEFT JOIN repair_results res ON res.request_id = r.request_id
        LEFT JOIN (
            SELECT request_id, min(changed_at) AS cancelled_at
            FROM request_status_history
            WHERE to_status = 'CANCELLED'
            GROUP BY request_id
        ) h ON h.request_id = r.request_id
        WHERE r.created_at < %(date_to)s::date + 1
    ),
    opening AS (
        SELECT count(*) FILTER (
                   WHERE (completed_at IS NULL OR completed_at >= %(date_from)s::date)
                     AND (cancelled_at IS NULL OR cancelled_at >= %(date_from)s::date)
               ) AS backlog,
               count(*) FILTER (WHERE undated_cancelled) AS undated_cancelled_cnt
        FROM lifecycle
        WHERE created_at < %(date_from)s::date
    ),
    created AS (
        SELECT date_trunc('month', created_at)::date AS month_start,
               count(*) AS created_cnt,
               count(*) FILTER (WHERE undated_cancelled) AS undated_cancelled_cnt
        FROM lifecycle
        WHERE created_at >= %(date_from)s::date
          AND created_at < %(date_to)s::date + 1
        GROUP BY 1
    ),
    closed AS (
        SELECT date_trunc('month', res.completed_at)::date AS month_start,
               count(*) AS closed_cnt,
               round(avg(EXTRACT(epoch FROM (res.completed_at - r.created_at)) / 3600.0), 1) AS avg_close_hours
        FROM repair_requests r
        JOIN repair_results res ON res.request_id = r.request_id
        WHERE res.completed_at >= %(date_from)s::date
          AND res.completed_at < %(date_to)s::date + 1
        GROUP BY 1
    ),
    cancelled AS (
        SELECT date_trunc('month', cancelled_at)::date AS month_start,
               count(*) AS cancelled_cnt
        FROM lifecycle
        WHERE cancelled_at >= %(date_from)s::date
          AND cancelled_at < %(date_to)s::date + 1
        GROUP BY 1
    ),
    monthly AS (
        SELECT m.month_start,
               COALESCE(cr.created_cnt, 0) AS created_cnt,
               COALESCE(cl.closed_cnt, 0) AS closed_cnt,
               COALESCE(ca.cancelled_cnt, 0) AS cancelled_cnt,
               COALESCE(cr.undated_cancelled_cnt, 0) AS undated_cancelled_cnt,
               cl.avg_close_hours
        FROM months m
        LEFT JOIN created cr ON cr.month_start = m.month_start
        LEFT JOIN closed cl ON cl.month_start = m.month_start
        LEFT JOIN cancelled ca ON ca.month_start = m.month_start
    ),
    balances AS (
        SELECT m.*,
               o.backlog + SUM(created_cnt - closed_cnt - cancelled_cnt)
                   OVER (ORDER BY month_start) AS backlog_end,
               o.undated_cancelled_cnt + SUM(m.undated_cancelled_cnt)
                   OVER (ORDER BY month_start) AS unknown_cancellations
        FROM monthly m CROSS JOIN opening o
    )
    SELECT to_char(month_start, 'YYYY-MM') AS month,
           created_cnt, closed_cnt, cancelled_cnt, avg_close_hours,
           CASE WHEN unknown_cancellations = 0
                THEN created_cnt - closed_cnt - cancelled_cnt END AS month_delta,
           CASE WHEN unknown_cancellations = 0 THEN backlog_end END AS backlog_end,
           unknown_cancellations,
           LAG(created_cnt) OVER (ORDER BY month_start) AS prev_created_cnt,
           round((created_cnt - LAG(created_cnt) OVER (ORDER BY month_start)) * 100.0
                 / NULLIF(LAG(created_cnt) OVER (ORDER BY month_start), 0), 1) AS created_change_percent
    FROM balances
    ORDER BY month_start
"""

# Q8: комплексный отчёт по срокам закрытых заявок и доле завершённых в заданный
# срок - CTE, агрегаты, медиана и GROUP BY ROLLUP (строка ИТОГО - свёртка)
CLOSED_DURATION = """
    WITH closed AS (
        SELECT r.priority,
               EXTRACT(epoch FROM (res.completed_at - r.created_at)) / 3600.0 AS close_hours
        FROM repair_requests r
        JOIN repair_results res ON res.request_id = r.request_id
        WHERE res.completed_at >= %(date_from)s::date
          AND res.completed_at < %(date_to)s::date + 1
    )
    SELECT COALESCE(priority, 'ИТОГО') AS priority,
           count(*) AS closed_cnt,
           round(avg(close_hours), 1) AS avg_close_hours,
           round(percentile_cont(0.5) WITHIN GROUP (ORDER BY close_hours)::numeric, 1) AS median_close_hours,
           round(max(close_hours), 1) AS max_close_hours,
           count(*) FILTER (WHERE close_hours <= %(sla_hours)s) AS on_time_cnt,
           round(count(*) FILTER (WHERE close_hours <= %(sla_hours)s) * 100.0
                 / NULLIF(count(*), 0), 1) AS on_time_percent
    FROM closed
    GROUP BY ROLLUP (priority)
    ORDER BY grouping(priority), priority
"""

# Сводка по категориям: чтение MATERIALIZED VIEW mv_category_summary,
# обновление снимка - через public.refresh_category_summary()
CATEGORY_SUMMARY = """
    SELECT category, requests_total, requests_active, requests_closed,
           requests_cancelled, repairs_failed, avg_work_minutes, avg_close_hours,
           refreshed_at
    FROM mv_category_summary
    ORDER BY requests_total DESC, category
"""
