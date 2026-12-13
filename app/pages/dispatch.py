import streamlit as st

from db import query_db


st.title("Диспетчерская")
if notice := st.session_state.pop("dispatch_notice", None):
    st.session_state.pop("dispatch_request", None)
    st.success(notice)

queue = query_db(
    """
    SELECT r.request_id, r.status, r.priority, r.created_at, r.description,
           e.inventory_number, e.model_name, c.name AS category, technician.full_name AS technician
    FROM repair_requests r
    JOIN equipment e ON e.equipment_id = r.equipment_id
    JOIN fault_categories c ON c.fault_category_id = r.fault_category_id
    LEFT JOIN request_participants assigned
        ON assigned.request_id = r.request_id AND assigned.role_in_request = 'TECHNICIAN'
    LEFT JOIN employees technician ON technician.employee_id = assigned.employee_id
    WHERE r.status IN ('NEW', 'ASSIGNED', 'IN_PROGRESS')
    ORDER BY r.created_at DESC, r.request_id DESC
    """
)
if queue is None:
    st.stop()

if queue:
    st.dataframe(
        queue,
        column_order=(
            "request_id", "status", "inventory_number", "model_name",
            "category", "priority", "technician", "created_at",
        ),
        column_config={
            "request_id": "Заявка",
            "status": "Статус",
            "inventory_number": "Инвентарный номер",
            "model_name": "Модель",
            "category": "Категория",
            "priority": "Приоритет",
            "technician": "Техник",
            "created_at": "Подана",
        },
        hide_index=True,
    )

new_requests = {row["request_id"]: row for row in queue if row["status"] == "NEW"}
previous_request = st.session_state.get("dispatch_request")
if previous_request is not None and previous_request not in new_requests:
    st.session_state.pop("dispatch_request")
    st.warning(f"Заявка №{previous_request} уже обработана или недоступна для назначения.")
if not new_requests:
    st.info("Новых заявок для назначения нет.")
    st.stop()

st.subheader("Назначение техника")
request_id = st.selectbox(
    "Заявка NEW",
    new_requests,
    index=None,
    key="dispatch_request",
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
