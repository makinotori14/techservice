INSERT INTO repair_results (request_id, outcome, conclusion, completed_at)
VALUES (
    %(request_id)s, %(outcome)s, %(conclusion)s,
    COALESCE(%(completed_at)s, CURRENT_TIMESTAMP)
)
RETURNING request_id;
