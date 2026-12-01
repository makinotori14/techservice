INSERT INTO rooms (building, room_number)
VALUES (%(building)s, %(room_number)s)
RETURNING room_id;
