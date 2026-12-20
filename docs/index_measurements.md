# Замер Q1, Q5 и выборки участий сотрудника до и после индексов

## Условия замера

- Запуск 17.12.2026 на PostgreSQL 18.7 (Debian 18.7-1.pgdg13+5) on x86_64-pc-linux-gnu, compiled by gcc (Debian 14.2.0-19) 14.2.0, 64-bit
- Стенд — отдельная БД с большим набором, подключение администратора.
- Объём данных: repair_requests 125 296, repair_works 348 423, request_participants 338 484, repair_results 103 466, equipment 25 000, employees 100, departments 5, rooms 30, equipment_types 5, fault_categories 3, request_status_history 15 097, audit_log 125 396
- Метод: EXPLAIN (ANALYZE, BUFFERS, TIMING OFF, SUMMARY ON), 5 прогонов, медиана Execution Time
- Это исторический замер до перехода на FastAPI. SQL прежних выборок сохранён в `scripts/measure_indexes.py` для сопоставимости; отчёт трудозатрат использует `app/reports_sql.py` (WORKLOAD_PERIOD).
- Чтение измеряется в одном снимке REPEATABLE READ до любых тестовых вставок. Количество строк сверяется до и после каждого EXPLAIN. В фазе «до» три индекса временно удаляются.
- Запись измеряется отдельно после чтения. Берётся медиана 5 вставок по 8000 работ без времени COMMIT и отката. Каждая вставка откатывается, счётчики сверяются до и после. Удаление индексов также откатывается, индексы сохраняются.

## Сводка (медиана, мс)

| Запрос | До | После | Ускорение |
|---|---:|---:|---:|
| Q1 | 6.76 | 0.35 | ×19.0 |
| Q5 (месяц) | 166.38 | 179.98 | ×0.9 |
| Q5 (весь период) | 1075.41 | 960.22 | ×1.1 |
| Q2+ | 32.94 | 23.69 | ×1.4 |

Стоимость записи (INSERT 8000 строк repair_works): до 60.2 мс, после 69.9 мс (накладные расходы индексов +16.1%).

## Объём индексов после создания

| Индекс | Размер |
|---|---:|
| idx_requests_active_created_at | 184 kB |
| idx_repair_works_request_id | 5064 kB |
| idx_request_participants_employee_id | 2304 kB |

## Планы до индексов

### Q1: Очередь диспетчера, первая страница (JOIN, фильтры, ORDER BY, LIMIT 20)

```
Limit  (cost=3995.10..4117.56 rows=20 width=1635) (actual rows=20.00 loops=1)
  Buffers: shared hit=2766
  ->  Nested Loop Left Join  (cost=3995.10..19522.53 rows=2536 width=1635) (actual rows=20.00 loops=1)
        Buffers: shared hit=2766
        ->  Nested Loop Left Join  (cost=3994.81..15775.58 rows=2238 width=1565) (actual rows=20.00 loops=1)
              Buffers: shared hit=2726
              ->  Nested Loop Left Join  (cost=3994.66..15703.78 rows=2238 width=1195) (actual rows=20.00 loops=1)
                    Buffers: shared hit=2708
                    ->  Nested Loop  (cost=3994.23..8711.68 rows=2238 width=1187) (actual rows=20.00 loops=1)
                          Buffers: shared hit=2638
                          ->  Nested Loop  (cost=3994.08..8655.16 rows=2238 width=937) (actual rows=20.00 loops=1)
                                Buffers: shared hit=2632
                                ->  Nested Loop  (cost=3993.93..8209.78 rows=2238 width=649) (actual rows=20.00 loops=1)
                                      Buffers: shared hit=2592
                                      ->  Gather Merge  (cost=3993.65..4758.62 rows=6712 width=133) (actual rows=20.00 loops=1)
                                            Workers Planned: 1
                                            Workers Launched: 1
                                            Buffers: shared hit=2532
                                            ->  Sort  (cost=2993.64..3003.51 rows=3948 width=133) (actual rows=211.00 loops=2)
                                                  Sort Key: r.created_at DESC, r.request_id DESC
                                                  Sort Method: quicksort  Memory: 1093kB
                                                  Buffers: shared hit=2532
                                                  Worker 0:  Sort Method: quicksort  Memory: 133kB
                                                  ->  Parallel Bitmap Heap Scan on repair_requests r  (cost=119.52..2757.81 rows=3948 width=133) (actual rows=3366.50 loops=2)
                                                        Recheck Cond: ((status)::text = ANY ('{NEW,ASSIGNED,IN_PROGRESS}'::text[]))
                                                        Heap Blocks: exact=2174
                                                        Buffers: shared hit=2487
                                                        Worker 0:  Heap Blocks: exact=273
                                                        ->  Bitmap Index Scan on uq_equipment_active_request  (cost=0.00..117.84 rows=6712 width=0) (actual rows=6733.00 loops=1)
                                                              Index Searches: 1
                                                              Buffers: shared hit=20
                                      ->  Index Scan using equipment_pkey on equipment e  (cost=0.28..0.51 rows=1 width=532) (actual rows=1.00 loops=20)
                                            Index Cond: (equipment_id = r.equipment_id)
                                            Filter: (strpos(lower((inventory_number)::text), ''::text) > 0)
                                            Index Searches: 20
                                            Buffers: shared hit=60
                                ->  Index Scan using rooms_pkey on rooms rm  (cost=0.14..0.20 rows=1 width=304) (actual rows=1.00 loops=20)
                                      Index Cond: (room_id = e.room_id)
                                      Index Searches: 20
                                      Buffers: shared hit=40
                          ->  Memoize  (cost=0.16..0.18 rows=1 width=266) (actual rows=1.00 loops=20)
                                Cache Key: r.fault_category_id
                                Cache Mode: logical
                                Hits: 17  Misses: 3  Evictions: 0  Overflows: 0  Memory Usage: 1kB
                                Buffers: shared hit=6
                                ->  Index Scan using fault_categories_pkey on fault_categories c  (cost=0.15..0.17 rows=1 width=266) (actual rows=1.00 loops=3)
                                      Index Cond: (fault_category_id = r.fault_category_id)
                                      Index Searches: 3
                                      Buffers: shared hit=6
                    ->  Index Scan using request_participants_pkey on request_participants assigned  (cost=0.42..3.12 rows=1 width=16) (actual rows=0.50 loops=20)
                          Index Cond: ((request_id = r.request_id) AND ((role_in_request)::text = 'TECHNICIAN'::text))
                          Index Searches: 20
                          Buffers: shared hit=70
              ->  Memoize  (cost=0.15..0.17 rows=1 width=386) (actual rows=0.50 loops=20)
                    Cache Key: assigned.employee_id
                    Cache Mode: logical
                    Hits: 10  Misses: 10  Evictions: 0  Overflows: 0  Memory Usage: 2kB
                    Buffers: shared hit=18
                    ->  Index Scan using employees_pkey on employees technician  (cost=0.14..0.16 rows=1 width=386) (actual rows=0.90 loops=10)
                          Index Cond: (employee_id = assigned.employee_id)
                          Index Searches: 9
                          Buffers: shared hit=18
        ->  Index Scan using repair_results_pkey on repair_results result  (cost=0.29..1.67 rows=1 width=78) (actual rows=0.00 loops=20)
              Index Cond: (request_id = r.request_id)
              Index Searches: 20
              Buffers: shared hit=40
Planning:
  Buffers: shared hit=28
Planning Time: 2.196 ms
Execution Time: 6.617 ms
```

### Q5 (месяц): Трудозатраты за самый загруженный месяц 2025-10-01 (VIEW v_request_workload)

