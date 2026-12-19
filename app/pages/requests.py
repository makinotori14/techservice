import streamlit as st

import session
from ui import api_list, select_sort, works_rows

STATUSES = ("NEW", "ASSIGNED", "IN_PROGRESS", "CLOSED", "CANCELLED")
PRIORITIES = {"LOW": "Низкий", "MEDIUM": "Обычный", "HIGH": "Высокий"}


def show_request_form():
    search = st.text_input(
        "Найти оборудование для заявки",
        placeholder="Инвентарный номер или модель",
        help="В форме показываются первые 50 действующих единиц оборудования. Уточните поиск, если нужной нет.",
    ).strip()
    with session.api_client() as api:
        equipment = session.call(lambda: api.get_page(
            "/equipment", params={"is_active": True, "search": search}, page=1, page_size=50,
        ).items)
        categories = session.call(lambda: api.get_page(
            "/references/fault-categories", page=1, page_size=100,
        ).items)
    if equipment is None or categories is None:
        return
    if not equipment:
        st.info("Действующее оборудование по этому поиску не найдено.")
        return
    if not categories:
        st.info("Справочник категорий неисправностей пуст.")
        return

    items = {
        row["equipment_id"]: f"{row['inventory_number']} · {row['model_name']}"
        for row in equipment
    }
    faults = {row["id"]: row["name"] for row in categories}

    with st.form("create_request", clear_on_submit=True):
        equipment_id = st.selectbox("Оборудование", items, index=None, format_func=items.get)
        category_id = st.selectbox("Категория неисправности", faults, index=None, format_func=faults.get)
        priority = st.selectbox("Приоритет", PRIORITIES, index=1, format_func=PRIORITIES.get)
        description = st.text_area("Описание неисправности").strip()
        submitted = st.form_submit_button("Зарегистрировать заявку")

    if not submitted:
        return
    if (
        equipment_id not in items or category_id not in faults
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
    works_page = session.call(lambda: api.get_page(
        f"/requests/{request_id}/works", page=1, page_size=100,
    ))
if works_page is None:
    st.stop()
if works_page.items:
    if works_page.total > len(works_page.items):
        st.caption(f"Показаны первые {len(works_page.items)} работ из {works_page.total}.")
    st.dataframe(works_rows(works_page.items), hide_index=True)
else:
    st.info("Выполненных работ пока нет.")

st.subheader("Результат ремонта")
if request["outcome"]:
    st.text(f"{request['outcome']}\n{request['conclusion']}")
else:
    st.info("Результат ремонта пока не зафиксирован.")
