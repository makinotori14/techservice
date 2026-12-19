-- Непрозрачные API-сессии: в БД только SHA-256 случайного токена, не сам токен.
CREATE TABLE IF NOT EXISTS public.auth_sessions (
    token_hash TEXT PRIMARY KEY CHECK (token_hash ~ '^[0-9a-f]{64}$'),
    employee_id BIGINT NOT NULL REFERENCES public.employees (employee_id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TIMESTAMPTZ NOT NULL,
    CHECK (expires_at > created_at)
);

CREATE INDEX IF NOT EXISTS idx_auth_sessions_expires_at ON public.auth_sessions (expires_at);
REVOKE ALL ON TABLE public.auth_sessions FROM PUBLIC;

-- Сброс пароля и отключение сотрудника отзывают все его API-сессии.
CREATE OR REPLACE FUNCTION public.invalidate_auth_sessions() RETURNS TRIGGER
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
BEGIN
    IF NEW.password_hash IS DISTINCT FROM OLD.password_hash OR NOT NEW.is_active THEN
        DELETE FROM public.auth_sessions WHERE employee_id = NEW.employee_id;
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION public.invalidate_auth_sessions() FROM PUBLIC;

CREATE OR REPLACE TRIGGER tr_employees_auth_sessions
AFTER UPDATE OF password_hash, is_active ON public.employees
FOR EACH ROW EXECUTE FUNCTION public.invalidate_auth_sessions();
