import streamlit as st

from db import list_order, query_db, query_page


st.title("Оборудование")
st.page_link("pages/requests.py", label="Подать заявку на ремонт")

types = query_db("SELECT equipment_type_id, name FROM equipment_types ORDER BY name")
if types is None:
    st.stop()
type_names = {row["equipment_type_id"]: row["name"] for row in types}
active_choices = {"Активно": True, "Неактивно": False}

search_column, type_column, active_column = st.columns(3)
search = search_column.text_input("Инвентарный номер или модель").strip()
equipment_type = type_column.selectbox(
    "Вид оборудования", type_names, index=None, placeholder="Все виды", format_func=type_names.get
)
activity = active_column.selectbox("Активность", active_choices, index=None, placeholder="Все состояния")
order_by = list_order(
    {"Инвентарный номер": "inventory_number", "ID оборудования": "equipment_id"},
    "equipment_id",
    ascending=True,
)

equipment = query_page(
    """
    SELECT e.equipment_id, e.inventory_number, e.model_name, t.name AS equipment_type,
           room.building, room.room_number,
           CASE WHEN e.is_active THEN 'Активно' ELSE 'Неактивно' END AS activity
    FROM equipment e
    JOIN equipment_types t ON t.equipment_type_id = e.equipment_type_id
    JOIN rooms room ON room.room_id = e.room_id
    WHERE (%(type)s::bigint IS NULL OR e.equipment_type_id = %(type)s)
      AND (%(active)s::boolean IS NULL OR e.is_active = %(active)s)
      AND (
          strpos(lower(e.inventory_number), lower(%(search)s)) > 0
          OR strpos(lower(e.model_name), lower(%(search)s)) > 0
      )
    """,
    {"type": equipment_type, "active": active_choices.get(activity), "search": search},
    order_by,
    "equipment_list",
)
if not equipment:
    st.info("Оборудование по выбранным условиям не найдено.")
    st.stop()

st.dataframe(
    equipment,
    column_config={
        "equipment_id": "ID",
        "inventory_number": "Инвентарный номер",
        "model_name": "Модель",
        "equipment_type": "Вид оборудования",
        "building": "Здание",
        "room_number": "Кабинет",
        "activity": "Активность",
    },
    hide_index=True,
    width="stretch",
)
