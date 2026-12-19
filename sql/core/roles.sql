GRANT CONNECT ON DATABASE {database} TO {app_role};
GRANT TEMPORARY ON DATABASE {database} TO {app_role};

REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE ALL PRIVILEGES ON SCHEMA public FROM {app_role};
GRANT USAGE ON SCHEMA public TO {app_role};

REVOKE ALL PRIVILEGES ON TABLE public.auth_sessions FROM {app_role};
GRANT SELECT, INSERT, DELETE ON TABLE public.auth_sessions TO {app_role};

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

GRANT INSERT, UPDATE ON TABLE
    public.departments, public.employees, public.rooms,
    public.equipment_types, public.equipment, public.fault_categories
TO {app_role};

GRANT DELETE ON TABLE
    public.departments, public.rooms, public.equipment_types, public.fault_categories
TO {app_role};

GRANT USAGE ON SEQUENCE
    public.departments_department_id_seq,
    public.employees_employee_id_seq,
    public.rooms_room_id_seq,
    public.equipment_types_equipment_type_id_seq,
    public.equipment_equipment_id_seq,
    public.fault_categories_fault_category_id_seq
TO {app_role};

-- Приложение читает журналы, а аудит записывают триггеры.
GRANT SELECT ON TABLE
    public.audit_log, public.request_status_history
TO {app_role};

-- Аналитические представления и сводка по категориям: только чтение
GRANT SELECT ON TABLE
    public.v_request_card, public.v_request_workload, public.mv_category_summary
TO {app_role};

-- Изменение жизненного цикла заявок только через бизнес-функции
REVOKE ALL ON FUNCTION
    public.create_request(BIGINT, BIGINT, BIGINT, TEXT, VARCHAR),
    public.create_request_as(BIGINT, BIGINT, BIGINT, BIGINT, TEXT, VARCHAR),
    public.assign_request(BIGINT, BIGINT, BIGINT),
    public.cancel_request(BIGINT, BIGINT),
    public.add_repair_work(BIGINT, BIGINT, VARCHAR, TEXT, INTEGER),
    public.complete_request(BIGINT, BIGINT, VARCHAR, TEXT),
    public.refresh_category_summary()
FROM PUBLIC;

GRANT EXECUTE ON FUNCTION
    public.create_request(BIGINT, BIGINT, BIGINT, TEXT, VARCHAR),
    public.create_request_as(BIGINT, BIGINT, BIGINT, BIGINT, TEXT, VARCHAR),
    public.assign_request(BIGINT, BIGINT, BIGINT),
    public.cancel_request(BIGINT, BIGINT),
    public.add_repair_work(BIGINT, BIGINT, VARCHAR, TEXT, INTEGER),
    public.complete_request(BIGINT, BIGINT, VARCHAR, TEXT),
    public.refresh_category_summary()
TO {app_role};
