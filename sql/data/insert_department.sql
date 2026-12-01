INSERT INTO departments (name)
VALUES (%(name)s)
RETURNING department_id;
