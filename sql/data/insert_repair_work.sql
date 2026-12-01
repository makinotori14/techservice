INSERT INTO repair_works (
    request_id, work_kind, description, duration_minutes, recorded_at
)
VALUES (
    %(request_id)s, %(work_kind)s, %(description)s, %(duration_minutes)s,
    COALESCE(%(recorded_at)s, CURRENT_TIMESTAMP)
)
RETURNING work_id;
