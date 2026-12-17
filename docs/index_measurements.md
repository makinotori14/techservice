# Замер Q1, Q5 и выборки участий сотрудника до и после индексов

## Условия замера

- Запуск: 17.12.2026; PostgreSQL 16.2 on x86_64-pc-linux-gnu, compiled by gcc (GCC) 10.2.1 20210130, 64-bit
- Соединение: администратор БД; планы определяются данными и схемой, поэтому совпадают с ролью приложения
- Объём данных: repair_requests 125 296, repair_works 348 423, request_participants 338 484, request_status_history 15 097, audit_log 125 396
- Метод: EXPLAIN (ANALYZE, BUFFERS, TIMING OFF, SUMMARY ON), 5 прогонов, медиана Execution Time
- Запросы совпадают с текстами приложения: app/db.py (REQUEST_DETAILS + SQL-пагинация), app/reports_sql.py (WORKLOAD_PERIOD)
- Фазы: «до» - без индексов (скрипт удаляет их перед замером), «после» - индексы из sql/updates/analytics_indexes.sql
- Стоимость записи: один оператор INSERT на 8000 строк repair_works (затем те же строки удаляются и таблица вакуумируется)

## Сводка (медиана, мс)

| Запрос | До | После | Ускорение |
|---|---:|---:|---:|
| Q1 | 6.95 | 0.28 | ×24.6 |
| Q5 | 188.42 | 186.97 | ×1.0 |
| Q5 | 1000.95 | 805.00 | ×1.2 |
| Q2+ | 23.90 | 13.85 | ×1.7 |

Стоимость записи (INSERT 8000 строк repair_works): до 42.7 мс, после 49.2 мс (накладные расходы индексов +15.1%).

## Объём индексов после создания

| Индекс | Размер |
|---|---:|
| idx_requests_active_created_at | 168 kB |
| idx_repair_works_request_id | 5336 kB |
| idx_request_participants_employee_id | 2352 kB |

## Планы до индексов

### Q1: Очередь диспетчера, первая страница (JOIN, фильтры, ORDER BY, LIMIT 20)

```
Limit  (cost=4008.11..4143.51 rows=20 width=1342) (actual rows=20 loops=1)
  Buffers: shared hit=2745
  ->  Nested Loop Left Join  (cost=4008.11..19714.95 rows=2320 width=1342) (actual rows=20 loops=1)
        Buffers: shared hit=2745
        ->  Nested Loop Left Join  (cost=4007.82..15948.21 rows=2320 width=1236) (actual rows=20 loops=1)
              Buffers: shared hit=2705
              ->  Nested Loop Left Join  (cost=4007.66..15874.39 rows=2320 width=1194) (actual rows=20 loops=1)
                    Buffers: shared hit=2687
                    ->  Nested Loop  (cost=4007.24..8846.07 rows=2320 width=1186) (actual rows=20 loops=1)
                          Buffers: shared hit=2617
                          ->  Nested Loop  (cost=4007.08..8787.52 rows=2320 width=936) (actual rows=20 loops=1)
                                Buffers: shared hit=2611
                                ->  Nested Loop  (cost=4006.94..8325.86 rows=2320 width=648) (actual rows=20 loops=1)
                                      Buffers: shared hit=2571
                                      ->  Gather Merge  (cost=4006.66..4799.67 rows=6958 width=132) (actual rows=20 loops=1)
                                            Workers Planned: 1
                                            Workers Launched: 1
                                            Buffers: shared hit=2511
                                            ->  Sort  (cost=3006.65..3016.88 rows=4093 width=132) (actual rows=212 loops=2)
                                                  Sort Key: r.created_at DESC, r.request_id DESC
                                                  Sort Method: quicksort  Memory: 1101kB
                                                  Buffers: shared hit=2511
                                                  Worker 0:  Sort Method: quicksort  Memory: 178kB
                                                  ->  Parallel Bitmap Heap Scan on repair_requests r  (cost=120.81..2761.09 rows=4093 width=132) (actual rows=3366 loops=2)
                                                        Recheck Cond: ((status)::text = ANY ('{NEW,ASSIGNED,IN_PROGRESS}'::text[]))
                                                        Heap Blocks: exact=2089
                                                        Buffers: shared hit=2467
                                                        ->  Bitmap Index Scan on uq_equipment_active_request  (cost=0.00..119.07 rows=6958 width=0) (actual rows=6733 loops=1)
                                                              Buffers: shared hit=20
                                      ->  Index Scan using equipment_pkey on equipment e  (cost=0.28..0.51 rows=1 width=532) (actual rows=1 loops=20)
                                            Index Cond: (equipment_id = r.equipment_id)
                                            Filter: (strpos(lower((inventory_number)::text), ''::text) > 0)
                                            Buffers: shared hit=60
                                ->  Index Scan using rooms_pkey on rooms rm  (cost=0.14..0.20 rows=1 width=304) (actual rows=1 loops=20)
                                      Index Cond: (room_id = e.room_id)
                                      Buffers: shared hit=40
                          ->  Memoize  (cost=0.16..0.18 rows=1 width=266) (actual rows=1 loops=20)
                                Cache Key: r.fault_category_id
                                Cache Mode: logical
                                Hits: 17  Misses: 3  Evictions: 0  Overflows: 0  Memory Usage: 1kB
                                Buffers: shared hit=6
                                ->  Index Scan using fault_categories_pkey on fault_categories c  (cost=0.15..0.17 rows=1 width=266) (actual rows=1 loops=3)
                                      Index Cond: (fault_category_id = r.fault_category_id)
                                      Buffers: shared hit=6
                    ->  Index Scan using request_participants_pkey on request_participants assigned  (cost=0.42..3.03 rows=1 width=16) (actual rows=0 loops=20)
                          Index Cond: ((request_id = r.request_id) AND ((role_in_request)::text = 'TECHNICIAN'::text))
                          Buffers: shared hit=70
              ->  Memoize  (cost=0.15..0.17 rows=1 width=58) (actual rows=0 loops=20)
                    Cache Key: assigned.employee_id
                    Cache Mode: logical
                    Hits: 10  Misses: 10  Evictions: 0  Overflows: 0  Memory Usage: 2kB
                    Buffers: shared hit=18
                    ->  Index Scan using employees_pkey on employees technician  (cost=0.14..0.16 rows=1 width=58) (actual rows=1 loops=10)
                          Index Cond: (employee_id = assigned.employee_id)
                          Buffers: shared hit=18
        ->  Index Scan using repair_results_pkey on repair_results result  (cost=0.29..1.62 rows=1 width=114) (actual rows=0 loops=20)
              Index Cond: (request_id = r.request_id)
              Buffers: shared hit=40
Planning:
  Buffers: shared hit=60
Planning Time: 2.279 ms
Execution Time: 5.849 ms
```

### Q5: Трудозатраты за самый загруженный месяц 2025-10-01 (VIEW v_request_workload)