```
Sort  (cost=59197.66..59258.64 rows=24393 width=720) (actual rows=8550.00 loops=1)
  Sort Key: v_request_workload.total_minutes DESC, v_request_workload.request_id
  Sort Method: quicksort  Memory: 1747kB
  Buffers: shared hit=22441 read=159 written=47
  InitPlan 1
    ->  Aggregate  (cost=24618.62..24618.63 rows=1 width=32) (actual rows=1.00 loops=1)
          Buffers: shared hit=11293 read=7
          ->  GroupAggregate  (cost=19154.63..24313.70 rows=24393 width=696) (actual rows=8550.00 loops=1)
                Group Key: r_1.request_id, c_1.name, tech_1.full_name
                Buffers: shared hit=11293 read=7
                ->  Incremental Sort  (cost=19154.63..23825.84 rows=24393 width=668) (actual rows=25207.00 loops=1)
                      Sort Key: r_1.request_id, c_1.name, tech_1.full_name
                      Presorted Key: r_1.request_id
                      Full-sort Groups: 760  Sort Method: quicksort  Average Memory: 29kB  Peak Memory: 29kB
                      Buffers: shared hit=11293 read=7
                      ->  Nested Loop Left Join  (cost=19154.16..23165.53 rows=24393 width=668) (actual rows=25207.00 loops=1)
                            Buffers: shared hit=11293 read=7
                            ->  Nested Loop  (cost=19154.00..22543.09 rows=24393 width=298) (actual rows=25207.00 loops=1)
                                  Buffers: shared hit=11263 read=7
                                  ->  Gather Merge  (cost=19153.85..21933.93 rows=24393 width=48) (actual rows=25207.00 loops=1)
                                        Workers Planned: 1
                                        Workers Launched: 1
                                        Buffers: shared hit=11257 read=7
                                        ->  Sort  (cost=18153.84..18189.71 rows=14349 width=48) (actual rows=12603.50 loops=2)
                                              Sort Key: r_1.request_id
                                              Sort Method: quicksort  Memory: 1280kB
                                              Buffers: shared hit=11257 read=7
                                              Worker 0:  Sort Method: quicksort  Memory: 1245kB
                                              ->  Parallel Hash Right Join  (cost=11561.96..17163.13 rows=14349 width=48) (actual rows=12603.50 loops=2)
                                                    Hash Cond: (p_1.request_id = r_1.request_id)
                                                    Buffers: shared hit=11249 read=7
                                                    ->  Parallel Seq Scan on request_participants p_1  (cost=0.00..5312.85 rows=63210 width=16) (actual rows=53297.00 loops=2)
                                                          Filter: ((role_in_request)::text = 'TECHNICIAN'::text)
                                                          Rows Removed by Filter: 115945
                                                          Buffers: shared hit=2824
                                                    ->  Parallel Hash  (cost=11434.91..11434.91 rows=10164 width=40) (actual rows=12603.50 loops=2)
                                                          Buckets: 32768  Batches: 1  Memory Usage: 2272kB
                                                          Buffers: shared hit=8425 read=7
                                                          ->  Parallel Hash Right Join  (cost=3754.05..11434.91 rows=10164 width=40) (actual rows=12603.50 loops=2)
                                                                Hash Cond: (w_1.request_id = r_1.request_id)
                                                                Buffers: shared hit=8425 read=7
                                                                ->  Parallel Seq Scan on repair_works w_1  (cost=0.00..7299.76 rows=145176 width=12) (actual rows=174211.50 loops=2)
                                                                      Buffers: shared hit=5841 read=7
                                                                ->  Parallel Hash  (cost=3689.55..3689.55 rows=5160 width=36) (actual rows=4275.00 loops=2)
                                                                      Buckets: 16384  Batches: 1  Memory Usage: 768kB
                                                                      Buffers: shared hit=2584
                                                                      ->  Parallel Seq Scan on repair_requests r_1  (cost=0.00..3689.55 rows=5160 width=36) (actual rows=4275.00 loops=2)
                                                                            Filter: ((created_at >= '2025-10-01'::date) AND (created_at < '2025-11-01'::date))
                                                                            Rows Removed by Filter: 58373
                                                                            Buffers: shared hit=2584
                                  ->  Memoize  (cost=0.16..0.18 rows=1 width=266) (actual rows=1.00 loops=25207)
                                        Cache Key: r_1.fault_category_id
                                        Cache Mode: logical
                                        Hits: 25204  Misses: 3  Evictions: 0  Overflows: 0  Memory Usage: 1kB
                                        Buffers: shared hit=6
                                        ->  Index Scan using fault_categories_pkey on fault_categories c_1  (cost=0.15..0.17 rows=1 width=266) (actual rows=1.00 loops=3)
                                              Index Cond: (fault_category_id = r_1.fault_category_id)
                                              Index Searches: 3
                                              Buffers: shared hit=6
                            ->  Memoize  (cost=0.15..0.17 rows=1 width=386) (actual rows=0.95 loops=25207)
                                  Cache Key: p_1.employee_id
                                  Cache Mode: logical
                                  Hits: 25191  Misses: 16  Evictions: 0  Overflows: 0  Memory Usage: 3kB
                                  Buffers: shared hit=30
                                  ->  Index Scan using employees_pkey on employees tech_1  (cost=0.14..0.16 rows=1 width=386) (actual rows=0.94 loops=16)
                                        Index Cond: (employee_id = p_1.employee_id)
                                        Index Searches: 15
                                        Buffers: shared hit=30
  ->  Subquery Scan on v_request_workload  (cost=19154.63..25045.49 rows=24393 width=720) (actual rows=8550.00 loops=1)
        Buffers: shared hit=17334 read=154 written=47
        ->  GroupAggregate  (cost=19154.63..24496.65 rows=24393 width=696) (actual rows=8550.00 loops=1)
              Group Key: r.request_id, c.name, tech.full_name
              Buffers: shared hit=11148 read=152 written=47
              ->  Incremental Sort  (cost=19154.63..23825.84 rows=24393 width=684) (actual rows=25207.00 loops=1)
                    Sort Key: r.request_id, c.name, tech.full_name
                    Presorted Key: r.request_id
                    Full-sort Groups: 760  Sort Method: quicksort  Average Memory: 29kB  Peak Memory: 29kB
                    Buffers: shared hit=11148 read=152 written=47
                    ->  Nested Loop Left Join  (cost=19154.16..23165.53 rows=24393 width=684) (actual rows=25207.00 loops=1)
                          Buffers: shared hit=11148 read=152 written=47
                          ->  Nested Loop  (cost=19154.00..22543.09 rows=24393 width=314) (actual rows=25207.00 loops=1)
                                Buffers: shared hit=11118 read=152 written=47
                                ->  Gather Merge  (cost=19153.85..21933.93 rows=24393 width=64) (actual rows=25207.00 loops=1)
                                      Workers Planned: 1
                                      Workers Launched: 1
                                      Buffers: shared hit=11112 read=152 written=47
                                      ->  Sort  (cost=18153.84..18189.71 rows=14349 width=64) (actual rows=12603.50 loops=2)
                                            Sort Key: r.request_id
                                            Sort Method: quicksort  Memory: 1470kB
                                            Buffers: shared hit=11112 read=152 written=47
                                            Worker 0:  Sort Method: quicksort  Memory: 1438kB
                                            ->  Parallel Hash Right Join  (cost=11561.96..17163.13 rows=14349 width=64) (actual rows=12603.50 loops=2)
                                                  Hash Cond: (p.request_id = r.request_id)
                                                  Buffers: shared hit=11104 read=152 written=47
                                                  ->  Parallel Seq Scan on request_participants p  (cost=0.00..5312.85 rows=63210 width=16) (actual rows=53297.00 loops=2)
                                                        Filter: ((role_in_request)::text = 'TECHNICIAN'::text)
                                                        Rows Removed by Filter: 115945
                                                        Buffers: shared hit=2824
                                                  ->  Parallel Hash  (cost=11434.91..11434.91 rows=10164 width=56) (actual rows=12603.50 loops=2)
                                                        Buckets: 32768  Batches: 1  Memory Usage: 2624kB
                                                        Buffers: shared hit=8280 read=152 written=47
                                                        ->  Parallel Hash Right Join  (cost=3754.05..11434.91 rows=10164 width=56) (actual rows=12603.50 loops=2)
                                                              Hash Cond: (w.request_id = r.request_id)
                                                              Buffers: shared hit=8280 read=152 written=47
                                                              ->  Parallel Seq Scan on repair_works w  (cost=0.00..7299.76 rows=145176 width=28) (actual rows=174211.50 loops=2)
                                                                    Buffers: shared hit=5696 read=152 written=47
                                                              ->  Parallel Hash  (cost=3689.55..3689.55 rows=5160 width=36) (actual rows=4275.00 loops=2)
                                                                    Buckets: 16384  Batches: 1  Memory Usage: 768kB
                                                                    Buffers: shared hit=2584
                                                                    ->  Parallel Seq Scan on repair_requests r  (cost=0.00..3689.55 rows=5160 width=36) (actual rows=4275.00 loops=2)
                                                                          Filter: ((created_at >= '2025-10-01'::date) AND (created_at < '2025-11-01'::date))
                                                                          Rows Removed by Filter: 58373
                                                                          Buffers: shared hit=2584
                                ->  Memoize  (cost=0.16..0.18 rows=1 width=266) (actual rows=1.00 loops=25207)
                                      Cache Key: r.fault_category_id
                                      Cache Mode: logical
                                      Hits: 25204  Misses: 3  Evictions: 0  Overflows: 0  Memory Usage: 1kB
                                      Buffers: shared hit=6
                                      ->  Index Scan using fault_categories_pkey on fault_categories c  (cost=0.15..0.17 rows=1 width=266) (actual rows=1.00 loops=3)
                                            Index Cond: (fault_category_id = r.fault_category_id)
                                            Index Searches: 3
                                            Buffers: shared hit=6
                          ->  Memoize  (cost=0.15..0.17 rows=1 width=386) (actual rows=0.95 loops=25207)
                                Cache Key: p.employee_id
                                Cache Mode: logical
                                Hits: 25191  Misses: 16  Evictions: 0  Overflows: 0  Memory Usage: 3kB
                                Buffers: shared hit=30
                                ->  Index Scan using employees_pkey on employees tech  (cost=0.14..0.16 rows=1 width=386) (actual rows=0.94 loops=16)
                                      Index Cond: (employee_id = p.employee_id)
                                      Index Searches: 15
                                      Buffers: shared hit=30
Planning:
  Buffers: shared hit=40
Planning Time: 0.975 ms
Execution Time: 166.376 ms
```

