CREATE TABLE departments (
    department_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name VARCHAR(120) NOT NULL UNIQUE,

    CONSTRAINT ck_departments_name CHECK (name ~ '[^[:space:]]')
);

CREATE TABLE employees (
    employee_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    department_id BIGINT NOT NULL
        REFERENCES departments (department_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    full_name VARCHAR(180) NOT NULL,
    email VARCHAR(255) NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    can_assign BOOLEAN NOT NULL DEFAULT FALSE,
    can_repair BOOLEAN NOT NULL DEFAULT FALSE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,

    CONSTRAINT ck_employees_full_name CHECK (full_name ~ '[^[:space:]]'),
    CONSTRAINT ck_employees_email CHECK (
        email = lower(email)
        AND email ~ '^[^[:space:]@]+@[^[:space:]@]+[.][^[:space:]@]+$'
    ),
    CONSTRAINT ck_employees_password_hash CHECK (password_hash ~ '[^[:space:]]')
);

CREATE TABLE rooms (
    room_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    building VARCHAR(100) NOT NULL,
    room_number VARCHAR(30) NOT NULL,

    CONSTRAINT uq_rooms_location UNIQUE (building, room_number),
    CONSTRAINT ck_rooms_building CHECK (building ~ '[^[:space:]]'),
    CONSTRAINT ck_rooms_number CHECK (room_number ~ '[^[:space:]]')
);

CREATE TABLE equipment_types (
    equipment_type_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name VARCHAR(100) NOT NULL UNIQUE,

    CONSTRAINT ck_equipment_types_name CHECK (name ~ '[^[:space:]]')
);

CREATE TABLE equipment (
    equipment_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    inventory_number VARCHAR(60) NOT NULL UNIQUE,
    equipment_type_id BIGINT NOT NULL
        REFERENCES equipment_types (equipment_type_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    room_id BIGINT NOT NULL
        REFERENCES rooms (room_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    model_name VARCHAR(180) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,

    CONSTRAINT ck_equipment_inventory_number CHECK (inventory_number ~ '[^[:space:]]'),
    CONSTRAINT ck_equipment_model_name CHECK (model_name ~ '[^[:space:]]')
);

CREATE TABLE fault_categories (
    fault_category_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name VARCHAR(120) NOT NULL UNIQUE,

    CONSTRAINT ck_fault_categories_name CHECK (name ~ '[^[:space:]]')
);

CREATE TABLE repair_requests (
    request_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    equipment_id BIGINT NOT NULL
        REFERENCES equipment (equipment_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    fault_category_id BIGINT NOT NULL
        REFERENCES fault_categories (fault_category_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    description TEXT NOT NULL,
    priority VARCHAR(10) NOT NULL DEFAULT 'MEDIUM',
    status VARCHAR(15) NOT NULL DEFAULT 'NEW',
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT ck_repair_requests_description CHECK (description ~ '[^[:space:]]'),
    CONSTRAINT ck_repair_requests_priority CHECK (priority IN ('LOW', 'MEDIUM', 'HIGH')),
    CONSTRAINT ck_repair_requests_status CHECK (
        status IN ('NEW', 'ASSIGNED', 'IN_PROGRESS', 'CLOSED', 'CANCELLED')
    )
);

CREATE UNIQUE INDEX uq_equipment_active_request
    ON repair_requests (equipment_id)
    WHERE status IN ('NEW', 'ASSIGNED', 'IN_PROGRESS');

-- Очередь активных заявок (Q1, «Диспетчерская»): отбор по активным
-- статусам с сортировкой по дате. Частичный индекс: содержит только
-- незавершённые заявки, поэтому не растёт вместе с историей
CREATE INDEX idx_requests_active_created_at
    ON repair_requests (created_at DESC)
    WHERE status IN ('NEW', 'ASSIGNED', 'IN_PROGRESS');

CREATE TABLE request_participants (
    request_id BIGINT NOT NULL
        REFERENCES repair_requests (request_id) ON DELETE CASCADE ON UPDATE RESTRICT,
    role_in_request VARCHAR(12) NOT NULL,
    employee_id BIGINT NOT NULL
        REFERENCES employees (employee_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (request_id, role_in_request),
    CONSTRAINT ck_request_participants_role CHECK (
        role_in_request IN ('REPORTER', 'DISPATCHER', 'TECHNICIAN')
    )
);

-- Выборка участий сотрудника (Q2, «Мои заявки», «Мои ремонты»):
-- внешний ключ без индекса даёт полный просмотр на каждую заявку
CREATE INDEX idx_request_participants_employee_id
    ON request_participants (employee_id);

CREATE TABLE repair_works (
    work_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    request_id BIGINT NOT NULL
        REFERENCES repair_requests (request_id) ON DELETE CASCADE ON UPDATE RESTRICT,
    work_kind VARCHAR(20) NOT NULL,
    description TEXT NOT NULL,
    duration_minutes INTEGER NOT NULL,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT ck_repair_works_kind CHECK (work_kind IN ('DIAGNOSTICS', 'REPAIR', 'TEST')),
    CONSTRAINT ck_repair_works_description CHECK (description ~ '[^[:space:]]'),
    CONSTRAINT ck_repair_works_duration CHECK (duration_minutes > 0)
);

-- Работы по заявке (Q5, сводка mv_category_summary, проверка наличия работ
-- при закрытии в complete_request): индекс внешнего ключа
CREATE INDEX idx_repair_works_request_id
    ON repair_works (request_id);

CREATE TABLE repair_results (
    request_id BIGINT PRIMARY KEY
        REFERENCES repair_requests (request_id) ON DELETE CASCADE ON UPDATE RESTRICT,
    outcome VARCHAR(10) NOT NULL,
    conclusion TEXT NOT NULL,
    completed_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT ck_repair_results_outcome CHECK (outcome IN ('SUCCESS', 'FAILURE')),
    CONSTRAINT ck_repair_results_conclusion CHECK (conclusion ~ '[^[:space:]]')
);