```
Sort  (cost=53894.27..53952.96 rows=23476 width=392) (actual rows=8550 loops=1)
  Sort Key: v_request_workload.total_minutes DESC, v_request_workload.request_id
  Sort Method: quicksort  Memory: 1814kB
  Buffers: shared hit=22706
  InitPlan 1 (returns $2)
    ->  Aggregate  (cost=23801.85..23801.86 rows=1 width=32) (actual rows=1 loops=1)
          Buffers: shared hit=11353
          ->  GroupAggregate  (cost=19142.10..23508.40 rows=23476 width=368) (actual rows=8550 loops=1)
                Group Key: r_1.request_id, c_1.name, tech_1.full_name
                Buffers: shared hit=11353
                ->  Incremental Sort  (cost=19142.10..23038.88 rows=23476 width=340) (actual rows=25207 loops=1)
                      Sort Key: r_1.request_id, c_1.name, tech_1.full_name
                      Presorted Key: r_1.request_id
                      Full-sort Groups: 760  Sort Method: quicksort  Average Memory: 29kB  Peak Memory: 29kB
                      Buffers: shared hit=11353
                      ->  Nested Loop  (cost=19141.69..22403.39 rows=23476 width=340) (actual rows=25207 loops=1)
                            Buffers: shared hit=11353
                            ->  Gather Merge  (cost=19141.54..21817.11 rows=23476 width=90) (actual rows=25207 loops=1)
                                  Workers Planned: 1
                                  Workers Launched: 1
                                  Buffers: shared hit=11347
                                  ->  Sort  (cost=18141.53..18176.05 rows=13809 width=90) (actual rows=12604 loops=2)
                                        Sort Key: r_1.request_id
                                        Sort Method: quicksort  Memory: 1982kB
                                        Buffers: shared hit=11347
                                        Worker 0:  Sort Method: quicksort  Memory: 1762kB
                                        ->  Hash Left Join  (cost=11560.01..17191.93 rows=13809 width=90) (actual rows=12604 loops=2)
                                              Hash Cond: (p_1.employee_id = tech_1.employee_id)
                                              Buffers: shared hit=11310
                                              ->  Parallel Hash Right Join  (cost=11554.76..17148.89 rows=13809 width=48) (actual rows=12604 loops=2)
                                                    Hash Cond: (p_1.request_id = r_1.request_id)
                                                    Buffers: shared hit=11304
                                                    ->  Parallel Seq Scan on request_participants p_1  (cost=0.00..5312.85 rows=62082 width=16) (actual rows=53297 loops=2)
                                                          Filter: ((role_in_request)::text = 'TECHNICIAN'::text)
                                                          Rows Removed by Filter: 115945
                                                          Buffers: shared hit=2824
                                                    ->  Parallel Hash  (cost=11432.49..11432.49 rows=9782 width=40) (actual rows=12604 loops=2)
                                                          Buckets: 32768  Batches: 1  Memory Usage: 2272kB
                                                          Buffers: shared hit=8432
                                                          ->  Parallel Hash Right Join  (cost=3751.63..11432.49 rows=9782 width=40) (actual rows=12604 loops=2)
                                                                Hash Cond: (w_1.request_id = r_1.request_id)
                                                                Buffers: shared hit=8432
                                                                ->  Parallel Seq Scan on repair_works w_1  (cost=0.00..7299.76 rows=145176 width=12) (actual rows=174212 loops=2)
                                                                      Buffers: shared hit=5848
                                                                ->  Parallel Hash  (cost=3689.55..3689.55 rows=4966 width=36) (actual rows=4275 loops=2)
                                                                      Buckets: 16384  Batches: 1  Memory Usage: 768kB
                                                                      Buffers: shared hit=2584
                                                                      ->  Parallel Seq Scan on repair_requests r_1  (cost=0.00..3689.55 rows=4966 width=36) (actual rows=4275 loops=2)
                                                                            Filter: ((created_at >= '2025-10-01'::date) AND (created_at < '2025-11-01'::date))
                                                                            Rows Removed by Filter: 58373
                                                                            Buffers: shared hit=2584
                                              ->  Hash  (cost=4.00..4.00 rows=100 width=58) (actual rows=100 loops=2)
                                                    Buckets: 1024  Batches: 1  Memory Usage: 18kB
                                                    Buffers: shared hit=6
                                                    ->  Seq Scan on employees tech_1  (cost=0.00..4.00 rows=100 width=58) (actual rows=100 loops=2)
                                                          Buffers: shared hit=6
                            ->  Memoize  (cost=0.16..0.18 rows=1 width=266) (actual rows=1 loops=25207)
                                  Cache Key: r_1.fault_category_id
                                  Cache Mode: logical
                                  Hits: 25204  Misses: 3  Evictions: 0  Overflows: 0  Memory Usage: 1kB
                                  Buffers: shared hit=6
                                  ->  Index Scan using fault_categories_pkey on fault_categories c_1  (cost=0.15..0.17 rows=1 width=266) (actual rows=1 loops=3)
                                        Index Cond: (fault_category_id = r_1.fault_category_id)
                                        Buffers: shared hit=6
  ->  Subquery Scan on v_request_workload  (cost=19142.10..24212.68 rows=23476 width=392) (actual rows=8550 loops=1)
        Buffers: shared hit=17873
        ->  GroupAggregate  (cost=19142.10..23684.47 rows=23476 width=368) (actual rows=8550 loops=1)
              Group Key: r.request_id, c.name, tech.full_name
              Buffers: shared hit=11353
              ->  Incremental Sort  (cost=19142.10..23038.88 rows=23476 width=356) (actual rows=25207 loops=1)
                    Sort Key: r.request_id, c.name, tech.full_name
                    Presorted Key: r.request_id
                    Full-sort Groups: 760  Sort Method: quicksort  Average Memory: 30kB  Peak Memory: 30kB
                    Buffers: shared hit=11353
                    ->  Nested Loop  (cost=19141.69..22403.39 rows=23476 width=356) (actual rows=25207 loops=1)
                          Buffers: shared hit=11353
                          ->  Gather Merge  (cost=19141.54..21817.11 rows=23476 width=106) (actual rows=25207 loops=1)
                                Workers Planned: 1
                                Workers Launched: 1
                                Buffers: shared hit=11347
                                ->  Sort  (cost=18141.53..18176.05 rows=13809 width=106) (actual rows=12604 loops=2)
                                      Sort Key: r.request_id
                                      Sort Method: quicksort  Memory: 2305kB
                                      Buffers: shared hit=11347
                                      Worker 0:  Sort Method: quicksort  Memory: 1922kB
                                      ->  Hash Left Join  (cost=11560.01..17191.93 rows=13809 width=106) (actual rows=12604 loops=2)
                                            Hash Cond: (p.employee_id = tech.employee_id)
                                            Buffers: shared hit=11310
                                            ->  Parallel Hash Right Join  (cost=11554.76..17148.89 rows=13809 width=64) (actual rows=12604 loops=2)
                                                  Hash Cond: (p.request_id = r.request_id)
                                                  Buffers: shared hit=11304
                                                  ->  Parallel Seq Scan on request_participants p  (cost=0.00..5312.85 rows=62082 width=16) (actual rows=53297 loops=2)
                                                        Filter: ((role_in_request)::text = 'TECHNICIAN'::text)
                                                        Rows Removed by Filter: 115945
                                                        Buffers: shared hit=2824
                                                  ->  Parallel Hash  (cost=11432.49..11432.49 rows=9782 width=56) (actual rows=12604 loops=2)
                                                        Buckets: 32768  Batches: 1  Memory Usage: 2624kB
                                                        Buffers: shared hit=8432
                                                        ->  Parallel Hash Right Join  (cost=3751.63..11432.49 rows=9782 width=56) (actual rows=12604 loops=2)
                                                              Hash Cond: (w.request_id = r.request_id)
                                                              Buffers: shared hit=8432
                                                              ->  Parallel Seq Scan on repair_works w  (cost=0.00..7299.76 rows=145176 width=28) (actual rows=174212 loops=2)
                                                                    Buffers: shared hit=5848
                                                              ->  Parallel Hash  (cost=3689.55..3689.55 rows=4966 width=36) (actual rows=4275 loops=2)
                                                                    Buckets: 16384  Batches: 1  Memory Usage: 768kB
                                                                    Buffers: shared hit=2584
                                                                    ->  Parallel Seq Scan on repair_requests r  (cost=0.00..3689.55 rows=4966 width=36) (actual rows=4275 loops=2)
                                                                          Filter: ((created_at >= '2025-10-01'::date) AND (created_at < '2025-11-01'::date))
                                                                          Rows Removed by Filter: 58373
                                                                          Buffers: shared hit=2584
                                            ->  Hash  (cost=4.00..4.00 rows=100 width=58) (actual rows=100 loops=2)
                                                  Buckets: 1024  Batches: 1  Memory Usage: 18kB
                                                  Buffers: shared hit=6
                                                  ->  Seq Scan on employees tech  (cost=0.00..4.00 rows=100 width=58) (actual rows=100 loops=2)
                                                        Buffers: shared hit=6
                          ->  Memoize  (cost=0.16..0.18 rows=1 width=266) (actual rows=1 loops=25207)
                                Cache Key: r.fault_category_id
                                Cache Mode: logical
                                Hits: 25204  Misses: 3  Evictions: 0  Overflows: 0  Memory Usage: 1kB
                                Buffers: shared hit=6
                                ->  Index Scan using fault_categories_pkey on fault_categories c  (cost=0.15..0.17 rows=1 width=266) (actual rows=1 loops=3)
                                      Index Cond: (fault_category_id = r.fault_category_id)
                                      Buffers: shared hit=6
Planning:
  Buffers: shared hit=62
Planning Time: 0.839 ms
Execution Time: 182.913 ms
```

