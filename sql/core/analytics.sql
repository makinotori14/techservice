-- Аналитические представления и сводка по категориям.
--
-- Два VIEW собирают карточку заявки и трудозатраты: страницы приложения и
-- отчёты читают готовые JOIN-ы вместо повторения их в каждом запросе.
-- MATERIALIZED VIEW хранит снимок сводки по категориям для быстрых
-- повторных чтений; снимок обновляется функцией refresh_category_summary,
-- время обновления видно в колонке refreshed_at (now() переоценивается
-- при каждом REFRESH).

-- Карточка заявки: оборудование, место установки, участники, результат
-- и длительность закрытых заявок в часах. Неназначенные заявки и заявки
-- без результата включаются через LEFT JOIN
CREATE VIEW public.v_request_card AS
SELECT r.request_id,
       r.status,
       r.priority,
       r.description,
       r.created_at,
       e.inventory_number,
       e.model_name,
       t.name AS equipment_type,
       rm.building,
       rm.room_number,
       c.name AS category,
       reporter.employee_id AS reporter_id,
       reporter.full_name AS reporter,
       dispatcher.employee_id AS dispatcher_id,
       dispatcher.full_name AS dispatcher,
       tech.employee_id AS technician_id,
       tech.full_name AS technician,
       res.outcome,
       res.conclusion,
       res.completed_at,
       CASE WHEN res.completed_at IS NOT NULL
            THEN round(EXTRACT(epoch FROM (res.completed_at - r.created_at)) / 3600.0, 1)
       END AS close_hours
FROM repair_requests r
JOIN equipment e ON e.equipment_id = r.equipment_id
JOIN equipment_types t ON t.equipment_type_id = e.equipment_type_id
JOIN rooms rm ON rm.room_id = e.room_id
JOIN fault_categories c ON c.fault_category_id = r.fault_category_id
LEFT JOIN request_participants pr
    ON pr.request_id = r.request_id AND pr.role_in_request = 'REPORTER'
LEFT JOIN employees reporter ON reporter.employee_id = pr.employee_id
LEFT JOIN request_participants pd
    ON pd.request_id = r.request_id AND pd.role_in_request = 'DISPATCHER'
LEFT JOIN employees dispatcher ON dispatcher.employee_id = pd.employee_id
LEFT JOIN request_participants pt
    ON pt.request_id = r.request_id AND pt.role_in_request = 'TECHNICIAN'
LEFT JOIN employees tech ON tech.employee_id = pt.employee_id
LEFT JOIN repair_results res ON res.request_id = r.request_id;

-- Трудозатраты по заявкам: число работ, суммарная длительность и время
-- первой и последней работы; заявки без работ входят с нулями
CREATE VIEW public.v_request_workload AS
SELECT r.request_id,
       r.status,
       r.priority,
       r.created_at,
       c.name AS category,
       tech.full_name AS technician,
       count(w.work_id) AS works_count,
       COALESCE(sum(w.duration_minutes), 0) AS total_minutes,
       min(w.recorded_at) AS first_work_at,
       max(w.recorded_at) AS last_work_at
FROM repair_requests r
JOIN fault_categories c ON c.fault_category_id = r.fault_category_id
LEFT JOIN request_participants p
    ON p.request_id = r.request_id AND p.role_in_request = 'TECHNICIAN'
LEFT JOIN employees tech ON tech.employee_id = p.employee_id
LEFT JOIN repair_works w ON w.request_id = r.request_id
GROUP BY r.request_id, r.status, r.priority, r.created_at, c.name, tech.full_name;

-- Снимок сводки по категориям неисправностей: количество заявок по статусам,
-- средние трудозатраты и среднее время закрытия. refreshed_at - время
-- последнего REFRESH (материализованное представление пересчитывает now()
-- при каждом обновлении снимка)
CREATE MATERIALIZED VIEW public.mv_category_summary AS
SELECT c.fault_category_id,
       c.name AS category,
       count(r.request_id) AS requests_total,
       count(r.request_id) FILTER (WHERE r.status IN ('NEW', 'ASSIGNED', 'IN_PROGRESS')) AS requests_active,
       count(r.request_id) FILTER (WHERE r.status = 'CLOSED') AS requests_closed,
       count(r.request_id) FILTER (WHERE r.status = 'CANCELLED') AS requests_cancelled,
       count(res.request_id) FILTER (WHERE res.outcome = 'FAILURE') AS repairs_failed,
       COALESCE(round(avg(ws.total_minutes) FILTER (WHERE r.status = 'CLOSED'), 1), 0) AS avg_work_minutes,
       COALESCE(round(avg(EXTRACT(epoch FROM (res.completed_at - r.created_at)) / 3600.0)
                      FILTER (WHERE r.status = 'CLOSED'), 1), 0) AS avg_close_hours,
       now() AS refreshed_at
FROM fault_categories c
LEFT JOIN repair_requests r ON r.fault_category_id = c.fault_category_id
LEFT JOIN repair_results res ON res.request_id = r.request_id
LEFT JOIN (
    SELECT request_id, sum(duration_minutes) AS total_minutes
    FROM repair_works
    GROUP BY request_id
) ws ON ws.request_id = r.request_id
GROUP BY c.fault_category_id, c.name;

-- Уникальный индекс сводки: позволяет позже обновлять её без блокировки
-- читателей (REFRESH MATERIALIZED VIEW CONCURRENTLY) и ускоряет чтение
CREATE UNIQUE INDEX uq_mv_category_summary
    ON public.mv_category_summary (fault_category_id);

-- Обновление снимка сводки. Владелец представления - администратор БД,
-- поэтому роль приложения обновляет его только через эту функцию
CREATE FUNCTION public.refresh_category_summary() RETURNS TIMESTAMPTZ
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
BEGIN
    REFRESH MATERIALIZED VIEW public.mv_category_summary;
    RETURN (SELECT min(refreshed_at) FROM public.mv_category_summary);
END;
$$;
