import streamlit as st

import session
from ui import api_list, select_sort


def reference_options(api, path, key_name, label_format):
    """Справочник целиком (до 100 записей) в виде {id: подпись}."""
    page = session.call(lambda: api.get_page(path, page=1, page_size=100))
    if page is None:
        return None
    if page.total > len(page.items):
        st.caption(f"Показаны первые {len(page.items)} записей из {page.total}.")
    return {row[key_name]: label_format(row) for row in page.items}


def equipment_form(api, type_names, room_names, current=None):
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

    body = {
        "inventory_number": inventory,
        "model_name": model,
        "equipment_type_id": type_id,
        "room_id": room_id,
        "is_active": active,
    }
    if current:
        saved = session.call(
            lambda: api.put(f"/equipment/{current['equipment_id']}", json=body)
        )
    else:
        saved = session.call(lambda: api.post("/equipment", json=body))

    if saved:
        st.session_state["equipment_notice"] = "Оборудование сохранено."
        st.rerun()


def manage_equipment(api, type_names, equipment):
    room_names = reference_options(api, "/references/rooms", "room_id",
                                   lambda row: f"{row['building']}, каб. {row['room_number']}")
    if room_names is None:
        return
    if not room_names or not type_names:
        st.info("Для управления оборудованием добавьте виды и кабинеты в справочниках.")
        return

    with st.expander("Новое оборудование"):
        equipment_form(api, type_names, room_names)

    if not equipment:
        return
    items = {row["equipment_id"]: f"{row['inventory_number']} · {row['model_name']}" for row in equipment}
    equipment_id = st.selectbox(
        "Оборудование для изменения", items, index=None,
        format_func=items.get, key="equipment_list_selection",
    )
    if equipment_id in items:
        selected = session.call(lambda: api.get(f"/equipment/{equipment_id}"))
        if selected:
            equipment_form(api, type_names, room_names, selected)
        elif selected == []:
            st.info("Оборудование больше не существует. Обновите каталог.")


st.title("Оборудование")
st.page_link("pages/requests.py", label="Подать заявку на ремонт")
if notice := st.session_state.pop("equipment_notice", None):
    st.success(notice)

with session.api_client() as api:
    types = session.call(lambda: api.get_page("/references/equipment-types", page=1, page_size=100).items)
if types is None:
    st.stop()
type_names = {row["id"]: row["name"] for row in types}
active_choices = {"Активно": True, "Неактивно": False}

search_column, type_column, active_column = st.columns(3)
search = search_column.text_input("Инвентарный номер или модель").strip()
equipment_type = type_column.selectbox(
    "Вид оборудования", type_names, index=None, placeholder="Все виды", format_func=type_names.get
)
activity = active_column.selectbox("Активность", active_choices, index=None, placeholder="Все состояния")
sort_by, direction = select_sort(
    {"Инвентарный номер": "inventory_number", "ID оборудования": "equipment_id"},
    ascending=True,
)
params = {
    "search": search,
    "equipment_type_id": equipment_type,
    "is_active": active_choices.get(activity),
    "sort_by": sort_by,
    "direction": direction,
}

with session.api_client() as api:
    equipment = api_list(api, "/equipment", params, "equipment_list")
if equipment:
    rows = [
        dict(row, activity="Активно" if row["is_active"] else "Неактивно")
        for row in equipment
    ]
    st.dataframe(
        rows,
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
    with session.api_client() as api:
        manage_equipment(api, type_names, equipment)