### Q5: Трудозатраты за весь период набора 2025-01-06..2026-09-07 (VIEW v_request_workload)

```
Sort  (cost=370333.15..371204.03 rows=348353 width=392) (actual rows=125296 loops=1)
  Sort Key: v_request_workload.total_minutes DESC, v_request_workload.request_id
  Sort Method: external merge  Disk: 18656kB
  Buffers: shared hit=22764, temp read=15415 written=15450
  InitPlan 1 (returns $1)
    ->  Aggregate  (cost=103348.54..103348.55 rows=1 width=32) (actual rows=1 loops=1)
          Buffers: shared hit=11382, temp read=6106 written=6120
          ->  Finalize GroupAggregate  (cost=55834.71..98994.12 rows=348353 width=368) (actual rows=125296 loops=1)
                Group Key: r_1.request_id, c_1.name, tech_1.full_name
                Buffers: shared hit=11382, temp read=6106 written=6120
                ->  Gather Merge  (cost=55834.71..92607.65 rows=290294 width=344) (actual rows=126878 loops=1)
                      Workers Planned: 2
                      Workers Launched: 2
                      Buffers: shared hit=11382, temp read=6106 written=6120
                      ->  Partial GroupAggregate  (cost=54834.69..58100.50 rows=145147 width=344) (actual rows=42293 loops=3)
                            Group Key: r_1.request_id, c_1.name, tech_1.full_name
                            Buffers: shared hit=11382, temp read=6106 written=6120
                            ->  Sort  (cost=54834.69..55197.56 rows=145147 width=340) (actual rows=123017 loops=3)
                                  Sort Key: r_1.request_id, c_1.name, tech_1.full_name
                                  Sort Method: external merge  Disk: 21416kB
                                  Buffers: shared hit=11382, temp read=6106 written=6120
                                  Worker 0:  Sort Method: external merge  Disk: 13384kB
                                  Worker 1:  Sort Method: external merge  Disk: 14048kB
                                  ->  Hash Left Join  (cost=10720.87..19566.90 rows=145147 width=340) (actual rows=123017 loops=3)
                                        Hash Cond: (p_1.employee_id = tech_1.employee_id)
                                        Buffers: shared hit=11292
                                        ->  Parallel Hash Left Join  (cost=10715.62..19164.50 rows=145147 width=298) (actual rows=123017 loops=3)
                                              Hash Cond: (r_1.request_id = p_1.request_id)
                                              Buffers: shared hit=11283
                                              ->  Hash Join  (cost=4626.74..12694.60 rows=145147 width=290) (actual rows=123017 loops=3)
                                                    Hash Cond: (r_1.fault_category_id = c_1.fault_category_id)
                                                    Buffers: shared hit=8435
                                                    ->  Parallel Hash Right Join  (cost=4610.67..12291.53 rows=145147 width=40) (actual rows=123017 loops=3)
                                                          Hash Cond: (w_1.request_id = r_1.request_id)
                                                          Buffers: shared hit=8432
                                                          ->  Parallel Seq Scan on repair_works w_1  (cost=0.00..7299.76 rows=145176 width=12) (actual rows=116141 loops=3)
                                                                Buffers: shared hit=5848
                                                          ->  Parallel Hash  (cost=3689.55..3689.55 rows=73689 width=36) (actual rows=41765 loops=3)
                                                                Buckets: 131072  Batches: 1  Memory Usage: 9984kB
                                                                Buffers: shared hit=2584
                                                                ->  Parallel Seq Scan on repair_requests r_1  (cost=0.00..3689.55 rows=73689 width=36) (actual rows=41765 loops=3)
                                                                      Filter: ((created_at >= '2025-01-06'::date) AND (created_at < '2026-09-08'::date))
                                                                      Buffers: shared hit=2584
                                                    ->  Hash  (cost=12.70..12.70 rows=270 width=266) (actual rows=3 loops=3)
                                                          Buckets: 1024  Batches: 1  Memory Usage: 9kB
                                                          Buffers: shared hit=3
                                                          ->  Seq Scan on fault_categories c_1  (cost=0.00..12.70 rows=270 width=266) (actual rows=3 loops=3)
                                                                Buffers: shared hit=3
                                              ->  Parallel Hash  (cost=5312.85..5312.85 rows=62082 width=16) (actual rows=35531 loops=3)
                                                    Buckets: 131072  Batches: 1  Memory Usage: 6048kB
                                                    Buffers: shared hit=2824
                                                    ->  Parallel Seq Scan on request_participants p_1  (cost=0.00..5312.85 rows=62082 width=16) (actual rows=35531 loops=3)
                                                          Filter: ((role_in_request)::text = 'TECHNICIAN'::text)
                                                          Rows Removed by Filter: 77297
                                                          Buffers: shared hit=2824
                                        ->  Hash  (cost=4.00..4.00 rows=100 width=58) (actual rows=100 loops=3)
                                              Buckets: 1024  Batches: 1  Memory Usage: 18kB
                                              Buffers: shared hit=9
                                              ->  Seq Scan on employees tech_1  (cost=0.00..4.00 rows=100 width=58) (actual rows=100 loops=3)
                                                    Buffers: shared hit=9
  ->  Subquery Scan on v_request_workload  (cost=56825.21..111088.37 rows=348353 width=392) (actual rows=125296 loops=1)
        Buffers: shared hit=16496, temp read=9654 written=9676
        ->  Finalize GroupAggregate  (cost=56825.21..103250.43 rows=348353 width=368) (actual rows=125296 loops=1)
              Group Key: r.request_id, c.name, tech.full_name
              Buffers: shared hit=11382, temp read=6977 written=6993
              ->  Gather Merge  (cost=56825.21..94686.76 rows=290294 width=368) (actual rows=126974 loops=1)
                    Workers Planned: 2
                    Workers Launched: 2
                    Buffers: shared hit=11382, temp read=6977 written=6993
                    ->  Partial GroupAggregate  (cost=55825.19..60179.60 rows=145147 width=368) (actual rows=42325 loops=3)
                          Group Key: r.request_id, c.name, tech.full_name
                          Buffers: shared hit=11382, temp read=6977 written=6993
                          ->  Sort  (cost=55825.19..56188.06 rows=145147 width=356) (actual rows=123017 loops=3)
                                Sort Key: r.request_id, c.name, tech.full_name
                                Sort Method: external merge  Disk: 20312kB
                                Buffers: shared hit=11382, temp read=6977 written=6993
                                Worker 0:  Sort Method: external merge  Disk: 12648kB
                                Worker 1:  Sort Method: external merge  Disk: 22856kB
                                ->  Hash Left Join  (cost=10720.87..19566.90 rows=145147 width=356) (actual rows=123017 loops=3)
                                      Hash Cond: (p.employee_id = tech.employee_id)
                                      Buffers: shared hit=11292
                                      ->  Parallel Hash Left Join  (cost=10715.62..19164.50 rows=145147 width=314) (actual rows=123017 loops=3)
                                            Hash Cond: (r.request_id = p.request_id)
                                            Buffers: shared hit=11283
                                            ->  Hash Join  (cost=4626.74..12694.60 rows=145147 width=306) (actual rows=123017 loops=3)
                                                  Hash Cond: (r.fault_category_id = c.fault_category_id)
                                                  Buffers: shared hit=8435
                                                  ->  Parallel Hash Right Join  (cost=4610.67..12291.53 rows=145147 width=56) (actual rows=123017 loops=3)
                                                        Hash Cond: (w.request_id = r.request_id)
                                                        Buffers: shared hit=8432
                                                        ->  Parallel Seq Scan on repair_works w  (cost=0.00..7299.76 rows=145176 width=28) (actual rows=116141 loops=3)
                                                              Buffers: shared hit=5848
                                                        ->  Parallel Hash  (cost=3689.55..3689.55 rows=73689 width=36) (actual rows=41765 loops=3)
                                                              Buckets: 131072  Batches: 1  Memory Usage: 9984kB
                                                              Buffers: shared hit=2584
                                                              ->  Parallel Seq Scan on repair_requests r  (cost=0.00..3689.55 rows=73689 width=36) (actual rows=41765 loops=3)
                                                                    Filter: ((created_at >= '2025-01-06'::date) AND (created_at < '2026-09-08'::date))
                                                                    Buffers: shared hit=2584
                                                  ->  Hash  (cost=12.70..12.70 rows=270 width=266) (actual rows=3 loops=3)
                                                        Buckets: 1024  Batches: 1  Memory Usage: 9kB
                                                        Buffers: shared hit=3
                                                        ->  Seq Scan on fault_categories c  (cost=0.00..12.70 rows=270 width=266) (actual rows=3 loops=3)
                                                              Buffers: shared hit=3
                                            ->  Parallel Hash  (cost=5312.85..5312.85 rows=62082 width=16) (actual rows=35531 loops=3)
                                                  Buckets: 131072  Batches: 1  Memory Usage: 6080kB
                                                  Buffers: shared hit=2824
                                                  ->  Parallel Seq Scan on request_participants p  (cost=0.00..5312.85 rows=62082 width=16) (actual rows=35531 loops=3)
                                                        Filter: ((role_in_request)::text = 'TECHNICIAN'::text)
                                                        Rows Removed by Filter: 77297
                                                        Buffers: shared hit=2824
                                      ->  Hash  (cost=4.00..4.00 rows=100 width=58) (actual rows=100 loops=3)
                                            Buckets: 1024  Batches: 1  Memory Usage: 18kB
                                            Buffers: shared hit=9
                                            ->  Seq Scan on employees tech  (cost=0.00..4.00 rows=100 width=58) (actual rows=100 loops=3)
                                                  Buffers: shared hit=9
Planning:
  Buffers: shared hit=62
Planning Time: 0.958 ms
Execution Time: 996.164 ms
```

