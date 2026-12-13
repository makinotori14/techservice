import logging
import os
from pathlib import Path

import psycopg
import streamlit as st
from dotenv import load_dotenv
from psycopg.rows import dict_row
from streamlit.connections import SQLConnection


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


def query_db(statement, params=()):
    try:
        with psycopg.connect(**db_settings(), row_factory=dict_row) as conn:
            return conn.execute(statement, params).fetchall()
    except psycopg.errors.RaiseException as error:
        st.error(error.diag.message_primary)
    except psycopg.errors.ForeignKeyViolation:
        st.error("Выбранная запись больше недоступна. Обновите страницу и повторите выбор.")
    except (KeyError, ValueError, psycopg.Error) as error:
        if (
            isinstance(error, psycopg.errors.UniqueViolation)
            and error.diag.constraint_name == "uq_equipment_active_request"
        ):
            st.error("На это оборудование уже есть активная заявка.")
        else:
            logging.getLogger(__name__).exception("Ошибка при выполнении запроса к PostgreSQL")
            st.error("Не удалось выполнить запрос к базе данных. Повторите попытку позже.")
    return None


def get_employee_requests(employee_id, participant_role):
    return query_db(
        """
        SELECT r.request_id, r.status, r.priority, r.description, r.created_at,
               e.inventory_number, e.model_name, c.name AS category,
               technician.full_name AS technician, result.outcome, result.conclusion
        FROM request_participants p
        JOIN repair_requests r ON r.request_id = p.request_id
        JOIN equipment e ON e.equipment_id = r.equipment_id
        JOIN fault_categories c ON c.fault_category_id = r.fault_category_id
        LEFT JOIN request_participants assigned
            ON assigned.request_id = r.request_id AND assigned.role_in_request = 'TECHNICIAN'
        LEFT JOIN employees technician ON technician.employee_id = assigned.employee_id
        LEFT JOIN repair_results result ON result.request_id = r.request_id
        WHERE p.employee_id = %s AND p.role_in_request = %s
        ORDER BY r.created_at DESC, r.request_id DESC
        """,
        (employee_id, participant_role),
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
