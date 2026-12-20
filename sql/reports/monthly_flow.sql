-- Q7: начальный остаток учитывает заявки до date_from; выбытие — закрытия
-- по repair_results и отмены по истории статусов. Для старых отмен без даты
-- точная очередь неизвестна: NULL вместо выдуманного времени отмены.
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