### Q2+: Выборка участий сотрудника «Модест Иосифович Суворов», первая страница (EXISTS, ORDER BY, LIMIT 20)

```
Limit  (cost=10425.15..10454.79 rows=20 width=853) (actual rows=20 loops=1)
  Buffers: shared hit=5736
  ->  Nested Loop Left Join  (cost=10425.15..14226.42 rows=2565 width=853) (actual rows=20 loops=1)
        Buffers: shared hit=5736
        ->  Nested Loop Left Join  (cost=10424.86..13244.16 rows=2565 width=747) (actual rows=20 loops=1)
              Buffers: shared hit=5678
              ->  Nested Loop Left Join  (cost=10424.71..13164.27 rows=2565 width=705) (actual rows=20 loops=1)
                    Buffers: shared hit=5676
                    ->  Nested Loop  (cost=10424.29..11660.77 rows=2565 width=697) (actual rows=20 loops=1)
                          Buffers: shared hit=5596
                          ->  Nested Loop  (cost=10424.13..11596.14 rows=2565 width=447) (actual rows=20 loops=1)
                                Buffers: shared hit=5590
                                ->  Nested Loop  (cost=10423.97..11527.09 rows=2565 width=159) (actual rows=20 loops=1)
                                      Buffers: shared hit=5560
                                      ->  Gather Merge  (cost=10423.69..10716.02 rows=2565 width=132) (actual rows=20 loops=1)
                                            Workers Planned: 1
                                            Workers Launched: 1
                                            Buffers: shared hit=5500
                                            ->  Sort  (cost=9423.68..9427.45 rows=1509 width=132) (actual rows=210 loops=2)
                                                  Sort Key: r.created_at DESC, r.request_id DESC
                                                  Sort Method: quicksort  Memory: 723kB
                                                  Buffers: shared hit=5500
                                                  Worker 0:  Sort Method: quicksort  Memory: 615kB
                                                  ->  Parallel Hash Join  (cost=5829.49..9344.01 rows=1509 width=132) (actual rows=3645 loops=2)
                                                        Hash Cond: (r.request_id = p.request_id)
                                                        Buffers: shared hit=5456
                                                        ->  Parallel Seq Scan on repair_requests r  (cost=0.00..3321.04 rows=73704 width=132) (actual rows=62648 loops=2)
                                                              Buffers: shared hit=2584
                                                        ->  Parallel Hash  (cost=5810.62..5810.62 rows=1509 width=8) (actual rows=3645 loops=2)
                                                              Buckets: 8192 (originally 4096)  Batches: 1 (originally 1)  Memory Usage: 384kB
                                                              Buffers: shared hit=2824
                                                              ->  Parallel Seq Scan on request_participants p  (cost=0.00..5810.62 rows=1509 width=8) (actual rows=3645 loops=2)
                                                                    Filter: ((employee_id = '10'::smallint) AND ((role_in_request)::text = 'TECHNICIAN'::text))
                                                                    Rows Removed by Filter: 165597
                                                                    Buffers: shared hit=2824
                                      ->  Index Scan using equipment_pkey on equipment e  (cost=0.29..0.32 rows=1 width=43) (actual rows=1 loops=20)
                                            Index Cond: (equipment_id = r.equipment_id)
                                            Buffers: shared hit=60
                                ->  Memoize  (cost=0.15..0.17 rows=1 width=304) (actual rows=1 loops=20)
                                      Cache Key: e.room_id
                                      Cache Mode: logical
                                      Hits: 5  Misses: 15  Evictions: 0  Overflows: 0  Memory Usage: 2kB
                                      Buffers: shared hit=30
                                      ->  Index Scan using rooms_pkey on rooms rm  (cost=0.14..0.16 rows=1 width=304) (actual rows=1 loops=15)
                                            Index Cond: (room_id = e.room_id)
                                            Buffers: shared hit=30
                          ->  Memoize  (cost=0.16..0.18 rows=1 width=266) (actual rows=1 loops=20)
                                Cache Key: r.fault_category_id
                                Cache Mode: logical
                                Hits: 17  Misses: 3  Evictions: 0  Overflows: 0  Memory Usage: 1kB
                                Buffers: shared hit=6
                                ->  Index Scan using fault_categories_pkey on fault_categories c  (cost=0.15..0.17 rows=1 width=266) (actual rows=1 loops=3)
                                      Index Cond: (fault_category_id = r.fault_category_id)
                                      Buffers: shared hit=6
                    ->  Index Scan using request_participants_pkey on request_participants assigned  (cost=0.42..0.59 rows=1 width=16) (actual rows=1 loops=20)
                          Index Cond: ((request_id = r.request_id) AND ((role_in_request)::text = 'TECHNICIAN'::text))
                          Buffers: shared hit=80
              ->  Memoize  (cost=0.15..0.17 rows=1 width=58) (actual rows=1 loops=20)
                    Cache Key: assigned.employee_id
                    Cache Mode: logical
                    Hits: 19  Misses: 1  Evictions: 0  Overflows: 0  Memory Usage: 1kB
                    Buffers: shared hit=2
                    ->  Index Scan using employees_pkey on employees technician  (cost=0.14..0.16 rows=1 width=58) (actual rows=1 loops=1)
                          Index Cond: (employee_id = assigned.employee_id)
                          Buffers: shared hit=2
        ->  Index Scan using repair_results_pkey on repair_results result  (cost=0.29..0.38 rows=1 width=114) (actual rows=1 loops=20)
              Index Cond: (request_id = r.request_id)
              Buffers: shared hit=58
Planning:
  Buffers: shared hit=94
Planning Time: 5.774 ms
Execution Time: 21.840 ms
```

