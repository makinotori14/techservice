import streamlit as st

from db import get_employee_requests, get_repair_works, query_db


def show_request_form(employee_id):
    equipment = query_db(
        """
        SELECT equipment_id, inventory_number, model_name
        FROM equipment WHERE is_active ORDER BY inventory_number
        """
    )
    categories = query_db(
        "SELECT fault_category_id, name FROM fault_categories ORDER BY name"
    )
    if equipment is None or categories is None:
        return
    if not equipment or not categories:
        st.info("Для подачи заявки нужны действующее оборудование и категория неисправности.")
        return

    items = {
        row["equipment_id"]: f"{row['inventory_number']} · {row['model_name']}"
        for row in equipment
    }
    faults = {row["fault_category_id"]: row["name"] for row in categories}
    priorities = {"LOW": "Низкий", "MEDIUM": "Обычный", "HIGH": "Высокий"}

    with st.form("create_request", clear_on_submit=True):
        equipment_id = st.selectbox("Оборудование", items, index=None, format_func=items.get)
        category_id = st.selectbox("Категория неисправности", faults, index=None, format_func=faults.get)
        priority = st.selectbox("Приоритет", priorities, index=1, format_func=priorities.get)
        description = st.text_area("Описание неисправности").strip()
        submitted = st.form_submit_button("Зарегистрировать заявку")

    if not submitted:
        return
    if (
        equipment_id not in items or category_id not in faults
        or priority not in priorities or not description
    ):
        st.error("Выберите оборудование, категорию и приоритет и заполните описание.")
        return

    created = query_db(
        "SELECT public.create_request(%s, %s, %s, %s, %s) AS request_id",
        (employee_id, equipment_id, category_id, description, priority),
    )
    if created:
        st.success(f"Заявка №{created[0]['request_id']} зарегистрирована.")


st.title("Мои заявки")
employee_id = st.session_state["employee"]["employee_id"]

st.subheader("Новая заявка")
show_request_form(employee_id)

st.subheader("Поданные заявки")
requests = get_employee_requests(employee_id, "REPORTER")
if requests is None:
    st.stop()
if not requests:
    st.info("У вас пока нет заявок.")
    st.stop()

st.dataframe(
    requests,
    column_order=("request_id", "status", "inventory_number", "model_name", "technician", "created_at"),
    column_config={
        "request_id": "Заявка",
        "status": "Статус",
        "inventory_number": "Инвентарный номер",
        "model_name": "Модель",
        "technician": "Техник",
        "created_at": "Подана",
    },
    hide_index=True,
)
by_id = {row["request_id"]: row for row in requests}
request_id = st.selectbox("Карточка заявки", by_id, format_func=lambda value: f"№{value}")
if request_id not in by_id:
    st.stop()

request = by_id[request_id]
st.text(f"Статус: {request['status']}\nОборудование: {request['inventory_number']} · {request['model_name']}")
st.text(f"Категория: {request['category']}\nТехник: {request['technician'] or 'ещё не назначен'}")
st.text(request["description"])

st.subheader("Выполненные работы")
works = get_repair_works(request_id)
if works:
    st.dataframe(works, hide_index=True)
elif works == []:
    st.info("Выполненных работ пока нет.")

st.subheader("Результат ремонта")
if request["outcome"]:
    st.text(f"{request['outcome']}\n{request['conclusion']}")
else:
    st.info("Результат ремонта пока не зафиксирован.")
