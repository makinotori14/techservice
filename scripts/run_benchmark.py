import os
import secrets
import subprocess
from pathlib import Path


def main():
    root = Path(__file__).resolve().parent.parent
    project = "techservice-benchmark-" + secrets.token_hex(4)
    environment = dict(
        os.environ,
        BENCHMARK_ADMIN_PASSWORD=secrets.token_hex(24),
        BENCHMARK_APP_PASSWORD=secrets.token_hex(24),
    )
    compose = [
        "docker", "compose", "--env-file", os.devnull,
        "-f", str(root / "docker-compose.benchmark.yaml"), "-p", project,
    ]
    try:
        subprocess.run([*compose, "build", "benchmark"], env=environment, check=True)
        for command in (
            ["-m", "scripts.setup_db", "--target", "1"],
            ["scripts/gen_data.py", "--mode", "benchmark", "--requests", "100000", "--seed", "2026"],
        ):
            subprocess.run(
                [*compose, "run", "--rm", "benchmark", "python", *command],
                env=environment, check=True,
            )
        # Контейнер замеров остаётся до копирования отчёта.
        subprocess.run(
            [*compose, "run", "--name", project + "-measure", "benchmark"],
            env=environment, check=True,
        )
        output = root / "benchmark-results"
        output.mkdir(exist_ok=True)
        subprocess.run([
            "docker", "cp", project + "-measure:/tmp/index_measurements.md",
            str(output / "index_measurements.md"),
        ], check=True)
        print(f"Результаты и планы: {output / 'index_measurements.md'}")
    finally:
        subprocess.run([*compose, "down", "--remove-orphans", "--volumes"], env=environment, check=True)


if __name__ == "__main__":
    main()
