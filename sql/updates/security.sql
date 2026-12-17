-- Общие настройки для чистой установки и обновления существующей БД.
ALTER FUNCTION public.fn_audit_row() SECURITY DEFINER;
ALTER FUNCTION public.fn_audit_row() SET search_path TO pg_catalog, public, pg_temp;
-- Штатные триггеры уже созданы владельцем. Роль приложения не может привязать
-- привилегированную функцию к своему триггеру, в том числе во временной таблице.
REVOKE EXECUTE ON FUNCTION public.fn_audit_row() FROM PUBLIC, {app_role};
REVOKE INSERT ON TABLE public.audit_log FROM {app_role};
REVOKE USAGE ON SEQUENCE public.audit_log_audit_id_seq FROM {app_role};
REVOKE DELETE ON TABLE public.employees, public.equipment FROM {app_role};

-- DETAIL может содержать целую отклонённую строку, а не только параметры.
ALTER ROLE {app_role} IN DATABASE {database} SET log_error_verbosity TO 'terse';
ALTER ROLE {app_role} IN DATABASE {database} SET log_parameter_max_length TO 0;
ALTER ROLE {app_role} IN DATABASE {database} SET log_parameter_max_length_on_error TO 0;
