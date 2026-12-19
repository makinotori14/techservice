import streamlit as st

import session
from ui import api_choice, api_list


def save_change(api, action, message):
    try:
        action()
    except session.ApiError as error:
        session.report_error(error)
    else:
        st.session_state["reference_notice"] = message
        st.rerun()


def load_named_records(api, path):
    key = "reference_" + path.rsplit("/", 1)[-1].replace("-", "_")
    search = st.text_input("Поиск по названию", key=f"{key}_search").strip()
    return api_list(api, path, {"search": search}, key)


def name_form(key, label, action, max_chars, current=""):
    with st.form(key, clear_on_submit=not current):
        name = st.text_input(label, value=current, max_chars=max_chars).strip()
        submitted = st.form_submit_button(action)
    if submitted:
        if name:
            return name
        st.error("Укажите название.")
    return None


def select_named_record(records, label, key):
    if not records:
        st.info("Справочник пока пуст.")
        return None, None

    st.dataframe(records, column_order=("name",), column_config={"name": "Название"}, hide_index=True)
    names = {row["id"]: row["name"] for row in records}
    selected = st.selectbox(label, names, index=None, format_func=names.get, key=f"{key}_selection")
    return selected, names.get(selected)


def show_departments():
    with session.api_client() as api:
        records = load_named_records(api, "/references/departments")
        if records is None:
            return
        department_id, current = select_named_record(records, "Подразделение для изменения", "reference_departments")
        if name := name_form("department_add", "Название подразделения", "Добавить подразделение", 120):
            save_change(
                api, lambda: api.post("/references/departments", json={"name": name}),
                "Подразделение добавлено.",
            )
        if current is None:
            return
        if name := name_form(f"department_edit_{department_id}", "Новое название подразделения", "Сохранить подразделение", 120, current):
            save_change(
                api, lambda: api.put(f"/references/departments/{department_id}", json={"name": name}),
                "Подразделение сохранено.",
            )
        if st.button("Удалить подразделение"):
            save_change(
                api, lambda: api.delete(f"/references/departments/{department_id}"),
                "Подразделение удалено.",
            )


def room_form(key, action, current=None):
    current = current or {}
    with st.form(key, clear_on_submit=not current):
        building = st.text_input("Здание", current.get("building", ""), max_chars=100).strip()
        room_number = st.text_input("Номер кабинета", current.get("room_number", ""), max_chars=30).strip()
        submitted = st.form_submit_button(action)
    if submitted:
        if building and room_number:
            return building, room_number
        st.error("Укажите здание и номер кабинета.")
    return None


def show_rooms():
    with session.api_client() as api:
        search = st.text_input("Здание или кабинет", key="reference_rooms_search").strip()
        records = api_list(api, "/references/rooms", {"search": search}, "reference_rooms")
        if records:
            st.dataframe(
                records, column_order=("building", "room_number"),
                column_config={"building": "Здание", "room_number": "Кабинет"}, hide_index=True,
            )
        else:
            st.info("Справочник пока пуст.")

        if location := room_form("room_add", "Добавить кабинет"):
            save_change(
                api, lambda: api.post("/references/rooms", json={"building": location[0], "room_number": location[1]}),
                "Кабинет добавлен.",
            )
        if not records:
            return

        rooms = {row["room_id"]: row for row in records}
        descriptions = {key: f"{row['building']}, каб. {row['room_number']}" for key, row in rooms.items()}
        room_id = st.selectbox("Кабинет для изменения", descriptions, index=None, format_func=descriptions.get, key="reference_rooms_selection")
        if room_id not in rooms:
            return
        if location := room_form(f"room_edit_{room_id}", "Сохранить кабинет", rooms[room_id]):
            save_change(
                api, lambda: api.put(
                    f"/references/rooms/{room_id}",
                    json={"building": location[0], "room_number": location[1]},
                ),
                "Кабинет сохранён.",
            )
        if st.button("Удалить кабинет"):
            save_change(api, lambda: api.delete(f"/references/rooms/{room_id}"), "Кабинет удалён.")


def show_equipment_types():
    with session.api_client() as api:
        records = load_named_records(api, "/references/equipment-types")
        if records is None:
            return
        type_id, current = select_named_record(records, "Вид для изменения", "reference_equipment_types")
        if name := name_form("type_add", "Название вида", "Добавить вид", 100):
            save_change(
                api, lambda: api.post("/references/equipment-types", json={"name": name}),
                "Вид оборудования добавлен.",
            )
        if current is None:
            return
        if name := name_form(f"type_edit_{type_id}", "Новое название вида", "Сохранить вид", 100, current):
            save_change(
                api, lambda: api.put(f"/references/equipment-types/{type_id}", json={"name": name}),
                "Вид оборудования сохранён.",
            )
        if st.button("Удалить вид"):
            save_change(
                api, lambda: api.delete(f"/references/equipment-types/{type_id}"),
                "Вид оборудования удалён.",
            )


def show_fault_categories():
    with session.api_client() as api:
        records = load_named_records(api, "/references/fault-categories")
        if records is None:
            return
        category_id, current = select_named_record(records, "Категория для изменения", "reference_fault_categories")
        if name := name_form("category_add", "Название категории", "Добавить категорию", 120):
            save_change(
                api, lambda: api.post("/references/fault-categories", json={"name": name}),
                "Категория неисправности добавлена.",
            )
        if current is None:
            return
        if name := name_form(f"category_edit_{category_id}", "Новое название категории", "Сохранить категорию", 120, current):
            save_change(
                api, lambda: api.put(f"/references/fault-categories/{category_id}", json={"name": name}),
                "Категория неисправности сохранена.",
            )
        if st.button("Удалить категорию"):
            save_change(
                api, lambda: api.delete(f"/references/fault-categories/{category_id}"),
                "Категория неисправности удалена.",
            )


