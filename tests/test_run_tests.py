import os
import subprocess
import unittest
from unittest.mock import patch

from scripts import run_tests


class TestRunnerTests(unittest.TestCase):
    def test_test_failure_is_returned_and_stand_is_removed(self):
        with patch.object(run_tests.subprocess, "run") as run:
            run.side_effect = [None, None, subprocess.CompletedProcess([], 1), None]
            self.assertEqual(run_tests.main(), 1)
        commands = [call.args[0] for call in run.call_args_list]
        self.assertEqual(commands[-1][-2:], ["down", "--volumes"])
        self.assertEqual(commands[-2][-3:], ["run", "--rm", "tests"])
        prefix = commands[0][:-2]
        self.assertTrue(all(command[:len(prefix)] == prefix for command in commands))

    def test_setup_failure_still_removes_stand(self):
        error = subprocess.CalledProcessError(1, ["docker", "compose", "run"])
        with patch.object(run_tests.subprocess, "run", side_effect=[None, error, None]) as run:
            with self.assertRaises(subprocess.CalledProcessError):
                run_tests.main()
        self.assertEqual(run.call_args.args[0][-2:], ["down", "--volumes"])

    def test_each_run_has_own_project_and_passwords(self):
        with patch.object(run_tests.subprocess, "run") as run:
            run.return_value.returncode = 0
            self.assertEqual(run_tests.main(), 0)
            first = run.call_args
            self.assertEqual(run_tests.main(), 0)
            second = run.call_args
        project = first.args[0].index("-p") + 1
        self.assertNotEqual(first.args[0][project], second.args[0][project])
        env_file = first.args[0].index("--env-file") + 1
        self.assertEqual(first.args[0][env_file], os.devnull)
        for key in ("TEST_ADMIN_PASSWORD", "TEST_APP_PASSWORD"):
            self.assertNotEqual(first.kwargs["env"][key], second.kwargs["env"][key])
            self.assertEqual(len(first.kwargs["env"][key]), 48)


if __name__ == "__main__":
    unittest.main()
