from datetime import date

import streamlit as st

from db import PRIORITY_ORDER, query_db, query_page
from reports_sql import (
    CATEGORY_OVER_THRESHOLD,
    CATEGORY_SUMMARY,
    CLOSED_DURATION,
    EMPLOYEE_REQUESTS,
    EQUIPMENT_WITHOUT_ACTIVE_REQUEST,
    EQUIPMENT_WITH_ACTIVE_REQUEST,
    MONTHLY_FLOW,
    REQUEST_CARD,
    TECHNICIAN_RATING,
    WORKLOAD_PERIOD,
)
from ui import list_order

STATUSES = ("NEW", "ASSIGNED", "IN_PROGRESS", "CLOSED", "CANCELLED")
PRIORITIES = ("LOW", "MEDIUM", "HIGH")
ROLES = {"REPORTER": "Заявитель", "TECHNICIAN": "Техник"}


def show_report(rows, labels, empty_message="Нет данных за выбранный период."):
    if rows is None:
        return
    if not rows:
        st.info(empty_message)
        return
    st.dataframe(rows, column_order=tuple(labels), column_config=labels, hide_index=True)


st.title("Отчёты")
if notice := st.session_state.pop("reports_notice", None):
    st.success(notice)

period_from, period_to = st.columns(2)
date_from = period_from.date_input("Период отчёта: с", value=date(2026, 1, 1))
date_to = period_to.date_input("по", value=date.today())
if date_from > date_to:
    st.error("Начало периода должно быть раньше окончания или совпадать с ним.")
    st.stop()
period = {"date_from": date_from, "date_to": date_to}

st.subheader("Карточки заявок")
st.caption("Q1 · VIEW v_request_card · JOIN · фильтры, сортировка, SQL-пагинация")
status_column, priority_column, inventory_column = st.columns(3)
status = status_column.selectbox("Статус", STATUSES, index=None, placeholder="Все статусы", key="rep_status")
priority = priority_column.selectbox("Приоритет", PRIORITIES, index=None, placeholder="Все приоритеты", key="rep_priority")
inventory = inventory_column.text_input("Инвентарный номер", key="rep_inventory")
order_by = list_order(
    {"Дата создания": "created_at", "Приоритет": PRIORITY_ORDER, "Номер заявки": "request_id"},
    "request_id",
)
cards = query_page(
    REQUEST_CARD,
    {"status": status, "priority": priority, "inventory": inventory.strip()},
    order_by,
    "reports_card",
)
show_report(
    cards,
    {
        "request_id": "Заявка",
        "status": "Статус",
        "priority": "Приоритет",
        "inventory_number": "Инвентарный номер",
        "model_name": "Модель",
        "building": "Корпус",
        "room_number": "Помещение",
        "category": "Категория",
        "reporter": "Заявитель",
        "technician": "Техник",
        "created_at": "Подана",
        "outcome": "Итог",
        "close_hours": "Часов до закрытия",
    },
    "Заявки по выбранным условиям не найдены.",
)

st.subheader("Заявки сотрудника")
st.caption("Q2 · VIEW v_request_card · LEFT JOIN: включая неназначенные заявки и заявки без результата")
people = query_db(
    "SELECT employee_id, full_name, email FROM employees WHERE is_active ORDER BY full_name, employee_id"
)
if people is None:
    st.stop()
role_column, person_column = st.columns(2)
role = role_column.selectbox("Роль в заявке", ROLES, format_func=ROLES.get, index=0)
by_person = {row["employee_id"]: f"{row['full_name']} · {row['email']}" for row in people}
employee_id = person_column.selectbox("Сотрудник", by_person, index=None, format_func=by_person.get)
if role and employee_id:
    employee_requests = query_db(
        EMPLOYEE_REQUESTS, {"role": role, "employee_id": employee_id}
    )
    show_report(
        employee_requests,
        {
            "request_id": "Заявка",
            "status": "Статус",
            "priority": "Приоритет",
            "inventory_number": "Инвентарный номер",
            "model_name": "Модель",
            "building": "Корпус",
            "room_number": "Помещение",
            "category": "Категория",
            "reporter": "Заявитель",
            "technician": "Техник",
            "created_at": "Подана",
            "outcome": "Итог",
        },
    )
elif role and not employee_id:
    st.info("Выберите сотрудника.")

st.subheader("Категории неисправностей")
st.caption("Q3 · COUNT, GROUP BY, HAVING: заявки за период, число которых выше порога")
threshold = st.number_input("Порог числа заявок", min_value=0, value=5, step=1)
categories = query_db(CATEGORY_OVER_THRESHOLD, dict(period, threshold=int(threshold)))
show_report(
    categories,
    {"category": "Категория", "requests_cnt": "Заявок"},
    "Ни одна категория не превысила порог.",
)