def valid_password(password):
    secret = (password or "").encode("utf-8")
    if not secret or len(secret) > 72:
        st.error("Введите пароль длиной от 1 до 72 байт в UTF-8.")
        return False
    return True


def employee_form(api, current=None):
    key = f"employee_edit_{current['employee_id']}" if current else "employee_add"
    current = current or {}
    department_id = api_choice(
        api, "/references/departments", "Подразделение", f"{key}_department",
        current_id=current.get("department_id"),
        current={"id": current.get("department_id"), "name": current.get("department")},
    )
    with st.form(key, clear_on_submit=not current):
        full_name = st.text_input("ФИО", current.get("full_name", ""), max_chars=180).strip()
        if current:
            st.text_input("Почта сотрудника", current["email"], disabled=True)
            st.caption("Почта используется для входа и после создания сотрудника не изменяется.")
        else:
            email = st.text_input("Почта сотрудника", max_chars=255).strip().lower()
        can_assign = st.checkbox("Право назначения", value=current.get("can_assign", False))
        can_repair = st.checkbox("Право ремонта", value=current.get("can_repair", False))
        is_active = st.checkbox("Сотрудник активен", value=current.get("is_active", True))
        if not current:
            password = st.text_input("Начальный пароль", type="password")
        submitted = st.form_submit_button("Сохранить сотрудника" if current else "Добавить сотрудника")

    if not submitted:
        return
    if not full_name or department_id is None:
        st.error("Укажите ФИО и подразделение сотрудника.")
        return
    profile = {
        "full_name": full_name,
        "department_id": department_id,
        "can_assign": can_assign,
        "can_repair": can_repair,
        "is_active": is_active,
    }
    if current:
        save_change(
            api, lambda: api.put(f"/employees/{current['employee_id']}", json=profile),
            "Сотрудник сохранён.",
        )
    elif not email:
        st.error("Укажите почту сотрудника.")
    elif valid_password(password):
        save_change(
            api, lambda: api.post("/employees", json=dict(profile, email=email, password=password)),
            "Сотрудник добавлен.",
        )


def show_employees():
    with session.api_client() as api:
        search = st.text_input("ФИО или почта", key="employees_search").strip()
        employees = api_list(api, "/employees", {"search": search}, "employees_list")
        # Это только проверка наличия подразделений, не ограничение вариантов выбора.
        probe = session.call(lambda: api.get_page("/references/departments", page=1, page_size=1))
        if probe is None:
            return
        departments = {row["id"]: row["name"] for row in probe.items}
        for department_id in {row["department_id"] for row in employees} - departments.keys():
            record = session.call(lambda value=department_id: api.get(f"/references/departments/{value}"))
            if record is None:
                return
            departments[department_id] = record["name"]

        if employees:
            rows = [
                dict(row, department=departments.get(row["department_id"], "—"))
                for row in employees
            ]
            st.dataframe(
                rows, column_order=("full_name", "email", "department", "can_assign", "can_repair", "is_active"),
                column_config={
                    "full_name": "ФИО", "email": "Почта", "department": "Подразделение",
                    "can_assign": "Право назначения", "can_repair": "Право ремонта", "is_active": "Активность",
                },
                hide_index=True,
            )

        if not departments:
            st.info("Сначала добавьте подразделение.")
            return
        with st.expander("Новый сотрудник"):
            employee_form(api)

        if not employees:
            return
        by_id = {row["employee_id"]: dict(row, department=departments.get(row["department_id"], "—")) for row in employees}
        labels = {key: f"{row['full_name']} · {row['email']}" for key, row in by_id.items()}
        employee_id = st.selectbox("Сотрудник для изменения", labels, index=None, format_func=labels.get, key="employees_list_selection")
        if employee_id not in by_id:
            return
        employee_form(api, by_id[employee_id])

        with st.form(f"employee_password_{employee_id}", clear_on_submit=True):
            password = st.text_input("Новый пароль", type="password")
            submitted = st.form_submit_button("Установить новый пароль")
        if submitted and valid_password(password):
            save_change(
                api, lambda: api.put(f"/employees/{employee_id}/password", json={"password": password}),
                "Пароль сотрудника обновлён.",
            )


if not st.session_state.get("employee", {}).get("can_assign"):
    st.error("Справочники доступны только активному диспетчеру.")
    st.stop()

st.title("Справочники")
notice_slot = st.empty()
if notice := st.session_state.pop("reference_notice", None):
    notice_slot.success(notice)

departments, rooms, types, categories, employees = st.tabs(
    ["Подразделения", "Кабинеты", "Виды оборудования", "Категории неисправностей", "Сотрудники"],
    key="reference_tabs", on_change="rerun",
)
if departments.open:
    with departments:
        show_departments()
if rooms.open:
    with rooms:
        show_rooms()
if types.open:
    with types:
        show_equipment_types()
if categories.open:
    with categories:
        show_fault_categories()
if employees.open:
    with employees:
        show_employees()