### Q5 (весь период): Трудозатраты за период 2025-01-06..2026-09-07 (VIEW v_request_workload)

```
Sort  (cost=471358.09..472228.97 rows=348353 width=720) (actual rows=125296.00 loops=1)
  Sort Key: v_request_workload.total_minutes DESC, v_request_workload.request_id
  Sort Method: external merge  Disk: 18640kB
  Buffers: shared hit=24731 read=1943, temp read=5235 written=5250
  InitPlan 1
    ->  Aggregate  (cost=104674.84..104674.85 rows=1 width=32) (actual rows=1.00 loops=1)
          Buffers: shared hit=11654 read=1683, temp read=1109 written=1113
          ->  GroupAggregate  (cost=47364.94..100320.43 rows=348353 width=696) (actual rows=125296.00 loops=1)
                Group Key: r_1.request_id, c_1.name, tech_1.full_name
                Buffers: shared hit=11654 read=1683, temp read=1109 written=1113
                ->  Incremental Sort  (cost=47364.94..93353.37 rows=348353 width=668) (actual rows=369052.00 loops=1)
                      Sort Key: r_1.request_id, c_1.name, tech_1.full_name
                      Presorted Key: r_1.request_id
                      Full-sort Groups: 11139  Sort Method: quicksort  Average Memory: 29kB  Peak Memory: 29kB
                      Buffers: shared hit=11654 read=1683, temp read=1109 written=1113
                      ->  Merge Left Join  (cost=47364.62..83923.56 rows=348353 width=668) (actual rows=369052.00 loops=1)
                            Merge Cond: (r_1.request_id = w_1.request_id)
                            Buffers: shared hit=11654 read=1683, temp read=1109 written=1113
                            ->  Nested Loop Left Join  (cost=2.22..30151.54 rows=125271 width=664) (actual rows=125296.00 loops=1)
                                  Buffers: shared hit=5972 read=1517
                                  ->  Merge Left Join  (cost=2.07..27021.91 rows=125271 width=294) (actual rows=125296.00 loops=1)
                                        Merge Cond: (r_1.request_id = p_1.request_id)
                                        Buffers: shared hit=5942 read=1517
                                        ->  Nested Loop  (cost=0.45..9600.61 rows=125271 width=286) (actual rows=125296.00 loops=1)
                                              Buffers: shared hit=2710 read=258
                                              ->  Index Scan using repair_requests_pkey on repair_requests r_1  (cost=0.29..6475.09 rows=125271 width=36) (actual rows=125296.00 loops=1)
                                                    Filter: ((created_at >= '2025-01-06'::date) AND (created_at < '2026-09-08'::date))
                                                    Index Searches: 1
                                                    Buffers: shared hit=2704 read=258
                                              ->  Memoize  (cost=0.16..0.18 rows=1 width=266) (actual rows=1.00 loops=125296)
                                                    Cache Key: r_1.fault_category_id
                                                    Cache Mode: logical
                                                    Hits: 125293  Misses: 3  Evictions: 0  Overflows: 0  Memory Usage: 1kB
                                                    Buffers: shared hit=6
                                                    ->  Index Scan using fault_categories_pkey on fault_categories c_1  (cost=0.15..0.17 rows=1 width=266) (actual rows=1.00 loops=3)
                                                          Index Cond: (fault_category_id = r_1.fault_category_id)
                                                          Index Searches: 3
                                                          Buffers: shared hit=6
                                        ->  Index Scan using request_participants_pkey on request_participants p_1  (cost=0.42..15765.87 rows=107457 width=16) (actual rows=106594.00 loops=1)
                                              Index Cond: ((role_in_request)::text = 'TECHNICIAN'::text)
                                              Index Searches: 1
                                              Buffers: shared hit=3232 read=1259
                                  ->  Memoize  (cost=0.15..0.17 rows=1 width=386) (actual rows=0.85 loops=125296)
                                        Cache Key: p_1.employee_id
                                        Cache Mode: logical
                                        Hits: 125280  Misses: 16  Evictions: 0  Overflows: 0  Memory Usage: 3kB
                                        Buffers: shared hit=30
                                        ->  Index Scan using employees_pkey on employees tech_1  (cost=0.14..0.16 rows=1 width=386) (actual rows=0.94 loops=16)
                                              Index Cond: (employee_id = p_1.employee_id)
                                              Index Searches: 15
                                              Buffers: shared hit=30
                            ->  Materialize  (cost=47362.40..49104.52 rows=348423 width=12) (actual rows=348423.00 loops=1)
                                  Storage: Memory  Maximum Storage: 17kB
                                  Buffers: shared hit=5682 read=166, temp read=1109 written=1113
                                  ->  Sort  (cost=47362.40..48233.46 rows=348423 width=12) (actual rows=348423.00 loops=1)
                                        Sort Key: w_1.request_id
                                        Sort Method: external merge  Disk: 8872kB
                                        Buffers: shared hit=5682 read=166, temp read=1109 written=1113
                                        ->  Seq Scan on repair_works w_1  (cost=0.00..9332.23 rows=348423 width=12) (actual rows=348423.00 loops=1)
                                              Buffers: shared hit=5682 read=166
  ->  Subquery Scan on v_request_workload  (cost=49744.94..113151.02 rows=348353 width=720) (actual rows=125296.00 loops=1)
        Buffers: shared hit=24731 read=1943, temp read=2905 written=2915
        ->  GroupAggregate  (cost=49744.94..105313.07 rows=348353 width=696) (actual rows=125296.00 loops=1)
              Group Key: r.request_id, c.name, tech.full_name
              Buffers: shared hit=13077 read=260, temp read=1796 written=1802
              ->  Incremental Sort  (cost=49744.94..95733.37 rows=348353 width=684) (actual rows=369052.00 loops=1)
                    Sort Key: r.request_id, c.name, tech.full_name
                    Presorted Key: r.request_id
                    Full-sort Groups: 11139  Sort Method: quicksort  Average Memory: 30kB  Peak Memory: 30kB
                    Buffers: shared hit=13077 read=260, temp read=1796 written=1802
                    ->  Merge Left Join  (cost=49744.62..86303.56 rows=348353 width=684) (actual rows=369052.00 loops=1)
                          Merge Cond: (r.request_id = w.request_id)
                          Buffers: shared hit=13077 read=260, temp read=1796 written=1802
                          ->  Nested Loop Left Join  (cost=2.22..30151.54 rows=125271 width=664) (actual rows=125296.00 loops=1)
                                Buffers: shared hit=7489
                                ->  Merge Left Join  (cost=2.07..27021.91 rows=125271 width=294) (actual rows=125296.00 loops=1)
                                      Merge Cond: (r.request_id = p.request_id)
                                      Buffers: shared hit=7459
                                      ->  Nested Loop  (cost=0.45..9600.61 rows=125271 width=286) (actual rows=125296.00 loops=1)
                                            Buffers: shared hit=2968
                                            ->  Index Scan using repair_requests_pkey on repair_requests r  (cost=0.29..6475.09 rows=125271 width=36) (actual rows=125296.00 loops=1)
                                                  Filter: ((created_at >= '2025-01-06'::date) AND (created_at < '2026-09-08'::date))
                                                  Index Searches: 1
                                                  Buffers: shared hit=2962
                                            ->  Memoize  (cost=0.16..0.18 rows=1 width=266) (actual rows=1.00 loops=125296)
                                                  Cache Key: r.fault_category_id
                                                  Cache Mode: logical
                                                  Hits: 125293  Misses: 3  Evictions: 0  Overflows: 0  Memory Usage: 1kB
                                                  Buffers: shared hit=6
                                                  ->  Index Scan using fault_categories_pkey on fault_categories c  (cost=0.15..0.17 rows=1 width=266) (actual rows=1.00 loops=3)
                                                        Index Cond: (fault_category_id = r.fault_category_id)
                                                        Index Searches: 3
                                                        Buffers: shared hit=6
                                      ->  Index Scan using request_participants_pkey on request_participants p  (cost=0.42..15765.87 rows=107457 width=16) (actual rows=106594.00 loops=1)
                                            Index Cond: ((role_in_request)::text = 'TECHNICIAN'::text)
                                            Index Searches: 1
                                            Buffers: shared hit=4491
                                ->  Memoize  (cost=0.15..0.17 rows=1 width=386) (actual rows=0.85 loops=125296)
                                      Cache Key: p.employee_id
                                      Cache Mode: logical
                                      Hits: 125280  Misses: 16  Evictions: 0  Overflows: 0  Memory Usage: 3kB
                                      Buffers: shared hit=30
                                      ->  Index Scan using employees_pkey on employees tech  (cost=0.14..0.16 rows=1 width=386) (actual rows=0.94 loops=16)
                                            Index Cond: (employee_id = p.employee_id)
                                            Index Searches: 15
                                            Buffers: shared hit=30
                          ->  Materialize  (cost=49742.40..51484.52 rows=348423 width=28) (actual rows=348423.00 loops=1)
                                Storage: Memory  Maximum Storage: 17kB
                                Buffers: shared hit=5588 read=260, temp read=1796 written=1802
                                ->  Sort  (cost=49742.40..50613.46 rows=348423 width=28) (actual rows=348423.00 loops=1)
                                      Sort Key: w.request_id
                                      Sort Method: external merge  Disk: 14368kB
                                      Buffers: shared hit=5588 read=260, temp read=1796 written=1802
                                      ->  Seq Scan on repair_works w  (cost=0.00..9332.23 rows=348423 width=28) (actual rows=348423.00 loops=1)
                                            Buffers: shared hit=5588 read=260
Planning:
  Buffers: shared hit=40
Planning Time: 0.984 ms
JIT:
  Functions: 87
  Options: Inlining false, Optimization false, Expressions true, Deforming true
Execution Time: 1075.415 ms
```