st.subheader("Действующее оборудование")
st.caption("Q4 · отбор по активной заявке через NOT EXISTS и EXISTS")
request_filter = st.radio(
    "Активная заявка",
    ("Без активной заявки", "С активной заявкой"),
    horizontal=True,
)
search = st.text_input("Инвентарный номер или модель", key="rep_search")
equipment_query = (
    EQUIPMENT_WITH_ACTIVE_REQUEST
    if request_filter == "С активной заявкой"
    else EQUIPMENT_WITHOUT_ACTIVE_REQUEST
)
equipment = query_db(equipment_query, {"search": search.strip(), "limit": 100})
show_report(
    equipment,
    {
        "inventory_number": "Инвентарный номер",
        "model_name": "Модель",
        "equipment_type": "Вид",
        "building": "Корпус",
        "room_number": "Помещение",
    },
    "Оборудование по выбранным условиям не найдено.",
)

st.subheader("Трудозатраты по заявкам за период")
st.caption("Q5 · VIEW v_request_workload · SUM, COUNT, подзапрос: доля от трудозатрат периода")
workload = query_db(WORKLOAD_PERIOD, period)
show_report(
    workload,
    {
        "request_id": "Заявка",
        "status": "Статус",
        "priority": "Приоритет",
        "category": "Категория",
        "technician": "Техник",
        "works_count": "Работ",
        "total_minutes": "Минут всего",
        "first_work_at": "Первая работа",
        "last_work_at": "Последняя работа",
        "share_percent": "% трудозатрат периода",
    },
)

st.subheader("Загрузка и рейтинг техников")
st.caption("Q6 · CTE, агрегаты, RANK и DENSE_RANK")
rating = query_db(TECHNICIAN_RATING, period)
show_report(
    rating,
    {
        "full_name": "Техник",
        "assigned_cnt": "Назначено",
        "closed_cnt": "Закрыто",
        "active_cnt": "В работе",
        "work_minutes": "Минут работ",
        "avg_close_hours": "Часов до закрытия",
        "rank_closed": "Ранг по закрытым",
        "rank_assigned": "Ранг по назначенным",
    },
    "За период техники не получали заявок.",
)

st.subheader("Отчёт по месяцам: создание и завершение заявок")
st.caption("Q7 · комплексный отчёт: CTE, LAG, накопленный SUM OVER")
st.caption(
    "Очередь учитывает заявки до начала периода, закрытия и отмены. "
    "В неполных месяцах учитывается только выбранный интервал; "
    "последний остаток — на конец выбранной даты."
)
monthly = query_db(MONTHLY_FLOW, period)
if monthly and any(row["unknown_cancellations"] for row in monthly):
    st.warning(
        "Есть старые отменённые заявки без даты отмены в истории. "
        "В затронутых интервалах изменение и размер очереди неизвестны (пустые ячейки). "
        "Столбец «Отменено» учитывает только отмены с известной датой."
    )
show_report(
    monthly,
    {
        "month": "Месяц",
        "created_cnt": "Создано",
        "closed_cnt": "Закрыто",
        "cancelled_cnt": "Отменено",
        "month_delta": "Прирост очереди",
        "backlog_end": "Очередь на конец интервала",
        "unknown_cancellations": "Отмен без даты, накоплено",
        "prev_created_cnt": "Создано в прошлом месяце",
        "created_change_percent": "% к прошлому месяцу",
        "avg_close_hours": "Среднее закрытие, ч",
    },
)

st.subheader("Сроки закрытых заявок")
st.caption("Q8 · комплексный отчёт: CTE, агрегаты, медиана, доля в срок и ROLLUP")
sla_hours = st.number_input("Целевой срок закрытия, часов", min_value=1, value=24)
durations = query_db(CLOSED_DURATION, dict(period, sla_hours=int(sla_hours)))
show_report(
    durations,
    {
        "priority": "Приоритет",
        "closed_cnt": "Закрыто",
        "avg_close_hours": "Среднее, ч",
        "median_close_hours": "Медиана, ч",
        "max_close_hours": "Максимум, ч",
        "on_time_cnt": "В срок",
        "on_time_percent": "% в срок",
    },
    "За период ни одна заявка не была закрыта.",
)

st.subheader("Сводка по категориям неисправностей")
st.caption("MATERIALIZED VIEW mv_category_summary · снимок обновляется по кнопке")
summary = query_db(CATEGORY_SUMMARY)
if summary is None:
    st.stop()
if not summary:
    st.info("Сводка пуста: в справочнике нет категорий неисправностей.")
    st.stop()
st.caption(
    "Снимок сводки обновлён: "
    + f"{summary[0]['refreshed_at']:%d.%m.%Y %H:%M:%S}"
)
show_report(
    summary,
    {
        "category": "Категория",
        "requests_total": "Всего заявок",
        "requests_active": "Активных",
        "requests_closed": "Закрыто",
        "requests_cancelled": "Отменено",
        "repairs_failed": "Неудачных ремонтов",
        "avg_work_minutes": "Средние трудозатраты, мин",
        "avg_close_hours": "Среднее закрытие, ч",
    },
)
if st.button("Обновить сводку"):
    refreshed = query_db("SELECT public.refresh_category_summary() AS refreshed_at")
    if refreshed:
        st.session_state["reports_notice"] = (
            f"Сводка обновлена: {refreshed[0]['refreshed_at']:%d.%m.%Y %H:%M:%S}."
        )
        st.rerun()
