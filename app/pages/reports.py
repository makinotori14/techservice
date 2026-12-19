from datetime import date, datetime

import streamlit as st

import session
from ui import api_list, select_sort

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


def report_rows(api, path, params=None):
    """Отчёт целиком (до 100 строк); при большем объёме выводится подсказка."""
    page = session.call(lambda: api.get_page(path, params=params, page=1, page_size=100))
    if page is None:
        return None
    if page.total > len(page.items):
        st.caption(f"Показаны первые {len(page.items)} строк из {page.total}. Уточните условия отчёта.")
    return page.items


def format_moment(value):
    return f"{datetime.fromisoformat(value):%d.%m.%Y %H:%M:%S}"


st.title("Отчёты")
if notice := st.session_state.pop("reports_notice", None):
    st.success(notice)

with session.api_client() as api:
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
    sort_by, direction = select_sort(
        {"Дата создания": "created_at", "Приоритет": "priority", "Номер заявки": "request_id"}
    )
    card_params = {
        "status": status,
        "priority": priority,
        "inventory": inventory.strip(),
        "sort_by": sort_by,
        "direction": direction,
    }
    cards = api_list(api, "/reports/request-cards", card_params, "reports_card")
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
    people = report_rows(api, "/reports/employees")
    if people is None:
        st.stop()
    role_column, person_column = st.columns(2)
    role = role_column.selectbox("Роль в заявке", ROLES, format_func=ROLES.get, index=0)
    by_person = {row["employee_id"]: f"{row['full_name']} · {row['email']}" for row in people}
    employee_id = person_column.selectbox("Сотрудник", by_person, index=None, format_func=by_person.get)
    if role and employee_id:
        employee_requests = report_rows(
            api, "/reports/employee-requests", {"role": role, "employee_id": employee_id}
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
    categories = report_rows(api, "/reports/categories", dict(period, threshold=int(threshold)))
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
    equipment = report_rows(api, "/reports/equipment", {
        "search": search.strip(),
        "has_active_request": request_filter == "С активной заявкой",
    })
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
    workload = report_rows(api, "/reports/workload", period)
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
    rating = report_rows(api, "/reports/technicians", period)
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
    monthly = report_rows(api, "/reports/monthly", period)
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
    durations = report_rows(api, "/reports/closed-durations", dict(period, sla_hours=int(sla_hours)))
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
    summary = report_rows(api, "/reports/category-summary")
    if summary is None:
        st.stop()
    if not summary:
        st.info("Сводка пуста: в справочнике нет категорий неисправностей.")
        st.stop()
    st.caption("Снимок сводки обновлён: " + format_moment(summary[0]["refreshed_at"]))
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
        refreshed = session.call(lambda: api.post("/reports/category-summary/refresh"))
        if refreshed and refreshed.get("refreshed_at"):
            st.session_state["reports_notice"] = (
                f"Сводка обновлена: {format_moment(refreshed['refreshed_at'])}."
            )
            st.rerun()
