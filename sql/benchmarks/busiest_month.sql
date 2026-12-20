SELECT date_trunc('month', created_at)::date AS month_start, count(*) AS cnt
FROM repair_requests GROUP BY 1 ORDER BY cnt DESC, month_start LIMIT 1
