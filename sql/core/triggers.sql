-- Аудит, история статусов и триггеры защиты данных.
--
-- Журналы (audit_log, request_status_history) - служебные таблицы, в состав
-- основных не входят. actor_id в обоих журналах хранится снимком, без FK:
-- журналы не должны зависеть от жизненного цикла справочника сотрудников.
-- Автор читается из GUC app.employee_id: бизнес-функции (functions.sql)
-- устанавливают его в начале операции, вне приложения (админ, загрузка данных)
-- автор остаётся NULL

CREATE TABLE audit_log (
    audit_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    table_name VARCHAR(63) NOT NULL,
    record_id BIGINT NOT NULL,
    operation VARCHAR(8) NOT NULL,
    actor_id BIGINT,
    old_data JSONB,
    new_data JSONB,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT ck_audit_log_operation CHECK (operation IN ('INSERT', 'UPDATE', 'DELETE'))
);

CREATE TABLE request_status_history (
    history_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    request_id BIGINT NOT NULL
        REFERENCES repair_requests (request_id) ON DELETE CASCADE ON UPDATE RESTRICT,
    from_status VARCHAR(15),
    to_status VARCHAR(15) NOT NULL,
    actor_id BIGINT,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Автор текущей операции из контекста транзакции; NULL, если не установлен
CREATE FUNCTION public.current_actor_id() RETURNS BIGINT
LANGUAGE plpgsql STABLE
SET search_path = public, pg_temp
AS $$
DECLARE
    v_setting TEXT;
BEGIN
    v_setting := current_setting('app.employee_id', TRUE);
    IF v_setting IS NULL OR v_setting = '' THEN
        RETURN NULL;
    END IF;
    RETURN v_setting::BIGINT;
END;
$$;

-- Аудит строк: тип операции, время, автор, данные до/после
-- Имя ключевой колонки передаётся аргументом триггера (TG_ARGV[0])
-- Для сотрудников пароль и его хеш в журнал не попадают
CREATE FUNCTION public.fn_audit_row() RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
    v_old JSONB;
    v_new JSONB;
BEGIN
    IF TG_OP IN ('UPDATE', 'DELETE') THEN
        v_old := to_jsonb(OLD);
    END IF;
    IF TG_OP IN ('INSERT', 'UPDATE') THEN
        v_new := to_jsonb(NEW);
    END IF;

    IF TG_TABLE_NAME = 'employees' THEN
        v_old := v_old - 'password_hash';
        v_new := v_new - 'password_hash';
    END IF;

    INSERT INTO audit_log (table_name, record_id, operation, actor_id, old_data, new_data)
    VALUES (
        TG_TABLE_NAME,
        (COALESCE(v_new->>TG_ARGV[0], v_old->>TG_ARGV[0]))::BIGINT,
        TG_OP,
        current_actor_id(),
        v_old,
        v_new
    );

    RETURN COALESCE(NEW, OLD);
END;
$$;

-- История состояний заявки: фиксируются только смены статуса (UPDATE)
-- Наполнение исторических данных вставляет заявки сразу в итоговом статусе,
-- поэтому автоматической записи в журнал нет. Генераторы явно сохраняют
-- исторические отмены; обычные переходы операций системы пишет этот триггер
CREATE FUNCTION public.fn_status_history() RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    INSERT INTO request_status_history (request_id, from_status, to_status, actor_id)
    VALUES (NEW.request_id, OLD.status, NEW.status, current_actor_id());

    RETURN NEW;
END;
$$;

-- Защита переходов статуса: NEW в ASSIGNED в IN_PROGRESS в CLOSED,
-- NEW в CANCELLED, терминальные состояния неизменяемы, оборудование заявки
-- не переносится на другую единицу
CREATE FUNCTION public.fn_request_transition() RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    IF NEW.equipment_id IS DISTINCT FROM OLD.equipment_id THEN
        RAISE EXCEPTION 'Оборудование заявки изменять нельзя (request_id=%)', OLD.request_id;
    END IF;

    IF NEW.status IS DISTINCT FROM OLD.status THEN
        IF OLD.status IN ('CLOSED', 'CANCELLED') THEN
            RAISE EXCEPTION 'Заявка в терминальном статусе % не изменяется (request_id=%)', OLD.status, OLD.request_id;
        END IF;

        IF (OLD.status, NEW.status) NOT IN (
            ('NEW', 'ASSIGNED'),
            ('NEW', 'CANCELLED'),
            ('ASSIGNED', 'IN_PROGRESS'),
            ('IN_PROGRESS', 'CLOSED')
        ) THEN
            RAISE EXCEPTION 'Недопустимый переход статуса: % в % (request_id=%)', OLD.status, NEW.status, OLD.request_id;
        END IF;
    END IF;

    RETURN NEW;
END;
$$;

-- Участники заявки неизменяемы, заявитель и роли фиксируются при создании
-- и назначении, удаление возможно только вместе с заявкой (CASCADE)
CREATE FUNCTION public.fn_participants_immutable() RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    RAISE EXCEPTION 'Участники заявки неизменяемы (request_id=%)', OLD.request_id;
END;
$$;

-- Работы, перелинковка на другую заявку запрещена, история закрытой и
-- отменённой заявки не редактируется
CREATE FUNCTION public.fn_work_guard() RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    IF NEW.request_id IS DISTINCT FROM OLD.request_id THEN
        RAISE EXCEPTION 'Работу нельзя перенести на другую заявку (work_id=%)', OLD.work_id;
    END IF;

    IF EXISTS (
        SELECT 1 FROM repair_requests r
        WHERE r.request_id = OLD.request_id AND r.status IN ('CLOSED', 'CANCELLED')
    ) THEN
        RAISE EXCEPTION 'История закрытой заявки неизменяема (request_id=%)', OLD.request_id;
    END IF;

    RETURN NEW;
END;
$$;

-- Результат ремонта фиксируется однократно и не изменяется
CREATE FUNCTION public.fn_result_immutable() RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    RAISE EXCEPTION 'Результат ремонта фиксируется однократно (request_id=%)', OLD.request_id;
END;
$$;

-- Триггеры аудита двух значимых сущностей, заявки и сотрудники
CREATE TRIGGER tr_repair_requests_audit
AFTER INSERT OR UPDATE OR DELETE ON repair_requests
FOR EACH ROW EXECUTE FUNCTION public.fn_audit_row('request_id');

CREATE TRIGGER tr_employees_audit
AFTER INSERT OR UPDATE OR DELETE ON employees
FOR EACH ROW EXECUTE FUNCTION public.fn_audit_row('employee_id');

-- История статусов заявки
CREATE TRIGGER tr_repair_requests_status_history
AFTER UPDATE OF status ON repair_requests
FOR EACH ROW
WHEN (OLD.status IS DISTINCT FROM NEW.status)
EXECUTE FUNCTION public.fn_status_history();

-- Триггеры защиты операций
CREATE TRIGGER tr_repair_requests_transition
BEFORE UPDATE ON repair_requests
FOR EACH ROW EXECUTE FUNCTION public.fn_request_transition();

CREATE TRIGGER tr_request_participants_immutable
BEFORE UPDATE ON request_participants
FOR EACH ROW EXECUTE FUNCTION public.fn_participants_immutable();

CREATE TRIGGER tr_repair_works_guard
BEFORE UPDATE ON repair_works
FOR EACH ROW EXECUTE FUNCTION public.fn_work_guard();

CREATE TRIGGER tr_repair_results_immutable
BEFORE UPDATE ON repair_results
FOR EACH ROW EXECUTE FUNCTION public.fn_result_immutable();
