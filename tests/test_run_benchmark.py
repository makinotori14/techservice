import io
import os
import subprocess
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from scripts import run_benchmark


class BenchmarkRunnerTests(unittest.TestCase):
    def test_runs_initial_schema_generator_measurement_and_copies_report(self):
        with (
            patch.object(run_benchmark.subprocess, "run") as run,
            patch.object(Path, "mkdir"),
            redirect_stdout(io.StringIO()),
        ):
            run_benchmark.main()
        commands = [call.args[0] for call in run.call_args_list]
        self.assertEqual(len(commands), 6)
        self.assertEqual(commands[1][-5:], ["python", "-m", "scripts.setup_db", "--target", "1"])
        self.assertEqual(commands[2][-7:], [
            "scripts/gen_data.py", "--mode", "benchmark", "--requests", "100000", "--seed", "2026",
        ])
        project = commands[0][commands[0].index("-p") + 1]
        self.assertEqual(commands[3][-4:], ["run", "--name", project + "-measure", "benchmark"])
        self.assertEqual(commands[4][:3], [
            "docker", "cp", project + "-measure:/tmp/index_measurements.md",
        ])
        self.assertTrue(commands[4][-1].endswith("benchmark-results/index_measurements.md"))
        self.assertEqual(commands[-1][-3:], ["down", "--remove-orphans", "--volumes"])

    def test_failed_steps_still_remove_stand(self):
        for stage in range(5):
            error = subprocess.CalledProcessError(1, ["docker"])
            with (
                self.subTest(stage=stage),
                patch.object(run_benchmark.subprocess, "run", side_effect=[None] * stage + [error, None]) as run,
                patch.object(Path, "mkdir"),
            ):
                with self.assertRaises(subprocess.CalledProcessError):
                    run_benchmark.main()
                self.assertEqual(run.call_args.args[0][-3:], ["down", "--remove-orphans", "--volumes"])

    def test_runs_are_isolated_from_main_environment_and_each_other(self):
        with (
            patch.object(run_benchmark.subprocess, "run") as run,
            patch.object(Path, "mkdir"),
            redirect_stdout(io.StringIO()),
        ):
            run_benchmark.main()
            first = run.call_args
            run_benchmark.main()
            second = run.call_args
        project = first.args[0].index("-p") + 1
        self.assertNotEqual(first.args[0][project], second.args[0][project])
        env_file = first.args[0].index("--env-file") + 1
        self.assertEqual(first.args[0][env_file], os.devnull)
        for key in ("BENCHMARK_ADMIN_PASSWORD", "BENCHMARK_APP_PASSWORD"):
            self.assertNotEqual(first.kwargs["env"][key], second.kwargs["env"][key])
            self.assertEqual(len(first.kwargs["env"][key]), 48)


if __name__ == "__main__":
    unittest.main()
