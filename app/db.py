import logging
import os
from pathlib import Path

import psycopg
import streamlit as st
from dotenv import load_dotenv
from psycopg import sql
from psycopg.rows import dict_row
from streamlit.connections import SQLConnection


REQUEST_DETAILS = """
    SELECT r.request_id, r.status, r.priority, r.description, r.created_at,
           e.inventory_number, e.model_name, c.name AS category,
           rm.building, rm.room_number,
           technician.full_name AS technician, result.outcome, result.conclusion
    FROM repair_requests r
    JOIN equipment e ON e.equipment_id = r.equipment_id
    JOIN rooms rm ON rm.room_id = e.room_id
    JOIN fault_categories c ON c.fault_category_id = r.fault_category_id
    LEFT JOIN request_participants assigned
        ON assigned.request_id = r.request_id AND assigned.role_in_request = 'TECHNICIAN'
    LEFT JOIN employees technician ON technician.employee_id = assigned.employee_id
    LEFT JOIN repair_results result ON result.request_id = r.request_id
"""
PRIORITY_ORDER = "CASE priority WHEN 'LOW' THEN 1 WHEN 'MEDIUM' THEN 2 WHEN 'HIGH' THEN 3 END"
UNIQUE_ERRORS = {
    "uq_equipment_active_request": "На это оборудование уже есть активная заявка.",
    "equipment_inventory_number_key": "Этот инвентарный номер уже используется.",
    "employees_email_key": "Сотрудник с такой почтой уже существует.",
    "uq_rooms_location": "Кабинет с таким номером уже есть в этом здании.",
}


def db_settings():
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    return {
        "host": os.getenv("POSTGRES_HOST", "localhost"),
        "port": int(os.environ["POSTGRES_PORT"]),
        "dbname": os.environ["POSTGRES_DB"],
        "user": os.environ["APP_DB_USER"],
        "password": os.environ["APP_DB_PASSWORD"],
        "connect_timeout": 5,
    }


def get_connection() -> SQLConnection:
    settings = db_settings()
    return st.connection(
        "postgresql",
        type="sql",
        dialect="postgresql",
        driver="psycopg",
        host=settings["host"],
        port=settings["port"],
        database=settings["dbname"],
        username=settings["user"],
        password=settings["password"],
        pool_pre_ping=True,
        connect_args={"connect_timeout": settings["connect_timeout"]},
    )


def query_db(statement, params=(), *, dispatcher_only=False):
    try:
        with psycopg.connect(**db_settings(), row_factory=dict_row) as conn:
            if dispatcher_only:
                employee = st.session_state.get("employee")
                if not employee or not st.session_state.get("authentication_status"):
                    st.error("Изменять данные может только активный диспетчер.")
                    return None

                # Блокируем изменение прав до конца транзакции с административной записью.
                dispatcher = conn.execute(
                    """
                    SELECT employee_id FROM employees
                    WHERE employee_id = %s AND email = %s AND is_active AND can_assign
                    FOR NO KEY UPDATE
                    """,
                    (employee["employee_id"], st.session_state.get("username")),
                ).fetchone()
                if not dispatcher:
                    st.error("Изменять данные может только активный диспетчер.")
                    return None
                conn.execute(
                    "SELECT set_config('app.employee_id', %s, TRUE)",
                    (str(dispatcher["employee_id"]),),
                )
            return conn.execute(statement, params).fetchall()
    except psycopg.errors.RaiseException as error:
        st.error(error.diag.message_primary)
    except psycopg.errors.UniqueViolation as error:
        st.error(UNIQUE_ERRORS.get(error.diag.constraint_name, "Запись с таким значением уже существует."))
    except (psycopg.errors.ForeignKeyViolation, psycopg.errors.RestrictViolation):
        if dispatcher_only and isinstance(statement, str) and statement.lstrip().startswith("DELETE "):
            st.error("Запись используется другими объектами, поэтому удалить её нельзя.")
        else:
            st.error("Выбранная запись больше недоступна. Обновите страницу и повторите выбор.")
    except psycopg.errors.CheckViolation as error:
        if error.diag.constraint_name == "ck_employees_email":
            st.error("Укажите корректный адрес электронной почты.")
        else:
            st.error("Проверьте заполнение полей. Некоторые значения не соответствуют ограничениям базы данных.")
    except (psycopg.errors.NotNullViolation, psycopg.errors.StringDataRightTruncation):
        st.error("Проверьте обязательные поля и длину введённых значений.")
    except psycopg.errors.InsufficientPrivilege:
        st.error("У роли приложения в PostgreSQL недостаточно прав для этой операции.")
    except (psycopg.errors.DeadlockDetected, psycopg.errors.SerializationFailure):
        st.error("Запись одновременно изменили в другой сессии. Повторите операцию.")
    except psycopg.OperationalError as error:
        logging.getLogger(__name__).error("Ошибка соединения с PostgreSQL (SQLSTATE %s)", error.sqlstate)
        st.error("Связь с базой данных недоступна. Повторите попытку позже.")
    except (KeyError, ValueError, psycopg.Error) as error:
        if dispatcher_only:
            logging.getLogger(__name__).error(
                "Ошибка административной записи в PostgreSQL (%s, SQLSTATE %s)",
                type(error).__name__, getattr(error, "sqlstate", None),
            )
        else:
            logging.getLogger(__name__).exception("Ошибка при выполнении запроса к PostgreSQL")
        st.error("Не удалось выполнить запрос к базе данных. Повторите попытку позже.")
    return None


