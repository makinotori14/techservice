"""Выбор режима генерации и проверка аргументов без подключения к БД."""

import io
import unittest
from contextlib import redirect_stderr
from unittest.mock import patch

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


if __name__ == "__main__":
    unittest.main()
