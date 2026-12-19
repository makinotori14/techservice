import streamlit as st

import session
from ui import api_list, select_sort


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
sort_by, direction = select_sort(
    {"Дата регистрации": "created_at", "Приоритет": "priority", "Номер заявки": "request_id"}
)
params = {
    "status": status,
    "priority": priority,
    "inventory": inventory,
    "sort_by": sort_by,
    "direction": direction,
}

with session.api_client() as api:
    queue = api_list(api, "/dispatch/queue", params, "dispatch_list")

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

with session.api_client() as api:
    technicians = session.call(lambda: api.get_page(
        "/dispatch/technicians", page=1, page_size=100,
    ).items)
if technicians is None:
    st.stop()
if not technicians:
    st.info("Нет активных сотрудников с правом ремонта.")
    st.stop()
if technicians and len(technicians) == 100:
    st.caption("Показаны первые 100 техников. Уточните список в справочнике сотрудников.")

by_id = {row["employee_id"]: f"{row['full_name']} · {row['email']}" for row in technicians}
with st.form(f"assign_request_{request_id}"):
    technician_id = st.selectbox("Техник", by_id, index=None, format_func=by_id.get)
    submitted = st.form_submit_button("Назначить техника")

if submitted:
    if technician_id not in by_id:
        st.error("Выберите активного техника.")
    else:
        with session.api_client() as api:
            assigned = session.call(lambda: api.post(f"/requests/{request_id}/assign", json={
                "technician_id": technician_id,
            }))
        if assigned:
            st.session_state["dispatch_notice"] = f"Техник назначен на заявку №{request_id}."
            st.rerun()
