DELETE FROM repair_requests WHERE equipment_id IN (
    SELECT equipment_id FROM equipment WHERE inventory_number LIKE 'BIG-%'
);
DELETE FROM equipment WHERE inventory_number LIKE 'BIG-%';
DELETE FROM employees WHERE email LIKE '%@big.example';