## Планы после индексов

### Q1: Очередь диспетчера, первая страница (JOIN, фильтры, ORDER BY, LIMIT 20)

```
Limit  (cost=12.58..229.73 rows=20 width=853) (actual rows=20 loops=1)
  Buffers: shared hit=258
  ->  Incremental Sort  (cost=12.58..25191.32 rows=2319 width=853) (actual rows=20 loops=1)
        Sort Key: r.created_at DESC, r.request_id DESC
        Presorted Key: r.created_at
        Full-sort Groups: 1  Sort Method: quicksort  Average Memory: 32kB  Peak Memory: 32kB
        Buffers: shared hit=258
        ->  Nested Loop Left Join  (cost=1.75..25086.97 rows=2319 width=853) (actual rows=21 loops=1)
              Buffers: shared hit=258
              ->  Nested Loop Left Join  (cost=1.46..21321.85 rows=2319 width=747) (actual rows=21 loops=1)
                    Buffers: shared hit=216
                    ->  Nested Loop Left Join  (cost=1.30..21248.06 rows=2319 width=705) (actual rows=21 loops=1)
                          Buffers: shared hit=198
                          ->  Nested Loop  (cost=0.88..14222.76 rows=2319 width=697) (actual rows=21 loops=1)
                                Buffers: shared hit=124
                                ->  Nested Loop  (cost=0.72..14164.24 rows=2319 width=447) (actual rows=21 loops=1)
                                      Buffers: shared hit=118
                                      ->  Nested Loop  (cost=0.57..14101.21 rows=2319 width=159) (actual rows=21 loops=1)
                                            Buffers: shared hit=86
                                            ->  Index Scan using idx_requests_active_created_at on repair_requests r  (cost=0.28..10522.83 rows=6958 width=132) (actual rows=21 loops=1)
                                                  Buffers: shared hit=23
                                            ->  Index Scan using equipment_pkey on equipment e  (cost=0.29..0.51 rows=1 width=43) (actual rows=1 loops=21)
                                                  Index Cond: (equipment_id = r.equipment_id)
                                                  Filter: (strpos(lower((inventory_number)::text), ''::text) > 0)
                                                  Buffers: shared hit=63
                                      ->  Memoize  (cost=0.15..0.18 rows=1 width=304) (actual rows=1 loops=21)
                                            Cache Key: e.room_id
                                            Cache Mode: logical
                                            Hits: 5  Misses: 16  Evictions: 0  Overflows: 0  Memory Usage: 3kB
                                            Buffers: shared hit=32
                                            ->  Index Scan using rooms_pkey on rooms rm  (cost=0.14..0.17 rows=1 width=304) (actual rows=1 loops=16)
                                                  Index Cond: (room_id = e.room_id)
                                                  Buffers: shared hit=32
                                ->  Memoize  (cost=0.16..0.18 rows=1 width=266) (actual rows=1 loops=21)
                                      Cache Key: r.fault_category_id
                                      Cache Mode: logical
                                      Hits: 18  Misses: 3  Evictions: 0  Overflows: 0  Memory Usage: 1kB
                                      Buffers: shared hit=6
                                      ->  Index Scan using fault_categories_pkey on fault_categories c  (cost=0.15..0.17 rows=1 width=266) (actual rows=1 loops=3)
                                            Index Cond: (fault_category_id = r.fault_category_id)
                                            Buffers: shared hit=6
                          ->  Index Scan using request_participants_pkey on request_participants assigned  (cost=0.42..3.03 rows=1 width=16) (actual rows=1 loops=21)
                                Index Cond: ((request_id = r.request_id) AND ((role_in_request)::text = 'TECHNICIAN'::text))
                                Buffers: shared hit=74
                    ->  Memoize  (cost=0.15..0.17 rows=1 width=58) (actual rows=1 loops=21)
                          Cache Key: assigned.employee_id
                          Cache Mode: logical
                          Hits: 11  Misses: 10  Evictions: 0  Overflows: 0  Memory Usage: 2kB
                          Buffers: shared hit=18
                          ->  Index Scan using employees_pkey on employees technician  (cost=0.14..0.16 rows=1 width=58) (actual rows=1 loops=10)
                                Index Cond: (employee_id = assigned.employee_id)
                                Buffers: shared hit=18
              ->  Index Scan using repair_results_pkey on repair_results result  (cost=0.29..1.62 rows=1 width=114) (actual rows=0 loops=21)
                    Index Cond: (request_id = r.request_id)
                    Buffers: shared hit=42
Planning:
  Buffers: shared hit=66
Planning Time: 2.820 ms
Execution Time: 0.263 ms
```

### Q5: Трудозатраты за самый загруженный месяц 2025-10-01 (VIEW v_request_workload)

