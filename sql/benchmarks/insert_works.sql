INSERT INTO repair_works (request_id, work_kind, description, duration_minutes, recorded_at)
SELECT r.request_id,
       (ARRAY['DIAGNOSTICS', 'REPAIR', 'TEST'])[1 + g %% 3],
       'Замер стоимости записи', 15, r.created_at + interval '1 hour'
FROM (SELECT request_id, created_at FROM repair_requests ORDER BY request_id LIMIT %s) r
CROSS JOIN generate_series(1, 2) g
