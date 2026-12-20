-- Q8: сроки закрытия, медиана и доля завершённых в срок; ROLLUP даёт строку ИТОГО.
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
