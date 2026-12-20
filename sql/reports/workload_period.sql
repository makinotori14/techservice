-- Q5: VIEW трудозатрат и доля от общего времени периода через подзапрос.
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