### Q2+: «Мои ремонты», техник «Модест Иосифович Суворов», первая страница (EXISTS, ORDER BY, LIMIT 20)

```
Limit  (cost=10428.77..10457.44 rows=20 width=1635) (actual rows=20.00 loops=1)
  Buffers: shared hit=5669
  ->  Nested Loop Left Join  (cost=10428.77..14735.32 rows=3004 width=1635) (actual rows=20.00 loops=1)
        Buffers: shared hit=5669
        ->  Nested Loop Left Join  (cost=10428.47..13713.50 rows=2651 width=1565) (actual rows=20.00 loops=1)
              Buffers: shared hit=5611
              ->  Nested Loop Left Join  (cost=10428.32..13631.45 rows=2651 width=1195) (actual rows=20.00 loops=1)
                    Buffers: shared hit=5609
                    ->  Nested Loop  (cost=10427.90..12077.54 rows=2651 width=1187) (actual rows=20.00 loops=1)
                          Buffers: shared hit=5529
                          ->  Nested Loop  (cost=10427.74..12010.76 rows=2651 width=937) (actual rows=20.00 loops=1)
                                Buffers: shared hit=5523
                                ->  Nested Loop  (cost=10427.60..11547.83 rows=2651 width=649) (actual rows=20.00 loops=1)
                                      Buffers: shared hit=5483
                                      ->  Gather Merge  (cost=10427.32..10729.45 rows=2651 width=133) (actual rows=20.00 loops=1)
                                            Workers Planned: 1
                                            Workers Launched: 1
                                            Buffers: shared hit=5423
                                            ->  Sort  (cost=9427.31..9431.20 rows=1559 width=133) (actual rows=210.00 loops=2)
                                                  Sort Key: r.created_at DESC, r.request_id DESC
                                                  Sort Method: quicksort  Memory: 697kB
                                                  Buffers: shared hit=5423
                                                  Worker 0:  Sort Method: quicksort  Memory: 585kB
                                                  ->  Parallel Hash Join  (cost=5830.11..9344.63 rows=1559 width=133) (actual rows=3645.00 loops=2)
                                                        Hash Cond: (r.request_id = p.request_id)
                                                        Buffers: shared hit=5408
                                                        ->  Parallel Seq Scan on repair_requests r  (cost=0.00..3321.04 rows=73704 width=133) (actual rows=62648.00 loops=2)
                                                              Buffers: shared hit=2584
                                                        ->  Parallel Hash  (cost=5810.62..5810.62 rows=1559 width=8) (actual rows=3645.00 loops=2)
                                                              Buckets: 8192 (originally 4096)  Batches: 1 (originally 1)  Memory Usage: 416kB
                                                              Buffers: shared hit=2824
                                                              ->  Parallel Seq Scan on request_participants p  (cost=0.00..5810.62 rows=1559 width=8) (actual rows=3645.00 loops=2)
                                                                    Filter: ((employee_id = '10'::smallint) AND ((role_in_request)::text = 'TECHNICIAN'::text))
                                                                    Rows Removed by Filter: 165597
                                                                    Buffers: shared hit=2824
                                      ->  Index Scan using equipment_pkey on equipment e  (cost=0.28..0.31 rows=1 width=532) (actual rows=1.00 loops=20)
                                            Index Cond: (equipment_id = r.equipment_id)
                                            Index Searches: 20
                                            Buffers: shared hit=60
                                ->  Index Scan using rooms_pkey on rooms rm  (cost=0.14..0.17 rows=1 width=304) (actual rows=1.00 loops=20)
                                      Index Cond: (room_id = e.room_id)
                                      Index Searches: 20
                                      Buffers: shared hit=40
                          ->  Memoize  (cost=0.16..0.18 rows=1 width=266) (actual rows=1.00 loops=20)
                                Cache Key: r.fault_category_id
                                Cache Mode: logical
                                Hits: 17  Misses: 3  Evictions: 0  Overflows: 0  Memory Usage: 1kB
                                Buffers: shared hit=6
                                ->  Index Scan using fault_categories_pkey on fault_categories c  (cost=0.15..0.17 rows=1 width=266) (actual rows=1.00 loops=3)
                                      Index Cond: (fault_category_id = r.fault_category_id)
                                      Index Searches: 3
                                      Buffers: shared hit=6
                    ->  Index Scan using request_participants_pkey on request_participants assigned  (cost=0.42..0.59 rows=1 width=16) (actual rows=1.00 loops=20)
                          Index Cond: ((request_id = r.request_id) AND ((role_in_request)::text = 'TECHNICIAN'::text))
                          Index Searches: 20
                          Buffers: shared hit=80
              ->  Memoize  (cost=0.15..0.17 rows=1 width=386) (actual rows=1.00 loops=20)
                    Cache Key: assigned.employee_id
                    Cache Mode: logical
                    Hits: 19  Misses: 1  Evictions: 0  Overflows: 0  Memory Usage: 1kB
                    Buffers: shared hit=2
                    ->  Index Scan using employees_pkey on employees technician  (cost=0.14..0.16 rows=1 width=386) (actual rows=1.00 loops=1)
                          Index Cond: (employee_id = assigned.employee_id)
                          Index Searches: 1
                          Buffers: shared hit=2
        ->  Index Scan using repair_results_pkey on repair_results result  (cost=0.29..0.39 rows=1 width=78) (actual rows=0.90 loops=20)
              Index Cond: (request_id = r.request_id)
              Index Searches: 20
              Buffers: shared hit=58
Planning:
  Buffers: shared hit=56
Planning Time: 6.485 ms
Execution Time: 32.604 ms
```

