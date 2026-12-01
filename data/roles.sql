-- Применяется scripts/setup_db.py после создания таблиц.
-- Имена роли и БД подставляются как SQL-идентификаторы, не как обычные строки.
-- Пароль задаётся скриптом из APP_DB_PASSWORD и не хранится здесь.

GRANT CONNECT ON DATABASE {database} TO {app_role};

REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE ALL PRIVILEGES ON SCHEMA public FROM {app_role};
GRANT USAGE ON SCHEMA public TO {app_role};

-- Повторный запуск восстанавливает явный набор прав на таблицы проекта.
REVOKE ALL PRIVILEGES ON TABLE
    public.departments, public.employees, public.rooms,
    public.equipment_types, public.equipment, public.fault_categories,
    public.repair_requests, public.request_participants,
    public.repair_works, public.repair_results
FROM {app_role};

GRANT SELECT ON TABLE
    public.departments, public.employees, public.rooms,
    public.equipment_types, public.equipment, public.fault_categories,
    public.repair_requests, public.request_participants,
    public.repair_works, public.repair_results
TO {app_role};

GRANT INSERT, UPDATE, DELETE ON TABLE
    public.departments, public.employees, public.rooms,
    public.equipment_types, public.equipment, public.fault_categories
TO {app_role};

GRANT USAGE ON SEQUENCE
    public.departments_department_id_seq,
    public.employees_employee_id_seq,
    public.rooms_room_id_seq,
    public.equipment_types_equipment_type_id_seq,
    public.equipment_equipment_id_seq,
    public.fault_categories_fault_category_id_seq
TO {app_role};

-- Запись заявок, участников, работ и результатов будет доступна
-- только через будущие бизнес-функции с отдельно выданным EXECUTE.
