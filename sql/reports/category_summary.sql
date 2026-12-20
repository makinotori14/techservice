-- Снимок MATERIALIZED VIEW обновляется через public.refresh_category_summary().
SELECT category, requests_total, requests_active, requests_closed,
       requests_cancelled, repairs_failed, avg_work_minutes, avg_close_hours,
       refreshed_at
FROM mv_category_summary
ORDER BY requests_total DESC, category