## Планы после индексов

### Q1: Очередь диспетчера, первая страница (JOIN, фильтры, ORDER BY, LIMIT 20)

```
Limit  (cost=11.72..211.99 rows=20 width=1635) (actual rows=20.00 loops=1)
  Buffers: shared hit=268
  ->  Incremental Sort  (cost=11.72..25406.63 rows=2536 width=1635) (actual rows=20.00 loops=1)
        Sort Key: r.created_at DESC, r.request_id DESC
        Presorted Key: r.created_at
        Full-sort Groups: 1  Sort Method: quicksort  Average Memory: 32kB  Peak Memory: 32kB
        Buffers: shared hit=268
        ->  Nested Loop Left Join  (cost=1.74..25292.51 rows=2536 width=1635) (actual rows=21.00 loops=1)
              Buffers: shared hit=268
              ->  Nested Loop Left Join  (cost=1.44..21545.56 rows=2238 width=1565) (actual rows=21.00 loops=1)
                    Buffers: shared hit=226
                    ->  Nested Loop Left Join  (cost=1.29..21473.76 rows=2238 width=1195) (actual rows=21.00 loops=1)
                          Buffers: shared hit=208
                          ->  Nested Loop  (cost=0.86..14481.66 rows=2238 width=1187) (actual rows=21.00 loops=1)
                                Buffers: shared hit=134
                                ->  Nested Loop  (cost=0.71..14425.14 rows=2238 width=937) (actual rows=21.00 loops=1)
                                      Buffers: shared hit=128
                                      ->  Nested Loop  (cost=0.56..13979.76 rows=2238 width=649) (actual rows=21.00 loops=1)
                                            Buffers: shared hit=86
                                            ->  Index Scan using idx_requests_active_created_at on repair_requests r  (cost=0.28..10528.60 rows=6712 width=133) (actual rows=21.00 loops=1)
                                                  Index Searches: 1
                                                  Buffers: shared hit=23
                                            ->  Index Scan using equipment_pkey on equipment e  (cost=0.28..0.51 rows=1 width=532) (actual rows=1.00 loops=21)
                                                  Index Cond: (equipment_id = r.equipment_id)
                                                  Filter: (strpos(lower((inventory_number)::text), ''::text) > 0)
                                                  Index Searches: 21
                                                  Buffers: shared hit=63
                                      ->  Index Scan using rooms_pkey on rooms rm  (cost=0.14..0.20 rows=1 width=304) (actual rows=1.00 loops=21)
                                            Index Cond: (room_id = e.room_id)
                                            Index Searches: 21
                                            Buffers: shared hit=42
                                ->  Memoize  (cost=0.16..0.18 rows=1 width=266) (actual rows=1.00 loops=21)
                                      Cache Key: r.fault_category_id
                                      Cache Mode: logical
                                      Hits: 18  Misses: 3  Evictions: 0  Overflows: 0  Memory Usage: 1kB
                                      Buffers: shared hit=6
                                      ->  Index Scan using fault_categories_pkey on fault_categories c  (cost=0.15..0.17 rows=1 width=266) (actual rows=1.00 loops=3)
                                            Index Cond: (fault_category_id = r.fault_category_id)
                                            Index Searches: 3
                                            Buffers: shared hit=6
                          ->  Index Scan using request_participants_pkey on request_participants assigned  (cost=0.42..3.12 rows=1 width=16) (actual rows=0.52 loops=21)
                                Index Cond: ((request_id = r.request_id) AND ((role_in_request)::text = 'TECHNICIAN'::text))
                                Index Searches: 21
                                Buffers: shared hit=74
                    ->  Memoize  (cost=0.15..0.17 rows=1 width=386) (actual rows=0.52 loops=21)
                          Cache Key: assigned.employee_id
                          Cache Mode: logical
                          Hits: 11  Misses: 10  Evictions: 0  Overflows: 0  Memory Usage: 2kB
                          Buffers: shared hit=18
                          ->  Index Scan using employees_pkey on employees technician  (cost=0.14..0.16 rows=1 width=386) (actual rows=0.90 loops=10)
                                Index Cond: (employee_id = assigned.employee_id)
                                Index Searches: 9
                                Buffers: shared hit=18
              ->  Index Scan using repair_results_pkey on repair_results result  (cost=0.29..1.67 rows=1 width=78) (actual rows=0.00 loops=21)
                    Index Cond: (request_id = r.request_id)
                    Index Searches: 21
                    Buffers: shared hit=42
Planning:
  Buffers: shared hit=28
Planning Time: 3.160 ms
Execution Time: 0.331 ms
```

### Q5 (месяц): Трудозатраты за самый загруженный месяц 2025-10-01 (VIEW v_request_workload)