```
Sort  (cost=54657.28..54717.32 rows=24015 width=392) (actual rows=8550 loops=1)
  Sort Key: v_request_workload.total_minutes DESC, v_request_workload.request_id
  Sort Method: quicksort  Memory: 1814kB
  Buffers: shared hit=22966
  InitPlan 1 (returns $2)
    ->  Aggregate  (cost=24109.86..24109.87 rows=1 width=32) (actual rows=1 loops=1)
          Buffers: shared hit=11483
          ->  GroupAggregate  (cost=19343.08..23809.67 rows=24015 width=368) (actual rows=8550 loops=1)
                Group Key: r_1.request_id, c_1.name, tech_1.full_name
                Buffers: shared hit=11483
                ->  Incremental Sort  (cost=19343.08..23329.37 rows=24015 width=340) (actual rows=25753 loops=1)
                      Sort Key: r_1.request_id, c_1.name, tech_1.full_name
                      Presorted Key: r_1.request_id
                      Full-sort Groups: 776  Sort Method: quicksort  Average Memory: 29kB  Peak Memory: 29kB
                      Buffers: shared hit=11483
                      ->  Nested Loop  (cost=19342.67..22679.24 rows=24015 width=340) (actual rows=25753 loops=1)
                            Buffers: shared hit=11483
                            ->  Gather Merge  (cost=19342.51..22079.51 rows=24015 width=90) (actual rows=25753 loops=1)
                                  Workers Planned: 1
                                  Workers Launched: 1
                                  Buffers: shared hit=11477
                                  ->  Sort  (cost=18342.50..18377.81 rows=14126 width=90) (actual rows=12876 loops=2)
                                        Sort Key: r_1.request_id
                                        Sort Method: quicksort  Memory: 1989kB
                                        Buffers: shared hit=11477
                                        Worker 0:  Sort Method: quicksort  Memory: 1820kB
                                        ->  Hash Left Join  (cost=11734.90..17368.79 rows=14126 width=90) (actual rows=12876 loops=2)
                                              Hash Cond: (p_1.employee_id = tech_1.employee_id)
                                              Buffers: shared hit=11440
                                              ->  Parallel Hash Right Join  (cost=11729.65..17324.89 rows=14126 width=48) (actual rows=12876 loops=2)
                                                    Hash Cond: (p_1.request_id = r_1.request_id)
                                                    Buffers: shared hit=11434
                                                    ->  Parallel Seq Scan on request_participants p_1  (cost=0.00..5312.85 rows=62082 width=16) (actual rows=53297 loops=2)
                                                          Filter: ((role_in_request)::text = 'TECHNICIAN'::text)
                                                          Rows Removed by Filter: 115945
                                                          Buffers: shared hit=2824
                                                    ->  Parallel Hash  (cost=11604.57..11604.57 rows=10006 width=40) (actual rows=12876 loops=2)
                                                          Buckets: 32768  Batches: 1  Memory Usage: 2304kB
                                                          Buffers: shared hit=8562
                                                          ->  Parallel Hash Right Join  (cost=3751.63..11604.57 rows=10006 width=40) (actual rows=12876 loops=2)
                                                                Hash Cond: (w_1.request_id = r_1.request_id)
                                                                Buffers: shared hit=8562
                                                                ->  Parallel Seq Scan on repair_works w_1  (cost=0.00..7463.10 rows=148510 width=12) (actual rows=178212 loops=2)
                                                                      Buffers: shared hit=5978
                                                                ->  Parallel Hash  (cost=3689.55..3689.55 rows=4966 width=36) (actual rows=4275 loops=2)
                                                                      Buckets: 16384  Batches: 1  Memory Usage: 768kB
                                                                      Buffers: shared hit=2584
                                                                      ->  Parallel Seq Scan on repair_requests r_1  (cost=0.00..3689.55 rows=4966 width=36) (actual rows=4275 loops=2)
                                                                            Filter: ((created_at >= '2025-10-01'::date) AND (created_at < '2025-11-01'::date))
                                                                            Rows Removed by Filter: 58373
                                                                            Buffers: shared hit=2584
                                              ->  Hash  (cost=4.00..4.00 rows=100 width=58) (actual rows=100 loops=2)
                                                    Buckets: 1024  Batches: 1  Memory Usage: 18kB
                                                    Buffers: shared hit=6
                                                    ->  Seq Scan on employees tech_1  (cost=0.00..4.00 rows=100 width=58) (actual rows=100 loops=2)
                                                          Buffers: shared hit=6
                            ->  Memoize  (cost=0.16..0.18 rows=1 width=266) (actual rows=1 loops=25753)
                                  Cache Key: r_1.fault_category_id
                                  Cache Mode: logical
                                  Hits: 25750  Misses: 3  Evictions: 0  Overflows: 0  Memory Usage: 1kB
                                  Buffers: shared hit=6
                                  ->  Index Scan using fault_categories_pkey on fault_categories c_1  (cost=0.15..0.17 rows=1 width=266) (actual rows=1 loops=3)
                                        Index Cond: (fault_category_id = r_1.fault_category_id)
                                        Buffers: shared hit=6
  ->  Subquery Scan on v_request_workload  (cost=19343.08..24530.12 rows=24015 width=392) (actual rows=8550 loops=1)
        Buffers: shared hit=18032
        ->  GroupAggregate  (cost=19343.08..23989.78 rows=24015 width=368) (actual rows=8550 loops=1)
              Group Key: r.request_id, c.name, tech.full_name
              Buffers: shared hit=11483
              ->  Incremental Sort  (cost=19343.08..23329.37 rows=24015 width=356) (actual rows=25753 loops=1)
                    Sort Key: r.request_id, c.name, tech.full_name
                    Presorted Key: r.request_id
                    Full-sort Groups: 776  Sort Method: quicksort  Average Memory: 30kB  Peak Memory: 30kB
                    Buffers: shared hit=11483
                    ->  Nested Loop  (cost=19342.67..22679.24 rows=24015 width=356) (actual rows=25753 loops=1)
                          Buffers: shared hit=11483
                          ->  Gather Merge  (cost=19342.51..22079.51 rows=24015 width=106) (actual rows=25753 loops=1)
                                Workers Planned: 1
                                Workers Launched: 1
                                Buffers: shared hit=11477
                                ->  Sort  (cost=18342.50..18377.81 rows=14126 width=106) (actual rows=12876 loops=2)
                                      Sort Key: r.request_id
                                      Sort Method: quicksort  Memory: 2188kB
                                      Buffers: shared hit=11477
                                      Worker 0:  Sort Method: quicksort  Memory: 2114kB
                                      ->  Hash Left Join  (cost=11734.90..17368.79 rows=14126 width=106) (actual rows=12876 loops=2)
                                            Hash Cond: (p.employee_id = tech.employee_id)
                                            Buffers: shared hit=11440
                                            ->  Parallel Hash Right Join  (cost=11729.65..17324.89 rows=14126 width=64) (actual rows=12876 loops=2)
                                                  Hash Cond: (p.request_id = r.request_id)
                                                  Buffers: shared hit=11434
                                                  ->  Parallel Seq Scan on request_participants p  (cost=0.00..5312.85 rows=62082 width=16) (actual rows=53297 loops=2)
                                                        Filter: ((role_in_request)::text = 'TECHNICIAN'::text)
                                                        Rows Removed by Filter: 115945
                                                        Buffers: shared hit=2824
                                                  ->  Parallel Hash  (cost=11604.57..11604.57 rows=10006 width=56) (actual rows=12876 loops=2)
                                                        Buckets: 32768  Batches: 1  Memory Usage: 2688kB
                                                        Buffers: shared hit=8562
                                                        ->  Parallel Hash Right Join  (cost=3751.63..11604.57 rows=10006 width=56) (actual rows=12876 loops=2)
                                                              Hash Cond: (w.request_id = r.request_id)
                                                              Buffers: shared hit=8562
                                                              ->  Parallel Seq Scan on repair_works w  (cost=0.00..7463.10 rows=148510 width=28) (actual rows=178212 loops=2)
                                                                    Buffers: shared hit=5978
                                                              ->  Parallel Hash  (cost=3689.55..3689.55 rows=4966 width=36) (actual rows=4275 loops=2)
                                                                    Buckets: 16384  Batches: 1  Memory Usage: 736kB
                                                                    Buffers: shared hit=2584
                                                                    ->  Parallel Seq Scan on repair_requests r  (cost=0.00..3689.55 rows=4966 width=36) (actual rows=4275 loops=2)
                                                                          Filter: ((created_at >= '2025-10-01'::date) AND (created_at < '2025-11-01'::date))
                                                                          Rows Removed by Filter: 58373
                                                                          Buffers: shared hit=2584
                                            ->  Hash  (cost=4.00..4.00 rows=100 width=58) (actual rows=100 loops=2)
                                                  Buckets: 1024  Batches: 1  Memory Usage: 18kB
                                                  Buffers: shared hit=6
                                                  ->  Seq Scan on employees tech  (cost=0.00..4.00 rows=100 width=58) (actual rows=100 loops=2)
                                                        Buffers: shared hit=6
                          ->  Memoize  (cost=0.16..0.18 rows=1 width=266) (actual rows=1 loops=25753)
                                Cache Key: r.fault_category_id
                                Cache Mode: logical
                                Hits: 25750  Misses: 3  Evictions: 0  Overflows: 0  Memory Usage: 1kB
                                Buffers: shared hit=6
                                ->  Index Scan using fault_categories_pkey on fault_categories c  (cost=0.15..0.17 rows=1 width=266) (actual rows=1 loops=3)
                                      Index Cond: (fault_category_id = r.fault_category_id)
                                      Buffers: shared hit=6
Planning:
  Buffers: shared hit=82
Planning Time: 0.970 ms
Execution Time: 182.914 ms
```

