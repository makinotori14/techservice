import bcrypt
import streamlit as st

from db import query_db


def save_change(statement, params, message):
    changed = query_db(statement, params, dispatcher_only=True)
    if changed:
        st.session_state["reference_notice"] = message
        st.rerun()
    if changed == []:
        st.error("Запись больше не существует. Обновите список.")


def name_form(key, label, action, max_chars, current=""):
    with st.form(key, clear_on_submit=not current):
        name = st.text_input(label, value=current, max_chars=max_chars).strip()
        submitted = st.form_submit_button(action)
    if submitted:
        if name:
            return name
        st.error("Укажите название.")
    return None


def select_named_record(records, label):
    if not records:
        st.info("Справочник пока пуст.")
        return None, None

    st.dataframe(records, column_order=("name",), column_config={"name": "Название"}, hide_index=True)
    names = {row["id"]: row["name"] for row in records}
    selected = st.selectbox(label, names, index=None, format_func=names.get)
    return selected, names.get(selected)


def show_departments():
    records = query_db("SELECT department_id AS id, name FROM departments ORDER BY name")
    if records is None:
        return
    department_id, current = select_named_record(records, "Подразделение для изменения")
    if name := name_form("department_add", "Название подразделения", "Добавить подразделение", 120):
        save_change(
            "INSERT INTO departments (name) VALUES (%s) RETURNING department_id",
            (name,), "Подразделение добавлено.",
        )
    if current is None:
        return
    if name := name_form(f"department_edit_{department_id}", "Новое название подразделения", "Сохранить подразделение", 120, current):
        save_change(
            "UPDATE departments SET name = %s WHERE department_id = %s RETURNING department_id",
            (name, department_id), "Подразделение сохранено.",
        )
    if st.button("Удалить подразделение"):
        save_change(
            "DELETE FROM departments WHERE department_id = %s RETURNING department_id",
            (department_id,), "Подразделение удалено.",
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
    records = query_db("SELECT room_id, building, room_number FROM rooms ORDER BY building, room_number")
    if records is None:
        return
    if records:
        st.dataframe(
            records, column_order=("building", "room_number"),
            column_config={"building": "Здание", "room_number": "Кабинет"}, hide_index=True,
        )
    else:
        st.info("Справочник пока пуст.")

    if location := room_form("room_add", "Добавить кабинет"):
        save_change(
            "INSERT INTO rooms (building, room_number) VALUES (%s, %s) RETURNING room_id",
            location, "Кабинет добавлен.",
        )
    if not records:
        return

    rooms = {row["room_id"]: row for row in records}
    descriptions = {key: f"{row['building']}, каб. {row['room_number']}" for key, row in rooms.items()}
    room_id = st.selectbox("Кабинет для изменения", descriptions, index=None, format_func=descriptions.get)
    if room_id not in rooms:
        return
    if location := room_form(f"room_edit_{room_id}", "Сохранить кабинет", rooms[room_id]):
        save_change(
            "UPDATE rooms SET building = %s, room_number = %s WHERE room_id = %s RETURNING room_id",
            (*location, room_id), "Кабинет сохранён.",
        )
    if st.button("Удалить кабинет"):
        save_change("DELETE FROM rooms WHERE room_id = %s RETURNING room_id", (room_id,), "Кабинет удалён.")


def show_equipment_types():
    records = query_db("SELECT equipment_type_id AS id, name FROM equipment_types ORDER BY name")
    if records is None:
        return
    type_id, current = select_named_record(records, "Вид для изменения")
    if name := name_form("type_add", "Название вида", "Добавить вид", 100):
        save_change(
            "INSERT INTO equipment_types (name) VALUES (%s) RETURNING equipment_type_id",
            (name,), "Вид оборудования добавлен.",
        )
    if current is None:
        return
    if name := name_form(f"type_edit_{type_id}", "Новое название вида", "Сохранить вид", 100, current):
        save_change(
            "UPDATE equipment_types SET name = %s WHERE equipment_type_id = %s RETURNING equipment_type_id",
            (name, type_id), "Вид оборудования сохранён.",
        )
    if st.button("Удалить вид"):
        save_change(
            "DELETE FROM equipment_types WHERE equipment_type_id = %s RETURNING equipment_type_id",
            (type_id,), "Вид оборудования удалён.",
        )


def show_fault_categories():
    records = query_db("SELECT fault_category_id AS id, name FROM fault_categories ORDER BY name")
    if records is None:
        return
    category_id, current = select_named_record(records, "Категория для изменения")
    if name := name_form("category_add", "Название категории", "Добавить категорию", 120):
        save_change(
            "INSERT INTO fault_categories (name) VALUES (%s) RETURNING fault_category_id",
            (name,), "Категория неисправности добавлена.",
        )
    if current is None:
        return
    if name := name_form(f"category_edit_{category_id}", "Новое название категории", "Сохранить категорию", 120, current):
        save_change(
            "UPDATE fault_categories SET name = %s WHERE fault_category_id = %s RETURNING fault_category_id",
            (name, category_id), "Категория неисправности сохранена.",
        )
    if st.button("Удалить категорию"):
        save_change(
            "DELETE FROM fault_categories WHERE fault_category_id = %s RETURNING fault_category_id",
            (category_id,), "Категория неисправности удалена.",
        )


def hash_password(password):
    secret = password.encode("utf-8")
    if not secret or len(secret) > 72:
        st.error("Введите пароль длиной от 1 до 72 байт в UTF-8.")
        return None
    return bcrypt.hashpw(secret, bcrypt.gensalt()).decode("ascii")


def employee_form(departments, current=None):
    key = f"employee_edit_{current['employee_id']}" if current else "employee_add"
    current = current or {}
    department_id = current.get("department_id")
    with st.form(key, clear_on_submit=not current):
        full_name = st.text_input("ФИО", current.get("full_name", ""), max_chars=180).strip()
        if current:
            st.text_input("Почта сотрудника", current["email"], disabled=True)
            st.caption("Почта используется для входа и после создания сотрудника не изменяется.")
        else:
            email = st.text_input("Почта сотрудника", max_chars=255).strip().lower()
        department_id = st.selectbox(
            "Подразделение", departments, format_func=departments.get,
            index=list(departments).index(department_id) if department_id in departments else None,
        )
        can_assign = st.checkbox("Право назначения", value=current.get("can_assign", False))
        can_repair = st.checkbox("Право ремонта", value=current.get("can_repair", False))
        is_active = st.checkbox("Сотрудник активен", value=current.get("is_active", True))
        if not current:
            password = st.text_input("Начальный пароль", type="password")
        submitted = st.form_submit_button("Сохранить сотрудника" if current else "Добавить сотрудника")

    if not submitted:
        return
    if not full_name or department_id not in departments:
        st.error("Укажите ФИО и подразделение сотрудника.")
        return
    profile = (full_name, department_id, can_assign, can_repair, is_active)
    if current:
        save_change(
            """
            UPDATE employees SET full_name = %s, department_id = %s,
                                 can_assign = %s, can_repair = %s, is_active = %s
            WHERE employee_id = %s RETURNING employee_id
            """,
            (*profile, current["employee_id"]), "Сотрудник сохранён.",
        )
    elif not email:
        st.error("Укажите почту сотрудника.")
    elif password_hash := hash_password(password):
        save_change(
            """
            INSERT INTO employees (email, full_name, department_id, can_assign, can_repair, is_active, password_hash)
            VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING employee_id
            """,
            (email, *profile, password_hash), "Сотрудник добавлен.",
        )


def show_employees():
    employees = query_db(
        """
        SELECT e.employee_id, e.full_name, e.email, e.department_id, d.name AS department,
               e.can_assign, e.can_repair, e.is_active
        FROM employees e JOIN departments d ON d.department_id = e.department_id
        ORDER BY e.full_name, e.employee_id
        """
    )
    if employees is None:
        return
    if employees:
        st.dataframe(
            employees, column_order=("full_name", "email", "department", "can_assign", "can_repair", "is_active"),
            column_config={
                "full_name": "ФИО", "email": "Почта", "department": "Подразделение",
                "can_assign": "Право назначения", "can_repair": "Право ремонта", "is_active": "Активность",
            },
            hide_index=True,
        )

    records = query_db("SELECT department_id, name FROM departments ORDER BY name")
    if records is None:
        return
    if not records:
        st.info("Сначала добавьте подразделение.")
        return
    departments = {row["department_id"]: row["name"] for row in records}
    with st.expander("Новый сотрудник"):
        employee_form(departments)

    if not employees:
        return
    by_id = {row["employee_id"]: row for row in employees}
    labels = {key: f"{row['full_name']} · {row['email']}" for key, row in by_id.items()}
    employee_id = st.selectbox("Сотрудник для изменения", labels, index=None, format_func=labels.get)
    if employee_id not in by_id:
        return
    employee_form(departments, by_id[employee_id])

    with st.form(f"employee_password_{employee_id}", clear_on_submit=True):
        password = st.text_input("Новый пароль", type="password")
        submitted = st.form_submit_button("Установить новый пароль")
    if submitted and (password_hash := hash_password(password)):
        save_change(
            "UPDATE employees SET password_hash = %s WHERE employee_id = %s RETURNING employee_id",
            (password_hash, employee_id), "Пароль сотрудника обновлён.",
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