```
Sort  (cost=59197.66..59258.64 rows=24393 width=720) (actual rows=8550.00 loops=1)
  Sort Key: v_request_workload.total_minutes DESC, v_request_workload.request_id
  Sort Method: quicksort  Memory: 1747kB
  Buffers: shared hit=22376 read=224
  InitPlan 1
    ->  Aggregate  (cost=24618.62..24618.63 rows=1 width=32) (actual rows=1.00 loops=1)
          Buffers: shared hit=11205 read=95
          ->  GroupAggregate  (cost=19154.63..24313.70 rows=24393 width=696) (actual rows=8550.00 loops=1)
                Group Key: r_1.request_id, c_1.name, tech_1.full_name
                Buffers: shared hit=11205 read=95
                ->  Incremental Sort  (cost=19154.63..23825.84 rows=24393 width=668) (actual rows=25207.00 loops=1)
                      Sort Key: r_1.request_id, c_1.name, tech_1.full_name
                      Presorted Key: r_1.request_id
                      Full-sort Groups: 760  Sort Method: quicksort  Average Memory: 29kB  Peak Memory: 29kB
                      Buffers: shared hit=11205 read=95
                      ->  Nested Loop Left Join  (cost=19154.16..23165.53 rows=24393 width=668) (actual rows=25207.00 loops=1)
                            Buffers: shared hit=11205 read=95
                            ->  Nested Loop  (cost=19154.00..22543.09 rows=24393 width=298) (actual rows=25207.00 loops=1)
                                  Buffers: shared hit=11175 read=95
                                  ->  Gather Merge  (cost=19153.85..21933.93 rows=24393 width=48) (actual rows=25207.00 loops=1)
                                        Workers Planned: 1
                                        Workers Launched: 1
                                        Buffers: shared hit=11169 read=95
                                        ->  Sort  (cost=18153.84..18189.71 rows=14349 width=48) (actual rows=12603.50 loops=2)
                                              Sort Key: r_1.request_id
                                              Sort Method: quicksort  Memory: 1260kB
                                              Buffers: shared hit=11169 read=95
                                              Worker 0:  Sort Method: quicksort  Memory: 1265kB
                                              ->  Parallel Hash Right Join  (cost=11561.96..17163.13 rows=14349 width=48) (actual rows=12603.50 loops=2)
                                                    Hash Cond: (p_1.request_id = r_1.request_id)
                                                    Buffers: shared hit=11161 read=95
                                                    ->  Parallel Seq Scan on request_participants p_1  (cost=0.00..5312.85 rows=63210 width=16) (actual rows=53297.00 loops=2)
                                                          Filter: ((role_in_request)::text = 'TECHNICIAN'::text)
                                                          Rows Removed by Filter: 115945
                                                          Buffers: shared hit=2824
                                                    ->  Parallel Hash  (cost=11434.91..11434.91 rows=10164 width=40) (actual rows=12603.50 loops=2)
                                                          Buckets: 32768  Batches: 1  Memory Usage: 2272kB
                                                          Buffers: shared hit=8337 read=95
                                                          ->  Parallel Hash Right Join  (cost=3754.05..11434.91 rows=10164 width=40) (actual rows=12603.50 loops=2)
                                                                Hash Cond: (w_1.request_id = r_1.request_id)
                                                                Buffers: shared hit=8337 read=95
                                                                ->  Parallel Seq Scan on repair_works w_1  (cost=0.00..7299.76 rows=145176 width=12) (actual rows=174211.50 loops=2)
                                                                      Buffers: shared hit=5753 read=95
                                                                ->  Parallel Hash  (cost=3689.55..3689.55 rows=5160 width=36) (actual rows=4275.00 loops=2)
                                                                      Buckets: 16384  Batches: 1  Memory Usage: 768kB
                                                                      Buffers: shared hit=2584
                                                                      ->  Parallel Seq Scan on repair_requests r_1  (cost=0.00..3689.55 rows=5160 width=36) (actual rows=4275.00 loops=2)
                                                                            Filter: ((created_at >= '2025-10-01'::date) AND (created_at < '2025-11-01'::date))
                                                                            Rows Removed by Filter: 58373
                                                                            Buffers: shared hit=2584
                                  ->  Memoize  (cost=0.16..0.18 rows=1 width=266) (actual rows=1.00 loops=25207)
                                        Cache Key: r_1.fault_category_id
                                        Cache Mode: logical
                                        Hits: 25204  Misses: 3  Evictions: 0  Overflows: 0  Memory Usage: 1kB
                                        Buffers: shared hit=6
                                        ->  Index Scan using fault_categories_pkey on fault_categories c_1  (cost=0.15..0.17 rows=1 width=266) (actual rows=1.00 loops=3)
                                              Index Cond: (fault_category_id = r_1.fault_category_id)
                                              Index Searches: 3
                                              Buffers: shared hit=6
                            ->  Memoize  (cost=0.15..0.17 rows=1 width=386) (actual rows=0.95 loops=25207)
                                  Cache Key: p_1.employee_id
                                  Cache Mode: logical
                                  Hits: 25191  Misses: 16  Evictions: 0  Overflows: 0  Memory Usage: 3kB
                                  Buffers: shared hit=30
                                  ->  Index Scan using employees_pkey on employees tech_1  (cost=0.14..0.16 rows=1 width=386) (actual rows=0.94 loops=16)
                                        Index Cond: (employee_id = p_1.employee_id)
                                        Index Searches: 15
                                        Buffers: shared hit=30
  ->  Subquery Scan on v_request_workload  (cost=19154.63..25045.49 rows=24393 width=720) (actual rows=8550.00 loops=1)
        Buffers: shared hit=18354 read=183
        ->  GroupAggregate  (cost=19154.63..24496.65 rows=24393 width=696) (actual rows=8550.00 loops=1)
              Group Key: r.request_id, c.name, tech.full_name
              Buffers: shared hit=11171 read=129
              ->  Incremental Sort  (cost=19154.63..23825.84 rows=24393 width=684) (actual rows=25207.00 loops=1)
                    Sort Key: r.request_id, c.name, tech.full_name
                    Presorted Key: r.request_id
                    Full-sort Groups: 760  Sort Method: quicksort  Average Memory: 29kB  Peak Memory: 29kB
                    Buffers: shared hit=11171 read=129
                    ->  Nested Loop Left Join  (cost=19154.16..23165.53 rows=24393 width=684) (actual rows=25207.00 loops=1)
                          Buffers: shared hit=11171 read=129
                          ->  Nested Loop  (cost=19154.00..22543.09 rows=24393 width=314) (actual rows=25207.00 loops=1)
                                Buffers: shared hit=11141 read=129
                                ->  Gather Merge  (cost=19153.85..21933.93 rows=24393 width=64) (actual rows=25207.00 loops=1)
                                      Workers Planned: 1
                                      Workers Launched: 1
                                      Buffers: shared hit=11135 read=129
                                      ->  Sort  (cost=18153.84..18189.71 rows=14349 width=64) (actual rows=12603.50 loops=2)
                                            Sort Key: r.request_id
                                            Sort Method: quicksort  Memory: 1487kB
                                            Buffers: shared hit=11135 read=129
                                            Worker 0:  Sort Method: quicksort  Memory: 1422kB
                                            ->  Parallel Hash Right Join  (cost=11561.96..17163.13 rows=14349 width=64) (actual rows=12603.50 loops=2)
                                                  Hash Cond: (p.request_id = r.request_id)
                                                  Buffers: shared hit=11127 read=129
                                                  ->  Parallel Seq Scan on request_participants p  (cost=0.00..5312.85 rows=63210 width=16) (actual rows=53297.00 loops=2)
                                                        Filter: ((role_in_request)::text = 'TECHNICIAN'::text)
                                                        Rows Removed by Filter: 115945
                                                        Buffers: shared hit=2824
                                                  ->  Parallel Hash  (cost=11434.91..11434.91 rows=10164 width=56) (actual rows=12603.50 loops=2)
                                                        Buckets: 32768  Batches: 1  Memory Usage: 2624kB
                                                        Buffers: shared hit=8303 read=129
                                                        ->  Parallel Hash Right Join  (cost=3754.05..11434.91 rows=10164 width=56) (actual rows=12603.50 loops=2)
                                                              Hash Cond: (w.request_id = r.request_id)
                                                              Buffers: shared hit=8303 read=129
                                                              ->  Parallel Seq Scan on repair_works w  (cost=0.00..7299.76 rows=145176 width=28) (actual rows=174211.50 loops=2)
                                                                    Buffers: shared hit=5719 read=129
                                                              ->  Parallel Hash  (cost=3689.55..3689.55 rows=5160 width=36) (actual rows=4275.00 loops=2)
                                                                    Buckets: 16384  Batches: 1  Memory Usage: 768kB
                                                                    Buffers: shared hit=2584
                                                                    ->  Parallel Seq Scan on repair_requests r  (cost=0.00..3689.55 rows=5160 width=36) (actual rows=4275.00 loops=2)
                                                                          Filter: ((created_at >= '2025-10-01'::date) AND (created_at < '2025-11-01'::date))
                                                                          Rows Removed by Filter: 58373
                                                                          Buffers: shared hit=2584
                                ->  Memoize  (cost=0.16..0.18 rows=1 width=266) (actual rows=1.00 loops=25207)
                                      Cache Key: r.fault_category_id
                                      Cache Mode: logical
                                      Hits: 25204  Misses: 3  Evictions: 0  Overflows: 0  Memory Usage: 1kB
                                      Buffers: shared hit=6
                                      ->  Index Scan using fault_categories_pkey on fault_categories c  (cost=0.15..0.17 rows=1 width=266) (actual rows=1.00 loops=3)
                                            Index Cond: (fault_category_id = r.fault_category_id)
                                            Index Searches: 3
                                            Buffers: shared hit=6
                          ->  Memoize  (cost=0.15..0.17 rows=1 width=386) (actual rows=0.95 loops=25207)
                                Cache Key: p.employee_id
                                Cache Mode: logical
                                Hits: 25191  Misses: 16  Evictions: 0  Overflows: 0  Memory Usage: 3kB
                                Buffers: shared hit=30
                                ->  Index Scan using employees_pkey on employees tech  (cost=0.14..0.16 rows=1 width=386) (actual rows=0.94 loops=16)
                                      Index Cond: (employee_id = p.employee_id)
                                      Index Searches: 15
                                      Buffers: shared hit=30
Planning:
  Buffers: shared hit=56
Planning Time: 1.027 ms
Execution Time: 177.947 ms
```

