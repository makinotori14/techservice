import hashlib
import io
import json
import random
import unittest
from contextlib import redirect_stderr
from unittest.mock import MagicMock, patch

from scripts import gen_data


class GeneratorCliTests(unittest.TestCase):
    def test_demo_defaults(self):
        with patch.object(gen_data, "generate") as generate:
            gen_data.main(["--mode", "demo"])
        generate.assert_called_once_with(mode="demo", requests=None, seed=None)

    def test_benchmark_defaults(self):
        with patch.object(gen_data, "generate") as generate:
            gen_data.main(["--mode", "benchmark"])
        generate.assert_called_once_with(mode="benchmark", requests=None, seed=None)

    def test_custom_benchmark_size_and_seed(self):
        with patch.object(gen_data, "generate") as generate:
            gen_data.main(["--mode", "benchmark", "--requests", "20000", "--seed", "0"])
        generate.assert_called_once_with(mode="benchmark", requests=20_000, seed=0)

    def test_custom_demo_seed(self):
        with patch.object(gen_data, "generate") as generate:
            gen_data.main(["--mode", "demo", "--seed", "0"])
        generate.assert_called_once_with(mode="demo", requests=None, seed=0)

    def test_invalid_arguments_do_not_connect_to_database(self):
        for args in (
            [], ["--mode", "unknown"],
            ["--mode", "demo", "--requests", "1000"],
            ["--mode", "benchmark", "--requests", "0"],
            ["--mode", "benchmark", "--requests", "-1"],
            ["--mode", "benchmark", "--requests", "invalid"],
            ["--mode", "demo", "--seed", "invalid"],
        ):
            with (
                self.subTest(args=args),
                patch.object(gen_data, "admin_connection") as connect,
                redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit) as error,
            ):
                gen_data.main(args)
            self.assertEqual(error.exception.code, 2)
            connect.assert_not_called()


class GeneratedRowsTests(unittest.TestCase):
    def test_seeded_rows_match_existing_demo_and_benchmark(self):
        for demo, count, seed, expected in (
            (True, 200, 42, "8a3312d163a2ab7bc274817af51fbbd3a16acc38e8fac6eda7bc2e5107def13a"),
            (False, 250, 2026, "95df94709df4b7dd3ed5e8fe9c32cae21cf39ff466b9d721e3e8be446122d185"),
        ):
            types = [
                (i, models[:2] if demo else models)
                for i, (_, models) in enumerate(gen_data.EQUIPMENT_TYPES, 1)
            ]
            faults = [
                (i, descriptions[:1] if demo else descriptions)
                for i, (_, descriptions) in enumerate(gen_data.FAULTS, 1)
            ]
            with self.subTest(demo=demo):
                data = gen_data.generate_rows(
                    random.Random(seed), count, types, faults, list(range(200, 230)),
                    list(range(100, 160 if demo else 200)), demo,
                )
                digest = hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()
                self.assertEqual(digest, expected)
                for table, rows in data.items():
                    self.assertTrue(all(len(row) == len(gen_data.COPY_COLUMNS[table]) for row in rows))

    def test_benchmark_generates_at_least_100000_requests(self):
        data = gen_data.generate_rows(
            random.Random(2026), 25_000, [(1, ("Модель",))], [(1, ("Неисправность",))],
            list(range(30)), list(range(100)),
        )
        self.assertGreaterEqual(len(data["repair_requests"]), 100_000)

    def test_copy_replaces_source_indexes_with_inserted_ids(self):
        data = gen_data.generate_rows(
            random.Random(42), 2, [(1, ("Модель",))], [(1, ("Неисправность",))],
            list(range(30)), list(range(60)), demo=True,
        )
        equipment_ids = [501, 503]
        request_ids = list(range(901, 901 + len(data["repair_requests"])))
        conn = MagicMock()
        cur = conn.cursor.return_value.__enter__.return_value
        cur.execute.side_effect = [
            [(value,) for value in equipment_ids],
            [(value,) for value in request_ids],
        ]
        copied = {}

        def copy(statement):
            table = statement.as_string().split('"')[1]
            copied[table] = []
            context = MagicMock()
            context.__enter__.return_value.write_row.side_effect = copied[table].append
            return context

        cur.copy.side_effect = copy
        gen_data.save_data(conn, data)
        self.assertEqual(copied["equipment"], data["equipment"])
        self.assertEqual(copied["repair_requests"], [
            (equipment_ids[index], *fields) for index, *fields in data["repair_requests"]
        ])
        for table in ("request_participants", "repair_works", "repair_results", "request_status_history"):
            self.assertEqual(copied[table], [
                (request_ids[index], *fields) for index, *fields in data[table]
            ])
        self.assertEqual(cur.execute.call_args_list[0].args[1], ([row[0] for row in data["equipment"]],))
        self.assertEqual(cur.execute.call_args_list[1].args[1], (equipment_ids,))


if __name__ == "__main__":
    unittest.main()
