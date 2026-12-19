import streamlit as st

from db import PRIORITY_ORDER, get_employee_requests, get_repair_works, query_db
from ui import list_order


def show_request_form(employee_id):
    search = st.text_input(
        "Найти оборудование для заявки",
        placeholder="Инвентарный номер или модель",
        help="В форме показываются первые 50 действующих единиц оборудования. Уточните поиск, если нужной нет.",
    ).strip()
    equipment = query_db(
        """
        SELECT equipment_id, inventory_number, model_name
        FROM equipment
        WHERE is_active AND (
            strpos(lower(inventory_number), lower(%(search)s)) > 0
            OR strpos(lower(model_name), lower(%(search)s)) > 0
        )
        ORDER BY inventory_number, equipment_id
        LIMIT %(limit)s
        """,
        {"search": search, "limit": 50},
    )
    categories = query_db(
        "SELECT fault_category_id, name FROM fault_categories ORDER BY name"
    )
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
if notice := st.session_state.pop("requests_notice", None):
    st.session_state.pop("requests_list_selection", None)
    st.success(notice)

employee_id = st.session_state["employee"]["employee_id"]

st.subheader("Новая заявка")
show_request_form(employee_id)

st.subheader("Поданные заявки")
status_column, start_column, end_column = st.columns(3)
status = status_column.selectbox(
    "Статус",
    ("NEW", "ASSIGNED", "IN_PROGRESS", "CLOSED", "CANCELLED"),
    index=None,
    placeholder="Все статусы",
)
date_from = start_column.date_input("С даты", value=None)
date_to = end_column.date_input("По дату", value=None)
order_by = list_order(
    {"Дата создания": "created_at", "Номер заявки": "request_id", "Приоритет": PRIORITY_ORDER},
    "request_id",
)
if date_from and date_to and date_from > date_to:
    st.session_state.pop("requests_list_scope", None)
    st.error("Начало периода должно быть раньше окончания или совпадать с ним.")
    st.stop()

requests = get_employee_requests(
    employee_id, "REPORTER", status, order_by, "requests_list", date_from, date_to
)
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
    cancelled = query_db(
        "SELECT public.cancel_request(%s, %s) AS request_id",
        (request_id, employee_id),
    )
    if cancelled:
        st.session_state["requests_notice"] = f"Заявка №{request_id} отменена."
        st.rerun()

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
