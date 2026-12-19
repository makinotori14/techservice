import hashlib

import streamlit as st

import session
from api_client import ApiPage
from request_import import MAX_FILE_BYTES
from ui import local_list, paginated_rows


def show_errors(errors):
    if errors:
        with st.expander(f"Ошибки импорта ({len(errors)})", expanded=False):
            rows = local_list(
                [{"message": error} for error in errors], "import_errors",
                scope=st.session_state.get("request_import_file"),
            )
            for row in rows:
                st.error(row["message"])


def clear_import():
    for key in list(st.session_state):
        if key.startswith(("request_import_", "import_preview_", "import_accepted_", "import_errors_")) and key != "request_import_submit":
            st.session_state.pop(key, None)


if not st.session_state.get("employee", {}).get("can_assign"):
    st.error("Импорт заявок доступен только активному диспетчеру.")
    st.stop()

st.title("Импорт заявок")
st.write("Скачайте шаблон, заполните его и загрузите CSV-файл.")
st.caption("CSV в UTF-8, разделитель — точка с запятой (;). Не больше 5 МБ и 10 000 строк данных.")
st.caption("Пустой приоритет использует DEFAULT столбца БД. Сотрудники, оборудование и категории должны уже существовать.")

with session.api_client() as api:
    template = session.call(lambda: api.download("/imports/requests/template"))
if template is None:
    st.stop()
st.download_button(
    "Скачать шаблон",
    data=template,
    file_name="requests_example.csv",
    mime="text/csv",
)

uploaded_file = st.file_uploader("Загрузите CSV-файл", type=["csv"], max_upload_size=MAX_FILE_BYTES // (1024 * 1024))
if uploaded_file is None:
    clear_import()
    st.caption("Выбор файла сам по себе ничего не записывает в БД. Файл не сохраняется на диск.")
    st.stop()

content = uploaded_file.getvalue()
employee = st.session_state["employee"]
file_key = (employee["employee_id"], employee["email"], hashlib.sha256(content).hexdigest())
if st.session_state.get("request_import_file") != file_key:
    clear_import()
    st.session_state["request_import_file"] = file_key
    # Предпросмотр читает файл на сервере, но ничего не записывает в БД.
    try:
        with session.api_client() as api:
            preview = api.upload("/imports/requests/preview", content, filename=uploaded_file.name)
    except session.ApiError as error:
        st.session_state["request_import_failure"] = str(error)
    else:
        st.session_state["request_import_preview"] = preview
        st.session_state["request_import_preview_cache"] = {(1, 20): preview}

preview = st.session_state.get("request_import_preview")
failure = st.session_state.get("request_import_failure")
if preview is None:
    if failure:
        st.warning("Файл не подходит для импорта. Причина — в блоке ошибок ниже.")
        show_errors([failure])
    st.stop()

def preview_page(page, size):
    cache = st.session_state["request_import_preview_cache"]
    if (page, size) not in cache:
        with session.api_client() as api:
            cache[page, size] = api.upload(
                "/imports/requests/preview", content, filename=uploaded_file.name,
                params={"page": page, "page_size": size},
            )
    data = cache[page, size]
    return ApiPage(data["rows"], data["total"], page, size)


st.caption(f"Строк данных: {preview['total']}. Предпросмотр по страницам; запись начнётся только после нажатия кнопки.")
preview_rows = paginated_rows(preview_page, "import_preview", file_key)
st.dataframe(
    [{"Строка": row["line"], **row["data"]} for row in preview_rows],
    hide_index=True,
)
completed = st.session_state.get("request_import_result") is not None
if st.button("Импортировать", key="request_import_submit", disabled=completed) and not completed:
    try:
        with st.spinner("Импортируем заявки…"):
            with session.api_client() as api:
                result = api.upload("/imports/requests", content, filename=uploaded_file.name)
    except session.ApiError as error:
        message = str(error)
        if error.outcome_unknown:
            message += " Перед повтором проверьте список заявок: часть строк могла уже сохраниться."
        st.session_state["request_import_failure"] = message
        st.rerun()
    else:
        st.session_state["request_import_result"] = result
        st.rerun()

result = st.session_state.get("request_import_result")
if result is not None:
    accepted, rejected = result["accepted"], result["rejected"]
    message = f"Принято заявок: {len(accepted)}. Отклонено строк: {len(rejected)}."
    if accepted:
        st.success(message)
        st.dataframe(
            local_list(accepted, "import_accepted", scope=file_key), hide_index=True,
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
