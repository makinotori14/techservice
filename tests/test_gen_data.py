"""Выбор режима генерации и проверка аргументов без подключения к БД."""

import io
import unittest
from contextlib import redirect_stderr
from unittest.mock import patch

from scripts import gen_data


class GeneratorCliTests(unittest.TestCase):
    def test_demo_defaults(self):
        with patch.object(gen_data, "generate_demo") as demo, patch.object(gen_data, "generate_benchmark") as benchmark:
            gen_data.main(["--mode", "demo"])
        demo.assert_called_once_with(seed=42)
        benchmark.assert_not_called()

    def test_benchmark_defaults(self):
        with patch.object(gen_data, "generate_demo") as demo, patch.object(gen_data, "generate_benchmark") as benchmark:
            gen_data.main(["--mode", "benchmark"])
        benchmark.assert_called_once_with(requests_target=100_000, seed=2026)
        demo.assert_not_called()

    def test_custom_benchmark_size_and_seed(self):
        with patch.object(gen_data, "generate_benchmark") as benchmark:
            gen_data.main(["--mode", "benchmark", "--requests", "20000", "--seed", "0"])
        benchmark.assert_called_once_with(requests_target=20_000, seed=0)

    def test_custom_demo_seed(self):
        with patch.object(gen_data, "generate_demo") as demo:
            gen_data.main(["--mode", "demo", "--seed", "0"])
        demo.assert_called_once_with(seed=0)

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