### Q5: Трудозатраты за весь период набора 2025-01-06..2026-09-07 (VIEW v_request_workload)

```
Sort  (cost=305287.25..306178.13 rows=356352 width=392) (actual rows=125296 loops=1)
  Sort Key: v_request_workload.total_minutes DESC, v_request_workload.request_id
  Sort Method: external merge  Disk: 18672kB
  Buffers: shared hit=50666, temp read=2334 written=2339
  InitPlan 1 (returns $2)
    ->  Aggregate  (cost=69759.09..69759.10 rows=1 width=32) (actual rows=1 loops=1)
          Buffers: shared hit=25333
          ->  GroupAggregate  (cost=1.86..65304.69 rows=356352 width=368) (actual rows=125296 loops=1)
                Group Key: r_1.request_id, c_1.name, tech_1.full_name
                Buffers: shared hit=25333
                ->  Incremental Sort  (cost=1.86..58177.65 rows=356352 width=340) (actual rows=376395 loops=1)
                      Sort Key: r_1.request_id, c_1.name, tech_1.full_name
                      Presorted Key: r_1.request_id
                      Full-sort Groups: 11347  Sort Method: quicksort  Average Memory: 30kB  Peak Memory: 30kB
                      Buffers: shared hit=25333
                      ->  Merge Left Join  (cost=1.45..48530.49 rows=356352 width=340) (actual rows=376395 loops=1)
                            Merge Cond: (r_1.request_id = w_1.request_id)
                            Buffers: shared hit=25333
                            ->  Nested Loop  (cost=1.02..29873.54 rows=125271 width=336) (actual rows=125296 loops=1)
                                  Buffers: shared hit=7489
                                  ->  Merge Left Join  (cost=0.87..26748.01 rows=125271 width=86) (actual rows=125296 loops=1)
                                        Merge Cond: (r_1.request_id = p_1.request_id)
                                        Buffers: shared hit=7483
                                        ->  Index Scan using repair_requests_pkey on repair_requests r_1  (cost=0.29..6475.15 rows=125271 width=36) (actual rows=125296 loops=1)
                                              Filter: ((created_at >= '2025-01-06'::date) AND (created_at < '2026-09-08'::date))
                                              Buffers: shared hit=2962
                                        ->  Materialize  (cost=0.57..18640.66 rows=105539 width=58) (actual rows=106594 loops=1)
                                              Buffers: shared hit=4521
                                              ->  Nested Loop Left Join  (cost=0.57..18376.81 rows=105539 width=58) (actual rows=106594 loops=1)
                                                    Buffers: shared hit=4521
                                                    ->  Index Scan using request_participants_pkey on request_participants p_1  (cost=0.42..15737.69 rows=105539 width=16) (actual rows=106594 loops=1)
                                                          Index Cond: ((role_in_request)::text = 'TECHNICIAN'::text)
                                                          Buffers: shared hit=4491
                                                    ->  Memoize  (cost=0.15..0.17 rows=1 width=58) (actual rows=1 loops=106594)
                                                          Cache Key: p_1.employee_id
                                                          Cache Mode: logical
                                                          Hits: 106579  Misses: 15  Evictions: 0  Overflows: 0  Memory Usage: 3kB
                                                          Buffers: shared hit=30
                                                          ->  Index Scan using employees_pkey on employees tech_1  (cost=0.14..0.16 rows=1 width=58) (actual rows=1 loops=15)
                                                                Index Cond: (employee_id = p_1.employee_id)
                                                                Buffers: shared hit=30
                                  ->  Memoize  (cost=0.16..0.18 rows=1 width=266) (actual rows=1 loops=125296)
                                        Cache Key: r_1.fault_category_id
                                        Cache Mode: logical
                                        Hits: 125293  Misses: 3  Evictions: 0  Overflows: 0  Memory Usage: 1kB
                                        Buffers: shared hit=6
                                        ->  Index Scan using fault_categories_pkey on fault_categories c_1  (cost=0.15..0.17 rows=1 width=266) (actual rows=1 loops=3)
                                              Index Cond: (fault_category_id = r_1.fault_category_id)
                                              Buffers: shared hit=6
                            ->  Index Scan using idx_repair_works_request_id on repair_works w_1  (cost=0.42..13889.20 rows=356423 width=12) (actual rows=356423 loops=1)
                                  Buffers: shared hit=17844
  ->  Subquery Scan on v_request_workload  (cost=1.86..75995.25 rows=356352 width=392) (actual rows=125296 loops=1)
        Buffers: shared hit=50666
        ->  GroupAggregate  (cost=1.86..67977.33 rows=356352 width=368) (actual rows=125296 loops=1)
              Group Key: r.request_id, c.name, tech.full_name
              Buffers: shared hit=25333
              ->  Incremental Sort  (cost=1.86..58177.65 rows=356352 width=356) (actual rows=376395 loops=1)
                    Sort Key: r.request_id, c.name, tech.full_name
                    Presorted Key: r.request_id
                    Full-sort Groups: 11347  Sort Method: quicksort  Average Memory: 30kB  Peak Memory: 30kB
                    Buffers: shared hit=25333
                    ->  Merge Left Join  (cost=1.45..48530.49 rows=356352 width=356) (actual rows=376395 loops=1)
                          Merge Cond: (r.request_id = w.request_id)
                          Buffers: shared hit=25333
                          ->  Nested Loop  (cost=1.02..29873.54 rows=125271 width=336) (actual rows=125296 loops=1)
                                Buffers: shared hit=7489
                                ->  Merge Left Join  (cost=0.87..26748.01 rows=125271 width=86) (actual rows=125296 loops=1)
                                      Merge Cond: (r.request_id = p.request_id)
                                      Buffers: shared hit=7483
                                      ->  Index Scan using repair_requests_pkey on repair_requests r  (cost=0.29..6475.15 rows=125271 width=36) (actual rows=125296 loops=1)
                                            Filter: ((created_at >= '2025-01-06'::date) AND (created_at < '2026-09-08'::date))
                                            Buffers: shared hit=2962
                                      ->  Materialize  (cost=0.57..18640.66 rows=105539 width=58) (actual rows=106594 loops=1)
                                            Buffers: shared hit=4521
                                            ->  Nested Loop Left Join  (cost=0.57..18376.81 rows=105539 width=58) (actual rows=106594 loops=1)
                                                  Buffers: shared hit=4521
                                                  ->  Index Scan using request_participants_pkey on request_participants p  (cost=0.42..15737.69 rows=105539 width=16) (actual rows=106594 loops=1)
                                                        Index Cond: ((role_in_request)::text = 'TECHNICIAN'::text)
                                                        Buffers: shared hit=4491
                                                  ->  Memoize  (cost=0.15..0.17 rows=1 width=58) (actual rows=1 loops=106594)
                                                        Cache Key: p.employee_id
                                                        Cache Mode: logical
                                                        Hits: 106579  Misses: 15  Evictions: 0  Overflows: 0  Memory Usage: 3kB
                                                        Buffers: shared hit=30
                                                        ->  Index Scan using employees_pkey on employees tech  (cost=0.14..0.16 rows=1 width=58) (actual rows=1 loops=15)
                                                              Index Cond: (employee_id = p.employee_id)
                                                              Buffers: shared hit=30
                                ->  Memoize  (cost=0.16..0.18 rows=1 width=266) (actual rows=1 loops=125296)
                                      Cache Key: r.fault_category_id
                                      Cache Mode: logical
                                      Hits: 125293  Misses: 3  Evictions: 0  Overflows: 0  Memory Usage: 1kB
                                      Buffers: shared hit=6
                                      ->  Index Scan using fault_categories_pkey on fault_categories c  (cost=0.15..0.17 rows=1 width=266) (actual rows=1 loops=3)
                                            Index Cond: (fault_category_id = r.fault_category_id)
                                            Buffers: shared hit=6
                          ->  Index Scan using idx_repair_works_request_id on repair_works w  (cost=0.42..13889.20 rows=356423 width=28) (actual rows=356423 loops=1)
                                Buffers: shared hit=17844
Planning:
  Buffers: shared hit=82
Planning Time: 1.078 ms
Execution Time: 803.099 ms
```