### Q5 (весь период): Трудозатраты за период 2025-01-06..2026-09-07 (VIEW v_request_workload)

```
Sort  (cost=397989.50..398860.38 rows=348353 width=720) (actual rows=125296.00 loops=1)
  Sort Key: v_request_workload.total_minutes DESC, v_request_workload.request_id
  Sort Method: external merge  Disk: 18640kB
  Buffers: shared hit=24965 read=3123, temp read=2330 written=2335
  InitPlan 1
    ->  Aggregate  (cost=69180.55..69180.56 rows=1 width=32) (actual rows=1.00 loops=1)
          Buffers: shared hit=12351 read=1693
          ->  GroupAggregate  (cost=3.05..64826.13 rows=348353 width=696) (actual rows=125296.00 loops=1)
                Group Key: r_1.request_id, c_1.name, tech_1.full_name
                Buffers: shared hit=12351 read=1693
                ->  Incremental Sort  (cost=3.05..57859.07 rows=348353 width=668) (actual rows=369052.00 loops=1)
                      Sort Key: r_1.request_id, c_1.name, tech_1.full_name
                      Presorted Key: r_1.request_id
                      Full-sort Groups: 11139  Sort Method: quicksort  Average Memory: 29kB  Peak Memory: 29kB
                      Buffers: shared hit=12351 read=1693
                      ->  Merge Left Join  (cost=2.64..48429.27 rows=348353 width=668) (actual rows=369052.00 loops=1)
                            Merge Cond: (r_1.request_id = w_1.request_id)
                            Buffers: shared hit=12351 read=1693
                            ->  Nested Loop Left Join  (cost=2.22..30151.54 rows=125271 width=664) (actual rows=125296.00 loops=1)
                                  Buffers: shared hit=6571 read=918
                                  ->  Merge Left Join  (cost=2.07..27021.91 rows=125271 width=294) (actual rows=125296.00 loops=1)
                                        Merge Cond: (r_1.request_id = p_1.request_id)
                                        Buffers: shared hit=6541 read=918
                                        ->  Nested Loop  (cost=0.45..9600.61 rows=125271 width=286) (actual rows=125296.00 loops=1)
                                              Buffers: shared hit=2812 read=156
                                              ->  Index Scan using repair_requests_pkey on repair_requests r_1  (cost=0.29..6475.09 rows=125271 width=36) (actual rows=125296.00 loops=1)
                                                    Filter: ((created_at >= '2025-01-06'::date) AND (created_at < '2026-09-08'::date))
                                                    Index Searches: 1
                                                    Buffers: shared hit=2806 read=156
                                              ->  Memoize  (cost=0.16..0.18 rows=1 width=266) (actual rows=1.00 loops=125296)
                                                    Cache Key: r_1.fault_category_id
                                                    Cache Mode: logical
                                                    Hits: 125293  Misses: 3  Evictions: 0  Overflows: 0  Memory Usage: 1kB
                                                    Buffers: shared hit=6
                                                    ->  Index Scan using fault_categories_pkey on fault_categories c_1  (cost=0.15..0.17 rows=1 width=266) (actual rows=1.00 loops=3)
                                                          Index Cond: (fault_category_id = r_1.fault_category_id)
                                                          Index Searches: 3
                                                          Buffers: shared hit=6
                                        ->  Index Scan using request_participants_pkey on request_participants p_1  (cost=0.42..15765.87 rows=107457 width=16) (actual rows=106594.00 loops=1)
                                              Index Cond: ((role_in_request)::text = 'TECHNICIAN'::text)
                                              Index Searches: 1
                                              Buffers: shared hit=3729 read=762
                                  ->  Memoize  (cost=0.15..0.17 rows=1 width=386) (actual rows=0.85 loops=125296)
                                        Cache Key: p_1.employee_id
                                        Cache Mode: logical
                                        Hits: 125280  Misses: 16  Evictions: 0  Overflows: 0  Memory Usage: 3kB
                                        Buffers: shared hit=30
                                        ->  Index Scan using employees_pkey on employees tech_1  (cost=0.14..0.16 rows=1 width=386) (actual rows=0.94 loops=16)
                                              Index Cond: (employee_id = p_1.employee_id)
                                              Index Searches: 15
                                              Buffers: shared hit=30
                            ->  Index Scan using idx_repair_works_request_id on repair_works w_1  (cost=0.42..13610.67 rows=348423 width=12) (actual rows=348423.00 loops=1)
                                  Index Searches: 1
                                  Buffers: shared hit=5780 read=775
  ->  Subquery Scan on v_request_workload  (cost=3.05..75276.72 rows=348353 width=720) (actual rows=125296.00 loops=1)
        Buffers: shared hit=24965 read=3123
        ->  GroupAggregate  (cost=3.05..67438.78 rows=348353 width=696) (actual rows=125296.00 loops=1)
              Group Key: r.request_id, c.name, tech.full_name
              Buffers: shared hit=12614 read=1430
              ->  Incremental Sort  (cost=3.05..57859.07 rows=348353 width=684) (actual rows=369052.00 loops=1)
                    Sort Key: r.request_id, c.name, tech.full_name
                    Presorted Key: r.request_id
                    Full-sort Groups: 11139  Sort Method: quicksort  Average Memory: 30kB  Peak Memory: 30kB
                    Buffers: shared hit=12614 read=1430
                    ->  Merge Left Join  (cost=2.64..48429.27 rows=348353 width=684) (actual rows=369052.00 loops=1)
                          Merge Cond: (r.request_id = w.request_id)
                          Buffers: shared hit=12614 read=1430
                          ->  Nested Loop Left Join  (cost=2.22..30151.54 rows=125271 width=664) (actual rows=125296.00 loops=1)
                                Buffers: shared hit=6400 read=1089
                                ->  Merge Left Join  (cost=2.07..27021.91 rows=125271 width=294) (actual rows=125296.00 loops=1)
                                      Merge Cond: (r.request_id = p.request_id)
                                      Buffers: shared hit=6370 read=1089
                                      ->  Nested Loop  (cost=0.45..9600.61 rows=125271 width=286) (actual rows=125296.00 loops=1)
                                            Buffers: shared hit=2783 read=185
                                            ->  Index Scan using repair_requests_pkey on repair_requests r  (cost=0.29..6475.09 rows=125271 width=36) (actual rows=125296.00 loops=1)
                                                  Filter: ((created_at >= '2025-01-06'::date) AND (created_at < '2026-09-08'::date))
                                                  Index Searches: 1
                                                  Buffers: shared hit=2777 read=185
                                            ->  Memoize  (cost=0.16..0.18 rows=1 width=266) (actual rows=1.00 loops=125296)
                                                  Cache Key: r.fault_category_id
                                                  Cache Mode: logical
                                                  Hits: 125293  Misses: 3  Evictions: 0  Overflows: 0  Memory Usage: 1kB
                                                  Buffers: shared hit=6
                                                  ->  Index Scan using fault_categories_pkey on fault_categories c  (cost=0.15..0.17 rows=1 width=266) (actual rows=1.00 loops=3)
                                                        Index Cond: (fault_category_id = r.fault_category_id)
                                                        Index Searches: 3
                                                        Buffers: shared hit=6
                                      ->  Index Scan using request_participants_pkey on request_participants p  (cost=0.42..15765.87 rows=107457 width=16) (actual rows=106594.00 loops=1)
                                            Index Cond: ((role_in_request)::text = 'TECHNICIAN'::text)
                                            Index Searches: 1
                                            Buffers: shared hit=3587 read=904
                                ->  Memoize  (cost=0.15..0.17 rows=1 width=386) (actual rows=0.85 loops=125296)
                                      Cache Key: p.employee_id
                                      Cache Mode: logical
                                      Hits: 125280  Misses: 16  Evictions: 0  Overflows: 0  Memory Usage: 3kB
                                      Buffers: shared hit=30
                                      ->  Index Scan using employees_pkey on employees tech  (cost=0.14..0.16 rows=1 width=386) (actual rows=0.94 loops=16)
                                            Index Cond: (employee_id = p.employee_id)
                                            Index Searches: 15
                                            Buffers: shared hit=30
                          ->  Index Scan using idx_repair_works_request_id on repair_works w  (cost=0.42..13610.67 rows=348423 width=28) (actual rows=348423.00 loops=1)
                                Index Searches: 1
                                Buffers: shared hit=6214 read=341
Planning:
  Buffers: shared hit=54 read=2
Planning Time: 1.074 ms
JIT:
  Functions: 83
  Options: Inlining false, Optimization false, Expressions true, Deforming true
Execution Time: 928.519 ms
```

