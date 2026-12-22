import os
import secrets
import subprocess
from pathlib import Path


def main():
    root = Path(__file__).resolve().parent.parent
    environment = dict(
        os.environ,
        TEST_ADMIN_PASSWORD=secrets.token_hex(24),
        TEST_APP_PASSWORD=secrets.token_hex(24),
    )
    compose = [
        "docker", "compose", "--env-file", os.devnull,
        "-f", str(root / "docker-compose.test.yaml"),
        "-p", "techservice-test-" + secrets.token_hex(4),
    ]
    try:
        subprocess.run([*compose, "build", "tests"], env=environment, check=True)
        subprocess.run(
            [*compose, "run", "--rm", "tests", "python", "-m", "scripts.setup_db"],
            env=environment, check=True,
        )
        return subprocess.run([*compose, "run", "--rm", "tests"], env=environment).returncode
    finally:
        subprocess.run([*compose, "down", "--volumes"], env=environment, check=True)


if __name__ == "__main__":
    raise SystemExit(main())