def list_order(columns, id_column, ascending=False):
    field, direction = st.columns(2)
    label = field.selectbox("Сортировка", list(columns))
    ascending = direction.checkbox("По возрастанию", value=ascending)
    order = "ASC" if ascending else "DESC"
    column = columns[label]
    if column == id_column:
        return f"{column} {order}"
    return f"{column} {order}, {id_column} {order}"


def query_page(statement, params, order_by, key):
    page_key = f"{key}_page"
    scope_key = f"{key}_scope"
    selection_key = f"{key}_selection"
    page_size = st.selectbox("Записей на странице", (10, 20, 50), index=1, key=f"{key}_size")
    scope = (params, order_by, page_size)
    if st.session_state.get(scope_key) != scope:
        st.session_state[scope_key] = scope
        st.session_state[page_key] = 1
        st.session_state.pop(selection_key, None)

    source = sql.SQL(statement)
    count = query_db(sql.SQL("SELECT count(*) AS total FROM ({}) AS filtered").format(source), params)
    if count is None:
        st.stop()
    total = count[0]["total"]
    if not total:
        st.caption("Всего записей — 0")
        return []

    last_page = (total + page_size - 1) // page_size
    page = min(st.session_state[page_key], last_page)
    st.session_state[page_key] = page

    def move_page(step):
        st.session_state[page_key] += step
        st.session_state.pop(selection_key, None)

    back, summary, forward = st.columns([1, 3, 1])
    back.button("Назад", key=f"{key}_back", on_click=move_page, args=(-1,), disabled=page == 1)
    summary.caption(f"Страница {page} из {last_page} · Всего записей — {total}")
    forward.button("Вперёд", key=f"{key}_next", on_click=move_page, args=(1,), disabled=page == last_page)

    entries = query_db(
        sql.SQL("SELECT * FROM ({}) AS filtered ORDER BY {} LIMIT %(limit)s OFFSET %(offset)s")
        .format(source, sql.SQL(order_by)),
        dict(params, limit=page_size, offset=(page - 1) * page_size),
    )
    if entries is None:
        st.stop()
    return entries


def get_employee_requests(
    employee_id, participant_role, status, order_by, key, date_from=None, date_to=None
):
    return query_page(
        REQUEST_DETAILS + """
        WHERE EXISTS (
            SELECT 1 FROM request_participants p
            WHERE p.request_id = r.request_id AND p.employee_id = %(employee_id)s
              AND p.role_in_request = %(role)s
        )
          AND (%(status)s::text IS NULL OR r.status = %(status)s)
          AND (%(date_from)s::date IS NULL OR r.created_at >= %(date_from)s::date)
          AND (%(date_to)s::date IS NULL OR r.created_at < %(date_to)s::date + 1)
        """,
        {
            "employee_id": employee_id,
            "role": participant_role,
            "status": status,
            "date_from": date_from,
            "date_to": date_to,
        },
        order_by,
        key,
    )


def get_repair_works(request_id):
    return query_db(
        """
        SELECT work_kind AS "Вид работы", description AS "Описание",
               duration_minutes AS "Минуты", recorded_at AS "Дата записи"
        FROM repair_works
        WHERE request_id = %s
        ORDER BY recorded_at, work_id
        """,
        (request_id,),
    )
