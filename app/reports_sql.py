from pathlib import Path


SQL_DIR = Path(__file__).resolve().parent.parent / "sql" / "reports"


def read_query(name):
    return (SQL_DIR / f"{name}.sql").read_text(encoding="utf-8")


REQUEST_CARD = read_query("request_card")
EMPLOYEE_REQUESTS = read_query("employee_requests")
CATEGORY_OVER_THRESHOLD = read_query("category_over_threshold")
EQUIPMENT_WITHOUT_ACTIVE_REQUEST = read_query("equipment_without_active_request")
EQUIPMENT_WITH_ACTIVE_REQUEST = read_query("equipment_with_active_request")
WORKLOAD_PERIOD = read_query("workload_period")
TECHNICIAN_RATING = read_query("technician_rating")
MONTHLY_FLOW = read_query("monthly_flow")
CLOSED_DURATION = read_query("closed_duration")
CATEGORY_SUMMARY = read_query("category_summary")
