import hashlib
import logging
from pathlib import Path

import psycopg
import streamlit as st

from db import db_settings
from request_import import ImportFileError, ImportPermissionError, MAX_FILE_BYTES, import_requests, parse_csv


def show_errors(errors):
    if errors:
        with st.expander(f"Ошибки импорта ({len(errors)})", expanded=False):
            for error in errors:
                st.error(error)


if not st.session_state.get("employee", {}).get("can_assign"):
    st.error("Импорт заявок доступен только активному диспетчеру.")
    st.stop()

st.title("Импорт заявок")
st.write("Скачайте шаблон, заполните его и загрузите CSV-файл.")
st.caption("CSV в UTF-8, разделитель — точка с запятой (;). Не больше 5 МБ и 10 000 строк данных.")
st.caption("Пустой приоритет использует DEFAULT столбца БД. Сотрудники, оборудование и категории должны уже существовать.")

template = Path(__file__).resolve().parents[2] / "data" / "requests_example.csv"
st.download_button(
    "Скачать шаблон",
    data=template.read_bytes(),
    file_name="requests_example.csv",
    mime="text/csv",
)

uploaded_file = st.file_uploader("Загрузите CSV-файл", type=["csv"], max_upload_size=MAX_FILE_BYTES // (1024 * 1024))
if uploaded_file is None:
    st.session_state.pop("request_import_file", None)
    st.session_state.pop("request_import_result", None)
    st.session_state.pop("request_import_failure", None)
    st.caption("Выбор файла сам по себе ничего не записывает в БД. Файл не сохраняется на диск.")
    st.stop()

content = uploaded_file.getvalue()
employee = st.session_state["employee"]
file_key = (employee["employee_id"], st.session_state.get("username"), hashlib.sha256(content).hexdigest())
if st.session_state.get("request_import_file") != file_key:
    st.session_state["request_import_file"] = file_key
    st.session_state.pop("request_import_result", None)
    st.session_state.pop("request_import_failure", None)
try:
    rows = parse_csv(content)
except ImportFileError as error:
    st.warning("Файл не подходит для импорта. Причина — в блоке ошибок ниже.")
    show_errors([str(error)])
    st.stop()

st.caption(f"Строк данных: {len(rows)}. Предпросмотр первых 20 строк; запись начнётся только после нажатия кнопки.")
st.dataframe(
    [{"Строка": row.line, **row.data} for row in rows[:20]],
    hide_index=True,
)
completed = st.session_state.get("request_import_result") is not None
if st.button("Импортировать", disabled=completed) and not completed:
    st.session_state.pop("request_import_failure", None)
    try:
        with st.spinner("Импортируем заявки…"):
            with psycopg.connect(**db_settings()) as conn:
                result = import_requests(conn, rows, employee["employee_id"], st.session_state.get("username"))
        st.session_state["request_import_result"] = result
        st.rerun()
    except ImportPermissionError as error:
        st.session_state["request_import_failure"] = str(error)
    except (psycopg.errors.UndefinedFunction, psycopg.errors.InsufficientPrivilege):
        st.session_state["request_import_failure"] = (
            "БД не подготовлена к импорту или у роли недостаточно прав. Выполните scripts/update_import.py."
        )
    except (psycopg.errors.DeadlockDetected, psycopg.errors.SerializationFailure):
        st.session_state["request_import_failure"] = "Конфликт транзакций: весь импорт отменён. Повторите попытку."
    except psycopg.OperationalError:
        st.session_state["request_import_failure"] = (
            "Связь с БД потеряна, результат импорта не подтверждён. Перед повтором проверьте список заявок."
        )
    except (KeyError, ValueError, psycopg.Error) as error:
        logging.getLogger(__name__).error(
            "Ошибка импорта (%s, SQLSTATE %s)", type(error).__name__, getattr(error, "sqlstate", None),
        )
        st.session_state["request_import_failure"] = "Не удалось завершить импорт. Изменения транзакции отменены."

result = st.session_state.get("request_import_result")
if result is not None:
    accepted, rejected = result["accepted"], result["rejected"]
    message = f"Принято заявок: {len(accepted)}. Отклонено строк: {len(rejected)}."
    if accepted:
        st.success(message)
        st.dataframe(
            accepted, hide_index=True,
            column_config={"line": "Строка", "inventory_number": "Инвентарный номер", "request_id": "Заявка"},
        )
    else:
        st.warning(message)
    show_errors([f"Строка {row['line']}: {row['reason']}" for row in rejected])
    st.caption("Результат сохранён: обновление страницы не повторяет импорт. Для новой загрузки уберите файл и выберите его снова.")
elif failure := st.session_state.get("request_import_failure"):
    st.warning("Импорт не завершён. Подробности — в блоке ошибок.")
    show_errors([failure])

st.caption("Сводка по категориям остаётся снимком: её можно обновить кнопкой на странице «Отчёты».")
