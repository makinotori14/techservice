import streamlit as st

import session
from ui import api_list, select_sort, works_rows


st.title("Мои ремонты")
if notice := st.session_state.pop("repair_notice", None):
    st.success(notice)

status = st.selectbox(
    "Статус", ("ASSIGNED", "IN_PROGRESS", "CLOSED"), index=None, placeholder="Все статусы"
)
sort_by, direction = select_sort(
    {"Дата регистрации": "created_at", "Номер заявки": "request_id"}
)
params = {"status": status, "sort_by": sort_by, "direction": direction}

with session.api_client() as api:
    requests = api_list(api, "/repairs", params, "repairs_list")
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
            with session.api_client() as api:
                work = session.call(lambda: api.post(f"/requests/{request_id}/works", json={
                    "work_kind": kind,
                    "description": description,
                    "duration_minutes": int(duration),
                }))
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
            with session.api_client() as api:
                closed = session.call(lambda: api.post(f"/requests/{request_id}/complete", json={
                    "outcome": outcome,
                    "conclusion": conclusion,
                }))
            if closed:
                st.session_state["repair_notice"] = f"Заявка №{request_id} закрыта."
                st.rerun()
