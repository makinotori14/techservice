import streamlit as st

import session
from ui import api_choice, api_list


def save_change(action, message):
    try:
        action()
    except session.ApiError as error:
        session.report_error(error)
    else:
        st.session_state["reference_notice"] = message
        st.rerun()


def name_form(key, label, action, max_chars, current=""):
    with st.form(key, clear_on_submit=not current):
        name = st.text_input(label, value=current, max_chars=max_chars).strip()
        submitted = st.form_submit_button(action)
    if submitted:
        if name:
            return name
        st.error("Укажите название.")
    return None


def show_named_reference(
    path, form_key, *, selection_label, name_label, action_name, messages, max_chars=120,
):
    key = "reference_" + path.replace("-", "_")
    path = f"/references/{path}"
    added_message, saved_message, deleted_message = messages
    with session.api_client() as api:
        search = st.text_input("Поиск по названию", key=f"{key}_search").strip()
        records = api_list(api, path, {"search": search}, key)
        names = {row["id"]: row["name"] for row in records}
        record_id = None
        if records:
            st.dataframe(records, column_order=("name",), column_config={"name": "Название"}, hide_index=True)
            record_id = st.selectbox(
                selection_label, names, index=None, format_func=names.get, key=f"{key}_selection",
            )
        else:
            st.info("Справочник пока пуст.")

        if name := name_form(f"{form_key}_add", f"Название {name_label}", f"Добавить {action_name}", max_chars):
            save_change(lambda: api.post(path, json={"name": name}), added_message)

        current = names.get(record_id)
        if current is None:
            return
        record_path = f"{path}/{record_id}"
        if name := name_form(
            f"{form_key}_edit_{record_id}", f"Новое название {name_label}",
            f"Сохранить {action_name}", max_chars, current,
        ):
            save_change(lambda: api.put(record_path, json={"name": name}), saved_message)
        if st.button(f"Удалить {action_name}"):
            save_change(lambda: api.delete(record_path), deleted_message)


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
                lambda: api.post("/references/rooms", json={"building": location[0], "room_number": location[1]}),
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
                lambda: api.put(
                    f"/references/rooms/{room_id}",
                    json={"building": location[0], "room_number": location[1]},
                ),
                "Кабинет сохранён.",
            )
        if st.button("Удалить кабинет"):
            save_change(lambda: api.delete(f"/references/rooms/{room_id}"), "Кабинет удалён.")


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
            lambda: api.put(f"/employees/{current['employee_id']}", json=profile),
            "Сотрудник сохранён.",
        )
    elif not email:
        st.error("Укажите почту сотрудника.")
    elif valid_password(password):
        save_change(
            lambda: api.post("/employees", json=dict(profile, email=email, password=password)),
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
                lambda: api.put(f"/employees/{employee_id}/password", json={"password": password}),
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
        show_named_reference(
            "departments", "department", selection_label="Подразделение для изменения",
            name_label="подразделения", action_name="подразделение",
            messages=("Подразделение добавлено.", "Подразделение сохранено.", "Подразделение удалено."),
        )
if rooms.open:
    with rooms:
        show_rooms()
if types.open:
    with types:
        show_named_reference(
            "equipment-types", "type", selection_label="Вид для изменения",
            name_label="вида", action_name="вид", max_chars=100,
            messages=("Вид оборудования добавлен.", "Вид оборудования сохранён.", "Вид оборудования удалён."),
        )
if categories.open:
    with categories:
        show_named_reference(
            "fault-categories", "category", selection_label="Категория для изменения",
            name_label="категории", action_name="категорию",
            messages=("Категория неисправности добавлена.", "Категория неисправности сохранена.", "Категория неисправности удалена."),
        )
if employees.open:
    with employees:
        show_employees()
