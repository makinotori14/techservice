"""Общие элементы интерфейса. Здесь нет соединений и выполнения SQL."""

import streamlit as st

if __package__:
    from .api_client import ApiError
else:
    from api_client import ApiError


def select_sort(columns, ascending=False):
    """Возвращает поле и направление, пригодные для параметров API."""
    field, direction = st.columns(2)
    label = field.selectbox("Сортировка", list(columns))
    ascending = direction.checkbox("По возрастанию", value=ascending)
    return columns[label], "asc" if ascending else "desc"


def list_order(columns, id_column, ascending=False):
    """Совместимый SQL ORDER BY для ещё не переведённых на API страниц."""
    column, direction = select_sort(columns, ascending=ascending)
    order = direction.upper()
    if column == id_column:
        return f"{column} {order}"
    return f"{column} {order}, {id_column} {order}"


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


def api_list(client, path, params, key):
    """Страница списка через API с прежним интерфейсом пагинации.

    Возвращает элементы страницы. Смена фильтров, сортировки или размера
    страницы сбрасывает номер и выбранную запись; за последней страницей
    список автоматически возвращается на последнюю непустую.
    """
    page_size = st.selectbox("Записей на странице", (10, 20, 50), index=1, key=f"{key}_size")
    scope = (path, params, page_size)
    page_state = f"{key}_page"
    if st.session_state.get(f"{key}_scope") != scope:
        st.session_state[f"{key}_scope"] = scope
        st.session_state[page_state] = 1
        st.session_state.pop(f"{key}_selection", None)

    def fetch(page):
        return client.get_page(path, params=params, page=page, page_size=page_size)

    try:
        result = fetch(st.session_state.get(page_state, 1))
        if not result.items and result.page > 1 and result.total:
            st.session_state[page_state] = result.total_pages
            result = fetch(result.total_pages)
    except ApiError as error:
        st.error(str(error))
        st.stop()

    if not result.total:
        st.caption("Всего записей — 0")
        return []

    page = result.page
    st.session_state[page_state] = page

    def move_page(step):
        st.session_state[page_state] += step
        st.session_state.pop(f"{key}_selection", None)

    back, summary, forward = st.columns([1, 3, 1])
    back.button("Назад", key=f"{key}_back", on_click=move_page, args=(-1,), disabled=page == 1)
    summary.caption(f"Страница {page} из {result.total_pages} · Всего записей — {result.total}")
    forward.button("Вперёд", key=f"{key}_next", on_click=move_page, args=(1,), disabled=page == result.total_pages)
    return result.items

