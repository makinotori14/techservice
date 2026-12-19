"""Общие элементы интерфейса. Здесь нет соединений и выполнения SQL."""

import streamlit as st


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
