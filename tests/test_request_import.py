import unittest
from unittest.mock import patch

from backend.request_import import CSV_COLUMNS, ImportFileError, MAX_FILE_BYTES, parse_csv


HEADER = ";".join(CSV_COLUMNS) + "\n"
ROW = "DEMO-00004;Не включается;employee16@demo.example;Не включается;\n"


class CsvImportParsingTests(unittest.TestCase):
    def test_utf8_bom_and_empty_priority(self):
        rows = parse_csv(("\ufeff" + HEADER + ROW).encode("utf-8"))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].line, 2)
        self.assertEqual(rows[0].data["priority"], "")
        self.assertEqual(rows[0].data["category"], "Не включается")

    def test_quotes_multiline_description_and_original_line_numbers(self):
        content = HEADER + '\nDEMO-1;Категория;test@example.com;"Строка 1;\nстрока 2";HIGH\n' + ROW
        first, second = parse_csv(content.encode("utf-8"))
        self.assertEqual((first.line, second.line), (3, 5))
        self.assertEqual(first.data["description"], "Строка 1;\nстрока 2")

    def test_reordered_columns_and_trimmed_values(self):
        content = "priority;description;reporter_email;category;inventory_number\r\n LOW ; Текст ; test@example.com ; Категория ; DEMO-1 \r\n"
        row, = parse_csv(content.encode("utf-8"))
        self.assertEqual(row.data["inventory_number"], "DEMO-1")
        self.assertEqual(row.data["priority"], "LOW")

    def test_wrong_field_count_is_a_row_error_not_a_file_error(self):
        bad, good = parse_csv((HEADER + "only;two\n" + ROW).encode("utf-8"))
        self.assertIn("получено 2", bad.error)
        self.assertIsNone(good.error)
        self.assertEqual(good.line, 3)

    def test_invalid_headers_and_empty_files_are_rejected(self):
        for content in ("", HEADER, "a;b;c;d;e\n", HEADER.replace("priority", "description") + ROW):
            with self.subTest(content=content), self.assertRaises(ImportFileError):
                parse_csv(content.encode("utf-8"))

    def test_invalid_encoding_null_bytes_and_broken_quotes_are_rejected(self):
        for content in (b"\xff", (HEADER + ROW + "\x00").encode(), (HEADER + '"unclosed').encode()):
            with self.subTest(content=content), self.assertRaises(ImportFileError):
                parse_csv(content)

    def test_file_size_and_record_count_limits(self):
        with self.assertRaises(ImportFileError):
            parse_csv(b"x" * (MAX_FILE_BYTES + 1))
        with patch("backend.request_import.MAX_ROWS", 2), self.assertRaises(ImportFileError):
            parse_csv((HEADER + ROW * 3).encode("utf-8"))