### Q2+: Выборка участий сотрудника «Модест Иосифович Суворов», первая страница (EXISTS, ORDER BY, LIMIT 20)

```
Limit  (cost=7605.85..7635.49 rows=20 width=853) (actual rows=20 loops=1)
  Buffers: shared hit=5598
  ->  Nested Loop Left Join  (cost=7605.85..11407.12 rows=2565 width=853) (actual rows=20 loops=1)
        Buffers: shared hit=5598
        ->  Nested Loop Left Join  (cost=7605.56..10424.86 rows=2565 width=747) (actual rows=20 loops=1)
              Buffers: shared hit=5540
              ->  Nested Loop Left Join  (cost=7605.41..10344.97 rows=2565 width=705) (actual rows=20 loops=1)
                    Buffers: shared hit=5538
                    ->  Nested Loop  (cost=7604.99..8841.47 rows=2565 width=697) (actual rows=20 loops=1)
                          Buffers: shared hit=5458
                          ->  Nested Loop  (cost=7604.83..8776.84 rows=2565 width=447) (actual rows=20 loops=1)
                                Buffers: shared hit=5452
                                ->  Nested Loop  (cost=7604.67..8707.79 rows=2565 width=159) (actual rows=20 loops=1)
                                      Buffers: shared hit=5422
                                      ->  Gather Merge  (cost=7604.39..7896.72 rows=2565 width=132) (actual rows=20 loops=1)
                                            Workers Planned: 1
                                            Workers Launched: 1
                                            Buffers: shared hit=5362
                                            ->  Sort  (cost=6604.38..6608.15 rows=1509 width=132) (actual rows=211 loops=2)
                                                  Sort Key: r.created_at DESC, r.request_id DESC
                                                  Sort Method: quicksort  Memory: 731kB
                                                  Buffers: shared hit=5362
                                                  Worker 0:  Sort Method: quicksort  Memory: 607kB
                                                  ->  Parallel Hash Join  (cost=3010.19..6524.71 rows=1509 width=132) (actual rows=3645 loops=2)
                                                        Hash Cond: (r.request_id = p.request_id)
                                                        Buffers: shared hit=5347
                                                        ->  Parallel Seq Scan on repair_requests r  (cost=0.00..3321.04 rows=73704 width=132) (actual rows=62648 loops=2)
                                                              Buffers: shared hit=2584
                                                        ->  Parallel Hash  (cost=2991.32..2991.32 rows=1509 width=8) (actual rows=3645 loops=2)
                                                              Buckets: 8192 (originally 4096)  Batches: 1 (originally 1)  Memory Usage: 416kB
                                                              Buffers: shared hit=2715
                                                              ->  Parallel Bitmap Heap Scan on request_participants p  (cost=94.75..2991.32 rows=1509 width=8) (actual rows=3645 loops=2)
                                                                    Recheck Cond: (employee_id = '10'::smallint)
                                                                    Filter: ((role_in_request)::text = 'TECHNICIAN'::text)
                                                                    Rows Removed by Filter: 613
                                                                    Heap Blocks: exact=2151
                                                                    Buffers: shared hit=2715
                                                                    ->  Bitmap Index Scan on idx_request_participants_employee_id  (cost=0.00..94.11 rows=8225 width=0) (actual rows=8516 loops=1)
                                                                          Index Cond: (employee_id = '10'::smallint)
                                                                          Buffers: shared hit=10
                                      ->  Index Scan using equipment_pkey on equipment e  (cost=0.29..0.32 rows=1 width=43) (actual rows=1 loops=20)
                                            Index Cond: (equipment_id = r.equipment_id)
                                            Buffers: shared hit=60
                                ->  Memoize  (cost=0.15..0.17 rows=1 width=304) (actual rows=1 loops=20)
                                      Cache Key: e.room_id
                                      Cache Mode: logical
                                      Hits: 5  Misses: 15  Evictions: 0  Overflows: 0  Memory Usage: 2kB
                                      Buffers: shared hit=30
                                      ->  Index Scan using rooms_pkey on rooms rm  (cost=0.14..0.16 rows=1 width=304) (actual rows=1 loops=15)
                                            Index Cond: (room_id = e.room_id)
                                            Buffers: shared hit=30
                          ->  Memoize  (cost=0.16..0.18 rows=1 width=266) (actual rows=1 loops=20)
                                Cache Key: r.fault_category_id
                                Cache Mode: logical
                                Hits: 17  Misses: 3  Evictions: 0  Overflows: 0  Memory Usage: 1kB
                                Buffers: shared hit=6
                                ->  Index Scan using fault_categories_pkey on fault_categories c  (cost=0.15..0.17 rows=1 width=266) (actual rows=1 loops=3)
                                      Index Cond: (fault_category_id = r.fault_category_id)
                                      Buffers: shared hit=6
                    ->  Index Scan using request_participants_pkey on request_participants assigned  (cost=0.42..0.59 rows=1 width=16) (actual rows=1 loops=20)
                          Index Cond: ((request_id = r.request_id) AND ((role_in_request)::text = 'TECHNICIAN'::text))
                          Buffers: shared hit=80
              ->  Memoize  (cost=0.15..0.17 rows=1 width=58) (actual rows=1 loops=20)
                    Cache Key: assigned.employee_id
                    Cache Mode: logical
                    Hits: 19  Misses: 1  Evictions: 0  Overflows: 0  Memory Usage: 1kB
                    Buffers: shared hit=2
                    ->  Index Scan using employees_pkey on employees technician  (cost=0.14..0.16 rows=1 width=58) (actual rows=1 loops=1)
                          Index Cond: (employee_id = assigned.employee_id)
                          Buffers: shared hit=2
        ->  Index Scan using repair_results_pkey on repair_results result  (cost=0.29..0.38 rows=1 width=114) (actual rows=1 loops=20)
              Index Cond: (request_id = r.request_id)
              Buffers: shared hit=58
Planning:
  Buffers: shared hit=94
Planning Time: 6.151 ms
Execution Time: 13.449 ms
```

