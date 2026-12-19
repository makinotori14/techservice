import streamlit as st

import session
from ui import api_choice, api_list, select_sort, works_rows

STATUSES = ("NEW", "ASSIGNED", "IN_PROGRESS", "CLOSED", "CANCELLED")
PRIORITIES = {"LOW": "Низкий", "MEDIUM": "Обычный", "HIGH": "Высокий"}


def show_request_form():
    with session.api_client() as api:
        equipment_id = api_choice(
            api, "/equipment", "Оборудование", "request_equipment", id_field="equipment_id",
            format_func=lambda row: f"{row['inventory_number']} · {row['model_name']}",
            params={"is_active": True}, search_max_chars=180,
        )
        category_id = api_choice(api, "/references/fault-categories", "Категория неисправности", "request_category")

    with st.form("create_request", clear_on_submit=True):
        priority = st.selectbox("Приоритет", PRIORITIES, index=1, format_func=PRIORITIES.get)
        description = st.text_area("Описание неисправности").strip()
        submitted = st.form_submit_button("Зарегистрировать заявку")

    if not submitted:
        return
    if (
        equipment_id is None or category_id is None
        or priority not in PRIORITIES or not description
    ):
        st.error("Выберите оборудование, категорию и приоритет и заполните описание.")
        return

    with session.api_client() as api:
        created = session.call(lambda: api.post("/requests", json={
            "equipment_id": equipment_id,
            "fault_category_id": category_id,
            "description": description,
            "priority": priority,
        }))
    if created:
        st.success(f"Заявка №{created['request_id']} зарегистрирована.")


st.title("Мои заявки")
if notice := st.session_state.pop("requests_notice", None):
    st.session_state.pop("requests_list_selection", None)
    st.success(notice)

st.subheader("Новая заявка")
show_request_form()

st.subheader("Поданные заявки")
status_column, start_column, end_column = st.columns(3)
status = status_column.selectbox(
    "Статус",
    STATUSES,
    index=None,
    placeholder="Все статусы",
)
date_from = start_column.date_input("С даты", value=None)
date_to = end_column.date_input("По дату", value=None)
sort_by, direction = select_sort(
    {"Дата создания": "created_at", "Номер заявки": "request_id", "Приоритет": "priority"}
)
if date_from and date_to and date_from > date_to:
    st.session_state.pop("requests_list_scope", None)
    st.error("Начало периода должно быть раньше окончания или совпадать с ним.")
    st.stop()

params = {
    "scope": "mine",
    "status": status,
    "date_from": date_from,
    "date_to": date_to,
    "sort_by": sort_by,
    "direction": direction,
}

with session.api_client() as api:
    requests = api_list(api, "/requests", params, "requests_list")
if not requests:
    st.info("Заявки по выбранным условиям не найдены.")
    st.stop()

st.dataframe(
    requests,
    column_order=(
        "request_id", "status", "priority", "inventory_number", "model_name", "technician", "created_at",
    ),
    column_config={
        "request_id": "Заявка",
        "status": "Статус",
        "priority": "Приоритет",
        "inventory_number": "Инвентарный номер",
        "model_name": "Модель",
        "technician": "Техник",
        "created_at": "Подана",
    },
    hide_index=True,
)
by_id = {row["request_id"]: row for row in requests}
request_id = st.selectbox(
    "Карточка заявки", by_id, key="requests_list_selection", format_func=lambda value: f"№{value}"
)
if request_id not in by_id:
    st.stop()

request = by_id[request_id]
st.text(f"Статус: {request['status']}\nОборудование: {request['inventory_number']} · {request['model_name']}")
st.text(f"Категория: {request['category']}\nТехник: {request['technician'] or 'ещё не назначен'}")
st.text(request["description"])

if request["status"] == "NEW" and st.button("Отменить заявку"):
    with session.api_client() as api:
        cancelled = session.call(lambda: api.post(f"/requests/{request_id}/cancel"))
    if cancelled:
        st.session_state["requests_notice"] = f"Заявка №{request_id} отменена."
        st.rerun()

st.subheader("Выполненные работы")
with session.api_client() as api:
    works = api_list(api, f"/requests/{request_id}/works", {}, "requests_works")
if works:
    st.dataframe(works_rows(works), hide_index=True)
else:
    st.info("Выполненных работ пока нет.")

st.subheader("Результат ремонта")
if request["outcome"]:
    st.text(f"{request['outcome']}\n{request['conclusion']}")
else:
    st.info("Результат ремонта пока не зафиксирован.")
