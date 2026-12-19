import streamlit as st

from db import get_employee_requests, get_repair_works, query_db
from ui import list_order


st.title("Мои ремонты")
if notice := st.session_state.pop("repair_notice", None):
    st.success(notice)

employee_id = st.session_state["employee"]["employee_id"]
status = st.selectbox(
    "Статус", ("ASSIGNED", "IN_PROGRESS", "CLOSED"), index=None, placeholder="Все статусы"
)
order_by = list_order({"Дата регистрации": "created_at", "Номер заявки": "request_id"}, "request_id")
requests = get_employee_requests(employee_id, "TECHNICIAN", status, order_by, "repairs_list")
if not requests:
    st.info("Ремонты по выбранным условиям не найдены.")
    st.stop()

st.dataframe(
    requests,
    column_order=("request_id", "status", "inventory_number", "model_name", "priority", "created_at"),
    column_config={
        "request_id": "Заявка",
        "status": "Статус",
        "inventory_number": "Инвентарный номер",
        "model_name": "Модель",
        "priority": "Приоритет",
        "created_at": "Подана",
    },
    hide_index=True,
)
by_id = {row["request_id"]: row for row in requests}
request_id = st.selectbox(
    "Карточка ремонта", by_id, key="repairs_list_selection", format_func=lambda value: f"№{value}"
)
if request_id not in by_id:
    st.stop()

request = by_id[request_id]
st.text(f"Статус: {request['status']}\nОборудование: {request['inventory_number']} · {request['model_name']}")
st.text(f"Категория: {request['category']}\nПриоритет: {request['priority']}")
st.text(request["description"])

st.subheader("Выполненные работы")
works = get_repair_works(request_id)
if works:
    st.dataframe(works, hide_index=True)
elif works == []:
    st.info("Выполненных работ пока нет.")

if request["outcome"]:
    st.subheader("Результат ремонта")
    st.text(f"{request['outcome']}\n{request['conclusion']}")

if request["status"] in ("ASSIGNED", "IN_PROGRESS"):
    st.subheader("Добавить выполненную работу")
    kinds = {"DIAGNOSTICS": "Диагностика", "REPAIR": "Ремонт", "TEST": "Проверка"}
    with st.form(f"add_repair_work_{request_id}", clear_on_submit=True):
        kind = st.selectbox("Вид работы", kinds, format_func=kinds.get)
        description = st.text_area("Описание работы").strip()
        duration = st.number_input(
            "Длительность, мин", min_value=1, max_value=2_147_483_647, value=1, step=1
        )
        add_work = st.form_submit_button("Добавить работу")

    if add_work:
        if kind not in kinds or not description or duration is None or duration <= 0:
            st.error("Укажите вид работы, описание и положительную длительность.")
        else:
            work = query_db(
                "SELECT public.add_repair_work(%s, %s, %s, %s, %s) AS work_id",
                (request_id, employee_id, kind, description, duration),
            )
            if work:
                st.session_state["repair_notice"] = "Работа добавлена."
                st.rerun()

if request["status"] == "IN_PROGRESS":
    st.subheader("Завершить ремонт")
    outcomes = {"SUCCESS": "SUCCESS · Успешно", "FAILURE": "FAILURE · Не удалось устранить неисправность"}
    with st.form(f"complete_request_{request_id}", clear_on_submit=True):
        outcome = st.selectbox("Итог ремонта", outcomes, index=None, format_func=outcomes.get)
        conclusion = st.text_area("Заключение").strip()
        complete = st.form_submit_button("Завершить заявку")

    if complete:
        if outcome not in outcomes or not conclusion:
            st.error("Выберите итог и заполните заключение.")
        else:
            closed = query_db(
                "SELECT public.complete_request(%s, %s, %s, %s) AS request_id",
                (request_id, employee_id, outcome, conclusion),
            )
            if closed:
                st.session_state["repair_notice"] = f"Заявка №{request_id} закрыта."
                st.rerun()
