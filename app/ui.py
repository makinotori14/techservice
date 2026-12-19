"""Общие элементы интерфейса. Здесь нет соединений и выполнения SQL."""

import streamlit as st

if __package__:
    from .api_client import ApiError, ApiPage
else:
    from api_client import ApiError, ApiPage


def select_sort(columns, ascending=False):
    """Возвращает поле и направление, пригодные для параметров API."""
    field, direction = st.columns(2)
    label = field.selectbox("Сортировка", list(columns))
    ascending = direction.checkbox("По возрастанию", value=ascending)
    return columns[label], "asc" if ascending else "desc"


def works_rows(items):
    """Строки работ для таблицы с прежними русскими заголовками колонок."""
    return [
        {
            "Вид работы": row["work_kind"],
            "Описание": row["description"],
            "Минуты": row["duration_minutes"],
            "Дата записи": row["recorded_at"],
        }
        for row in items
    ]


def paginated_rows(fetch, key, scope):
    """Общая пагинация API, предпросмотра CSV и уже сохранённых результатов."""
    page_size = st.selectbox("Записей на странице", (10, 20, 50, 100), index=1, key=f"{key}_size")
    scope = (scope, page_size)
    page_state = f"{key}_page"
    if st.session_state.get(f"{key}_scope") != scope:
        st.session_state[f"{key}_scope"] = scope
        st.session_state[page_state] = 1
        st.session_state.pop(f"{key}_selection", None)

    try:
        result = fetch(st.session_state.get(page_state, 1), page_size)
        if result.page > result.total_pages:
            st.session_state.pop(f"{key}_selection", None)
            result = fetch(result.total_pages, page_size)
    except ApiError as error:
        st.error(str(error))
        st.stop()

    if not result.total:
        st.session_state[page_state] = 1
        st.session_state.pop(f"{key}_selection", None)
        st.caption("Всего записей — 0")
        return []

    page = result.page
    st.session_state[page_state] = page

    if result.total_pages == 1:
        st.caption(f"Страница 1 из 1 · Всего записей — {result.total}")
        return result.items

    def move_page(step):
        st.session_state[page_state] += step
        st.session_state.pop(f"{key}_selection", None)

    def jump_page():
        st.session_state[page_state] = st.session_state[f"{key}_jump"]
        st.session_state.pop(f"{key}_selection", None)

    back, number, summary, forward = st.columns([1, 1, 3, 1])
    back.button("Назад", key=f"{key}_back", on_click=move_page, args=(-1,), disabled=page == 1)
    st.session_state[f"{key}_jump"] = page
    number.number_input(
        "Номер страницы", min_value=1, max_value=result.total_pages, step=1,
        key=f"{key}_jump", on_change=jump_page, label_visibility="collapsed",
    )
    summary.caption(f"Страница {page} из {result.total_pages} · Всего записей — {result.total}")
    forward.button("Вперёд", key=f"{key}_next", on_click=move_page, args=(1,), disabled=page == result.total_pages)
    return result.items


def api_list(client, path, params, key):
    return paginated_rows(
        lambda page, size: client.get_page(path, params=params, page=page, page_size=size),
        key, (path, dict(params or {})),
    )


def local_list(items, key, scope=None):
    """Листает снимок в памяти, не выполняя повторных POST/импорта."""
    def fetch(page, size):
        start = (page - 1) * size
        return ApiPage(items[start:start + size], len(items), page, size)

    return paginated_rows(fetch, key, (scope, len(items)))


def api_choice(client, path, label, key, *, id_field="id", format_func=None,
               params=None, current_id=None, current=None, search_max_chars=255):
    """Выбор из одной страницы API; исходная связь при редактировании не теряется."""
    search = st.text_input(f"Поиск: {label}", key=f"{key}_search", max_chars=search_max_chars).strip()
    rows = api_list(client, path, dict(params or {}, search=search), key)
    records = {row[id_field]: row for row in rows}
    if current_id is not None and current_id not in records:
        # Отдельный GET нужен только для исходного значения, не для всего справочника.
        if current is None:
            try:
                current = client.get(f"{path}/{current_id}")
            except ApiError as error:
                st.error(str(error))
                st.stop()
        records[current_id] = current
    labels = {
        value: format_func(row) if format_func else row["name"]
        for value, row in records.items()
    }
    index = list(labels).index(current_id) if current_id in labels else None
    return st.selectbox(label, labels, index=index, format_func=labels.get, key=f"{key}_selection")
