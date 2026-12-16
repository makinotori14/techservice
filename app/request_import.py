"""CSV → COPY во временную таблицу → SAVEPOINT на строку. Без зависимости от UI."""

import csv
import io
from dataclasses import dataclass
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.rows import dict_row


CSV_COLUMNS = ("inventory_number", "category", "reporter_email", "description", "priority")
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_ROWS = 10_000


class ImportFileError(ValueError):
    pass


class ImportPermissionError(PermissionError):
    pass


class ImportRowError(ValueError):
    pass


@dataclass(frozen=True)
class CsvRow:
    line: int
    data: dict
    error: str | None = None


def parse_csv(content: bytes) -> list[CsvRow]:
    if len(content) > MAX_FILE_BYTES:
        raise ImportFileError("Размер файла превышает 5 МБ.")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ImportFileError("Файл должен быть сохранён в UTF-8.") from None
    if "\x00" in text:
        raise ImportFileError("Файл содержит недопустимые нулевые байты.")

    reader = csv.reader(io.StringIO(text, newline=""), delimiter=";", strict=True)
    rows = []
    try:
        header = [value.strip() for value in next(reader, [])]
        if len(header) != len(CSV_COLUMNS) or set(header) != set(CSV_COLUMNS):
            raise ImportFileError("Неверные заголовки. Ожидаются: " + ";".join(CSV_COLUMNS))
        while True:
            line = reader.line_num + 1
            values = next(reader, None)
            if values is None:
                break
            if not values:  # Пропускаем пустые физические строки, сохраняя исходные номера.
                continue
            if len(rows) >= MAX_ROWS:
                raise ImportFileError(f"В файле больше {MAX_ROWS} строк данных.")
            error = None
            if len(values) != len(header):
                error = f"Ожидалось {len(header)} полей, получено {len(values)}. Проверьте разделители и кавычки."
            rows.append(CsvRow(line, dict(zip(header, (value.strip() for value in values))), error))
    except csv.Error:
        raise ImportFileError(
            f"Не удалось прочитать CSV около строки {reader.line_num}: проверьте кавычки и длину полей."
        ) from None
    if not rows:
        raise ImportFileError("В файле нет строк с заявками.")
    return rows


def _import_row(cur, row, actor_id):
    if row["row_error"]:
        raise ImportRowError(row["row_error"])
    errors = []
    for field, label, maximum in (
        ("inventory_number", "Инвентарный номер", 60),
        ("category", "Категория", 120),
        ("reporter_email", "Почта заявителя", 255),
        ("description", "Описание", None),
    ):
        value = row[field]
        if not value:
            errors.append(f"Не заполнено поле «{label}».")
        elif maximum and len(value) > maximum:
            errors.append(f"Поле «{label}» длиннее {maximum} символов.")
    if row["priority"] not in ("", "LOW", "MEDIUM", "HIGH"):
        errors.append("Приоритет должен быть LOW, MEDIUM, HIGH или пустым.")
    if errors:
        raise ImportRowError(" ".join(errors))

    equipment = cur.execute(
        "SELECT equipment_id, is_active FROM public.equipment WHERE inventory_number = %s FOR SHARE",
        (row["inventory_number"],),
    ).fetchone()
    if not equipment:
        raise ImportRowError(f"Оборудование «{row['inventory_number']}» не найдено.")
    if not equipment["is_active"]:
        raise ImportRowError("Оборудование выведено из эксплуатации.")
    reporter = cur.execute(
        "SELECT employee_id, is_active FROM public.employees WHERE email = %s FOR SHARE",
        (row["reporter_email"].lower(),),
    ).fetchone()
    if not reporter:
        raise ImportRowError(f"Заявитель с почтой «{row['reporter_email']}» не найден.")
    if not reporter["is_active"]:
        raise ImportRowError("Учётная запись заявителя отключена.")
    category = cur.execute(
        "SELECT fault_category_id FROM public.fault_categories WHERE name = %s FOR SHARE",
        (row["category"],),
    ).fetchone()
    if not category:
        raise ImportRowError(f"Категория «{row['category']}» не найдена.")
    return cur.execute(
        "SELECT public.create_request_as(%s, %s, %s, %s, %s, %s) AS request_id",
        (actor_id, reporter["employee_id"], equipment["equipment_id"], category["fault_category_id"],
         row["description"], row["priority"] or None),
    ).fetchone()["request_id"]


def import_requests(conn, rows: list[CsvRow], actor_id: int, actor_email: str) -> dict:
    """При idle-подключении фиксирует результат; во внешней транзакции использует SAVEPOINT.

    Непредвиденная ошибка прерывает весь пакет. Отчёт возвращается только
    после успешного выхода из транзакции; вызывающий не должен показывать
    успех до commit своей внешней транзакции, если она есть.
    """
    if not rows or len(rows) > MAX_ROWS:
        raise ImportFileError(f"Допустимо от 1 до {MAX_ROWS} строк данных.")
    result = {"accepted": [], "rejected": []}
    table_name = "request_import_" + uuid4().hex
    table = sql.Identifier(table_name)
    source = sql.Identifier("pg_temp", table_name)
    with conn.transaction(), conn.cursor(row_factory=dict_row) as cur:
        dispatcher = cur.execute(
            """
            SELECT employee_id FROM public.employees
            WHERE employee_id = %s AND email = %s AND is_active AND can_assign
            FOR NO KEY UPDATE
            """,
            (actor_id, actor_email),
        ).fetchone()
        if not dispatcher:
            raise ImportPermissionError("Импорт доступен только активному диспетчеру текущей учётной записи.")
        cur.execute(sql.SQL("""
            CREATE TEMP TABLE {} (
                source_line INTEGER NOT NULL,
                inventory_number TEXT, category TEXT, reporter_email TEXT,
                description TEXT, priority TEXT, row_error TEXT
            ) ON COMMIT DROP
        """).format(table))
        with cur.copy(sql.SQL("COPY {} FROM STDIN").format(source)) as copy:
            for row in rows:
                copy.write_row((row.line, *(row.data.get(field, "") for field in CSV_COLUMNS), row.error))
        staged = cur.execute(sql.SQL("SELECT * FROM {} ORDER BY source_line").format(source)).fetchall()
        for row in staged:
            reason = None
            try:
                # Вложенная transaction() создаёт настоящий SAVEPOINT.
                # Обработчик находится СНАРУЖИ блока: сначала PostgreSQL откатывает строку.
                with conn.transaction():
                    request_id = _import_row(cur, row, actor_id)
            except ImportRowError as error:
                reason = str(error)
            except psycopg.errors.RaiseException as error:
                reason = error.diag.message_primary
            except psycopg.errors.UniqueViolation as error:
                if error.diag.constraint_name != "uq_equipment_active_request":
                    raise
                reason = "На это оборудование уже есть активная заявка (в БД или выше в этом файле)."
            except psycopg.errors.CheckViolation:
                reason = "Значения строки не соответствуют ограничениям базы данных."
            except (psycopg.errors.ForeignKeyViolation, psycopg.errors.RestrictViolation):
                reason = "Связанная запись больше недоступна. Обновите файл и повторите загрузку."
            entry = {"line": row["source_line"], "inventory_number": row["inventory_number"]}
            if reason is not None:
                result["rejected"].append(dict(entry, reason=reason))
            else:
                result["accepted"].append(dict(entry, request_id=request_id))
        cur.execute(sql.SQL("DROP TABLE {}").format(source))
    return result
