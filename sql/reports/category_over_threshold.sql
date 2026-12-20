-- Q3: условие периода в ON сохраняет нулевые группы до применения HAVING.
SELECT c.name AS category, count(r.request_id) AS requests_cnt
FROM fault_categories c
LEFT JOIN repair_requests r
    ON r.fault_category_id = c.fault_category_id
   AND r.created_at >= %(date_from)s::date
   AND r.created_at < %(date_to)s::date + 1
GROUP BY c.fault_category_id, c.name
HAVING count(r.request_id) > %(threshold)s
ORDER BY requests_cnt DESC, c.name
