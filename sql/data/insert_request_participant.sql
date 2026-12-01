INSERT INTO request_participants (
    request_id, role_in_request, employee_id, recorded_at
)
VALUES (
    %(request_id)s, %(role_in_request)s, %(employee_id)s,
    COALESCE(%(recorded_at)s, CURRENT_TIMESTAMP)
)
RETURNING request_id, role_in_request;
