-- Q6: загрузка и рейтинг техников за период, RANK и DENSE_RANK.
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
