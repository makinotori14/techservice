INSERT INTO fault_categories (name)
VALUES (%(name)s)
RETURNING fault_category_id;
