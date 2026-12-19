import streamlit as st

from db import query_db, query_page
from ui import list_order


def equipment_form(type_names, room_names, current=None):
    form_key = f"equipment_edit_{current['equipment_id']}" if current else "equipment_create"
    current = current or {}
    type_id = current.get("equipment_type_id")
    room_id = current.get("room_id")
    with st.form(form_key, clear_on_submit=not current):
        inventory = st.text_input(
            "Инвентарный номер", current.get("inventory_number", ""), max_chars=60
        ).strip()
        model = st.text_input("Модель", current.get("model_name", ""), max_chars=180).strip()
        type_id = st.selectbox(
            "Вид", type_names, format_func=type_names.get,
            index=list(type_names).index(type_id) if type_id in type_names else None,
        )
        room_id = st.selectbox(
            "Кабинет", room_names, format_func=room_names.get,
            index=list(room_names).index(room_id) if room_id in room_names else None,
        )
        active = st.checkbox("Оборудование активно", value=current.get("is_active", True))
        submitted = st.form_submit_button("Сохранить оборудование" if current else "Добавить оборудование")

    if not submitted:
        return
    if not inventory or not model or type_id not in type_names or room_id not in room_names:
        st.error("Укажите инвентарный номер, модель, вид оборудования и кабинет.")
        return

    values = (inventory, model, type_id, room_id, active)
    if current:
        saved = query_db(
            """
            UPDATE equipment SET inventory_number = %s, model_name = %s,
                                 equipment_type_id = %s, room_id = %s, is_active = %s
            WHERE equipment_id = %s RETURNING equipment_id
            """,
            (*values, current["equipment_id"]), dispatcher_only=True,
        )
    else:
        saved = query_db(
            """
            INSERT INTO equipment (inventory_number, model_name, equipment_type_id, room_id, is_active)
            VALUES (%s, %s, %s, %s, %s) RETURNING equipment_id
            """,
            values, dispatcher_only=True,
        )

    if saved:
        st.session_state["equipment_notice"] = "Оборудование сохранено."
        st.rerun()
    if saved == []:
        st.error("Оборудование больше не существует. Обновите каталог.")


def manage_equipment(type_names, equipment):
    rooms = query_db("SELECT room_id, building, room_number FROM rooms ORDER BY building, room_number")
    if rooms is None:
        return
    if not rooms or not type_names:
        st.info("Для управления оборудованием добавьте виды и кабинеты в справочниках.")
        return

    room_names = {row["room_id"]: f"{row['building']}, каб. {row['room_number']}" for row in rooms}
    with st.expander("Новое оборудование"):
        equipment_form(type_names, room_names)

    if not equipment:
        return
    items = {row["equipment_id"]: f"{row['inventory_number']} · {row['model_name']}" for row in equipment}
    equipment_id = st.selectbox(
        "Оборудование для изменения", items, index=None,
        format_func=items.get, key="equipment_list_selection",
    )
    if equipment_id in items:
        selected = query_db(
            """
            SELECT equipment_id, inventory_number, model_name, equipment_type_id, room_id, is_active
            FROM equipment WHERE equipment_id = %s
            """,
            (equipment_id,),
        )
        if selected:
            equipment_form(type_names, room_names, selected[0])
        elif selected == []:
            st.info("Оборудование больше не существует. Обновите каталог.")


st.title("Оборудование")
st.page_link("pages/requests.py", label="Подать заявку на ремонт")
if notice := st.session_state.pop("equipment_notice", None):
    st.success(notice)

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
if equipment:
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
else:
    st.info("Оборудование по выбранным условиям не найдено.")

if st.session_state.get("employee", {}).get("can_assign"):
    st.subheader("Управление оборудованием")
    manage_equipment(type_names, equipment)