### Q2+: «Мои ремонты», техник «Модест Иосифович Суворов», первая страница (EXISTS, ORDER BY, LIMIT 20)

```
Limit  (cost=7611.39..7640.06 rows=20 width=1635) (actual rows=20.00 loops=1)
  Buffers: shared hit=5558
  ->  Nested Loop Left Join  (cost=7611.39..11917.95 rows=3004 width=1635) (actual rows=20.00 loops=1)
        Buffers: shared hit=5558
        ->  Nested Loop Left Join  (cost=7611.10..10896.13 rows=2651 width=1565) (actual rows=20.00 loops=1)
              Buffers: shared hit=5500
              ->  Nested Loop Left Join  (cost=7610.94..10814.07 rows=2651 width=1195) (actual rows=20.00 loops=1)
                    Buffers: shared hit=5498
                    ->  Nested Loop  (cost=7610.52..9260.16 rows=2651 width=1187) (actual rows=20.00 loops=1)
                          Buffers: shared hit=5418
                          ->  Nested Loop  (cost=7610.36..9193.38 rows=2651 width=937) (actual rows=20.00 loops=1)
                                Buffers: shared hit=5412
                                ->  Nested Loop  (cost=7610.22..8730.45 rows=2651 width=649) (actual rows=20.00 loops=1)
                                      Buffers: shared hit=5372
                                      ->  Gather Merge  (cost=7609.94..7912.07 rows=2651 width=133) (actual rows=20.00 loops=1)
                                            Workers Planned: 1
                                            Workers Launched: 1
                                            Buffers: shared hit=5312
                                            ->  Sort  (cost=6609.93..6613.83 rows=1559 width=133) (actual rows=211.00 loops=2)
                                                  Sort Key: r.created_at DESC, r.request_id DESC
                                                  Sort Method: quicksort  Memory: 1160kB
                                                  Buffers: shared hit=5312
                                                  Worker 0:  Sort Method: quicksort  Memory: 146kB
                                                  ->  Parallel Hash Join  (cost=3012.73..6527.25 rows=1559 width=133) (actual rows=3645.00 loops=2)
                                                        Hash Cond: (r.request_id = p.request_id)
                                                        Buffers: shared hit=5297
                                                        ->  Parallel Seq Scan on repair_requests r  (cost=0.00..3321.04 rows=73704 width=133) (actual rows=62648.00 loops=2)
                                                              Buffers: shared hit=2584
                                                        ->  Parallel Hash  (cost=2993.25..2993.25 rows=1559 width=8) (actual rows=3645.00 loops=2)
                                                              Buckets: 8192 (originally 4096)  Batches: 1 (originally 1)  Memory Usage: 384kB
                                                              Buffers: shared hit=2713
                                                              ->  Parallel Bitmap Heap Scan on request_participants p  (cost=95.58..2993.25 rows=1559 width=8) (actual rows=7290.00 loops=1)
                                                                    Recheck Cond: (employee_id = '10'::smallint)
                                                                    Filter: ((role_in_request)::text = 'TECHNICIAN'::text)
                                                                    Rows Removed by Filter: 1226
                                                                    Heap Blocks: exact=2705
                                                                    Buffers: shared hit=2713
                                                                    ->  Bitmap Index Scan on idx_request_participants_employee_id  (cost=0.00..94.92 rows=8349 width=0) (actual rows=8516.00 loops=1)
                                                                          Index Cond: (employee_id = '10'::smallint)
                                                                          Index Searches: 1
                                                                          Buffers: shared hit=8
                                      ->  Index Scan using equipment_pkey on equipment e  (cost=0.28..0.31 rows=1 width=532) (actual rows=1.00 loops=20)
                                            Index Cond: (equipment_id = r.equipment_id)
                                            Index Searches: 20
                                            Buffers: shared hit=60
                                ->  Index Scan using rooms_pkey on rooms rm  (cost=0.14..0.17 rows=1 width=304) (actual rows=1.00 loops=20)
                                      Index Cond: (room_id = e.room_id)
                                      Index Searches: 20
                                      Buffers: shared hit=40
                          ->  Memoize  (cost=0.16..0.18 rows=1 width=266) (actual rows=1.00 loops=20)
                                Cache Key: r.fault_category_id
                                Cache Mode: logical
                                Hits: 17  Misses: 3  Evictions: 0  Overflows: 0  Memory Usage: 1kB
                                Buffers: shared hit=6
                                ->  Index Scan using fault_categories_pkey on fault_categories c  (cost=0.15..0.17 rows=1 width=266) (actual rows=1.00 loops=3)
                                      Index Cond: (fault_category_id = r.fault_category_id)
                                      Index Searches: 3
                                      Buffers: shared hit=6
                    ->  Index Scan using request_participants_pkey on request_participants assigned  (cost=0.42..0.59 rows=1 width=16) (actual rows=1.00 loops=20)
                          Index Cond: ((request_id = r.request_id) AND ((role_in_request)::text = 'TECHNICIAN'::text))
                          Index Searches: 20
                          Buffers: shared hit=80
              ->  Memoize  (cost=0.15..0.17 rows=1 width=386) (actual rows=1.00 loops=20)
                    Cache Key: assigned.employee_id
                    Cache Mode: logical
                    Hits: 19  Misses: 1  Evictions: 0  Overflows: 0  Memory Usage: 1kB
                    Buffers: shared hit=2
                    ->  Index Scan using employees_pkey on employees technician  (cost=0.14..0.16 rows=1 width=386) (actual rows=1.00 loops=1)
                          Index Cond: (employee_id = assigned.employee_id)
                          Index Searches: 1
                          Buffers: shared hit=2
        ->  Index Scan using repair_results_pkey on repair_results result  (cost=0.29..0.39 rows=1 width=78) (actual rows=0.90 loops=20)
              Index Cond: (request_id = r.request_id)
              Index Searches: 20
              Buffers: shared hit=58
Planning:
  Buffers: shared hit=56
Planning Time: 6.880 ms
Execution Time: 23.403 ms
```

## Выводы

- Сравнивались три индекса. Частичный `idx_requests_active_created_at` хранит дату создания активных заявок. `idx_repair_works_request_id` и `idx_request_participants_employee_id` ускоряют поиск работ по заявке и участий по сотруднику.
- Больше всего выиграла первая страница очереди Q1. План стал читать активные заявки по индексу в порядке даты, и медиана снизилась с 6,76 до 0,35 мс. В «Моих ремонтах» план начал использовать индекс участий через `Bitmap Index Scan`, медиана снизилась с 32,94 до 23,69 мс.
- Для Q5 за месяц план сохранил параллельное последовательное чтение заявок и работ. Агрегаты вычисляются для строк отчёта и для общей суммы минут. Индекс работ этот план не использовал. В прогоне медиана составила 166,38 мс до и 179,98 мс после. За весь период план использовал индекс работ при соединении. Во фрагменте `BUFFERS` временные чтения сократились с 5235 до 2330 блоков, а итоговая сортировка осталась дисковой. Медиана снизилась с 1075,41 до 960,22 мс. Приведённые планы относятся к последнему из пяти прогонов, а таблица содержит медианы.
- Медиана вставки 8000 работ выросла с 60,2 до 69,9 мс (+16,1%). При такой вставке обслуживается дополнительный индекс `repair_works`. Замер показывает стоимость самого оператора без фиксации и отката.
- Отдельный набор включает 125 296 заявок и 348 423 работы. Такой объём позволяет увидеть изменения плана и стоимость индексов на данных больше демонстрационных. Временное удаление индексов и тестовые вставки выполнялись в отдельной БД, чтобы не влиять на данные и запросы команды. Сервер замера — PostgreSQL 18.7, той же основной версии, что и штатный Compose.
