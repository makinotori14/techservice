import streamlit as st

from db import PRIORITY_ORDER, REQUEST_DETAILS, query_db, query_page
from ui import list_order


st.title("Диспетчерская")
if notice := st.session_state.pop("dispatch_notice", None):
    st.session_state.pop("dispatch_list_selection", None)
    st.success(notice)

status_column, priority_column, inventory_column = st.columns(3)
status = status_column.selectbox(
    "Статус", ("NEW", "ASSIGNED", "IN_PROGRESS"), index=None, placeholder="Все статусы"
)
priority = priority_column.selectbox(
    "Приоритет", ("LOW", "MEDIUM", "HIGH"), index=None, placeholder="Все приоритеты"
)
inventory = inventory_column.text_input("Инвентарный номер").strip()
order_by = list_order(
    {"Дата регистрации": "created_at", "Приоритет": PRIORITY_ORDER, "Номер заявки": "request_id"},
    "request_id",
)

queue = query_page(
    REQUEST_DETAILS + """
    WHERE r.status IN ('NEW', 'ASSIGNED', 'IN_PROGRESS')
      AND (%(status)s::text IS NULL OR r.status = %(status)s)
      AND (%(priority)s::text IS NULL OR r.priority = %(priority)s)
      AND strpos(lower(e.inventory_number), lower(%(inventory)s)) > 0
    """,
    {"status": status, "priority": priority, "inventory": inventory},
    order_by,
    "dispatch_list",
)

if queue:
    st.dataframe(
        queue,
        column_order=(
            "request_id", "status", "inventory_number", "model_name",
            "building", "room_number", "category", "priority", "technician", "created_at",
        ),
        column_config={
            "request_id": "Заявка",
            "status": "Статус",
            "inventory_number": "Инвентарный номер",
            "model_name": "Модель",
            "building": "Корпус",
            "room_number": "Помещение",
            "category": "Категория",
            "priority": "Приоритет",
            "technician": "Техник",
            "created_at": "Подана",
        },
        hide_index=True,
    )

new_requests = {row["request_id"]: row for row in queue if row["status"] == "NEW"}
previous_request = st.session_state.get("dispatch_list_selection")
if previous_request is not None and previous_request not in new_requests:
    st.session_state.pop("dispatch_list_selection")
    st.warning(f"Заявка №{previous_request} уже обработана или ушла с текущей страницы.")
if not new_requests:
    if queue:
        st.info("На этой странице нет новых заявок для назначения.")
    else:
        st.info("Заявки по выбранным условиям не найдены.")
    st.stop()

st.subheader("Назначение техника")
request_id = st.selectbox(
    "Заявка NEW",
    new_requests,
    index=None,
    key="dispatch_list_selection",
    format_func=lambda value: f"№{value} · {new_requests[value]['inventory_number']}",
)
if request_id not in new_requests:
    st.stop()
st.text(new_requests[request_id]["description"])

technicians = query_db(
    """
    SELECT employee_id, full_name, email FROM employees
    WHERE is_active AND can_repair ORDER BY full_name, employee_id
    """
)
if technicians is None:
    st.stop()
if not technicians:
    st.info("Нет активных сотрудников с правом ремонта.")
    st.stop()

by_id = {row["employee_id"]: f"{row['full_name']} · {row['email']}" for row in technicians}
with st.form(f"assign_request_{request_id}"):
    technician_id = st.selectbox("Техник", by_id, index=None, format_func=by_id.get)
    submitted = st.form_submit_button("Назначить техника")

if submitted:
    if technician_id not in by_id:
        st.error("Выберите активного техника.")
    else:
        assigned = query_db(
            "SELECT public.assign_request(%s, %s, %s) AS request_id",
            (request_id, st.session_state["employee"]["employee_id"], technician_id),
        )
        if assigned:
            st.session_state["dispatch_notice"] = f"Техник назначен на заявку №{request_id}."
            st.rerun()
