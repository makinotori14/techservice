#!/usr/bin/env python3
"""Чистая проверка Compose: схема, миграция, демо-данные, перезапуск с сохранением.

Скрипт выполняет на машине с Docker приёмочный сценарий проекта с нуля:

  1. docker compose down --volumes --remove-orphans   старт с чистого листа;
  2. docker compose up -d --build postgres            чистая СУБД;
  3. docker compose run --rm --build setup            схема, функции, права;
  4. миграция sql/updates/analytics_indexes.sql       структура поверх схемы,
                                                      повторный запуск без ошибок;
  5. docker compose run --rm --build setup python scripts/demo.py
                                                      демо-наполнение;
  6. проверка счётчиков демо-набора и здоровья приложения;
  7. docker compose restart                           перезапуск без удаления
                                                      тома, данные сохраняются;
  8. повторная проверка счётчиков и здоровья.

Каждый шаг печатает результат; код возврата 0 только при полном успехе.
Запуск: python scripts/verify_compose.py --yes. Без --yes печатается план.
Внимание: том с данными удаляется, сценарий предназначен для локальной копии.
"""

import argparse
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MIGRATION_FILE = ROOT / "sql" / "updates" / "analytics_indexes.sql"
DEFAULT_APP_PORT = "8501"

MIGRATION_INDEXES = (
    "idx_requests_active_created_at",
    "idx_repair_works_request_id",
    "idx_request_participants_employee_id",
)

COUNTS = (
    ("employees", "60", "SELECT count(*) FROM employees"),
    ("equipment", "200", "SELECT count(*) FROM equipment"),
    ("requests", "1000", "SELECT count(*) FROM repair_requests"),
    ("participants", ">0", "SELECT count(*) FROM request_participants"),
    ("works", ">0", "SELECT count(*) FROM repair_works"),
    ("results", ">0", "SELECT count(*) FROM repair_results"),
    ("audit_log", ">0", "SELECT count(*) FROM audit_log"),
    ("mv_category_summary", ">0", "SELECT count(*) FROM mv_category_summary"),
)

PSQL = 'psql -t -A -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "{statement}"'


def compose(*args, stdin=None):
    result = subprocess.run(
        ["docker", "compose", *args], cwd=ROOT, stdin=stdin, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    return result


def psql_scalar(statement):
    result = compose(
        "exec", "-T", "postgres", "sh", "-c", PSQL.format(statement=statement)
    )
    output = result.stdout.strip()
    return output if result.returncode == 0 else None


def app_port():
    port = os.getenv("APP_PORT") or DEFAULT_APP_PORT
    env_file = ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line.startswith("APP_PORT="):
                port = line.split("=", 1)[1].strip().strip('"\'') or DEFAULT_APP_PORT
    return port


def wait_for(condition, timeout, every=2):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(every)
    return False


def app_healthy(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/_stcore/health", timeout=3) as response:
            return response.status == 200
    except OSError:
        return False


def counter_values():
    values = {}
    for name, _, statement in COUNTS:
        values[name] = psql_scalar(statement)
    values["migration_indexes"] = psql_scalar(
        "SELECT count(*) FROM pg_indexes WHERE schemaname = 'public' AND indexname IN ("
        + ", ".join(f"'{name}'" for name in MIGRATION_INDEXES) + ")"
    )
    return values


def check_demo_counts(values):
    problems = []
    for name, expectation, _ in COUNTS:
        actual = values.get(name)
        if actual is None:
            problems.append(f"{name}: psql не ответил")
        elif expectation.startswith(">"):
            if not actual.isdigit() or int(actual) <= 0:
                problems.append(f"{name}: ожидалось > 0, получено {actual!r}")
        elif actual != expectation:
            problems.append(f"{name}: ожидалось {expectation}, получено {actual!r}")
    indexes = values.get("migration_indexes")
    if indexes != "3":
        problems.append(f"migration_indexes: ожидалось 3, получено {indexes!r}")
    return problems


def main():
    parser = argparse.ArgumentParser(description="Приёмочный сценарий чистого запуска Compose.")
    parser.add_argument("--yes", action="store_true", help="подтвердить удаление тома с данными")
    args = parser.parse_args()
    if not args.yes:
        print(__doc__)
        print("План выполнения напечатан. Для запуска добавьте --yes "
              "(том с данными будет удалён).")
        return 2

    port = app_port()
    results = []

    def step(title, action):
        print(f"\n[{len(results) + 1}] {title} ... ", end="", flush=True)
        try:
            ok, details = action()
        except Exception as exc:  # неожиданный сбой шага не должен обрывать отчёт
            ok, details = False, [f"исключение: {exc}"]
        print("OK" if ok else "FAIL")
        for line in details or []:
            print(f"    - {line}")
        results.append((title, ok))
        return ok

    def compose_step(title, *args, stdin=None, expect_in_output=()):
        def action():
            result = compose(*args, stdin=stdin)
            ok = result.returncode == 0
            details = []
            if not ok:
                details.append(f"docker compose {' '.join(args)} завершился с кодом {result.returncode}")
                tail = (result.stdout or "").strip().splitlines()[-8:]
                details.extend(tail)
            for expected in expect_in_output:
                if expected not in result.stdout:
                    ok = False
                    details.append(f"в выводе нет строки: {expected}")
            return ok, details
        step(title, action)

    def counters_step(title, base=None):
        def action():
            values = counter_values()
            problems = check_demo_counts(values)
            if base is not None:
                for name, before in base.items():
                    if values.get(name) != before:
                        problems.append(f"{name}: было {before}, стало {values.get(name)}")
            return not problems, problems
        step(title, action)

    def health_step(title):
        def action():
            healthy = wait_for(lambda: app_healthy(port), timeout=180)
            return healthy, ([] if healthy else
                             [f"http://127.0.0.1:{port}/_stcore/health не отвечает 200 за 180 c"])
        step(title, action)

    def migration_stdin():
        return MIGRATION_FILE.open("rb")

    compose_step("Чистый старт: удаление контейнеров и тома",
                 "down", "--volumes", "--remove-orphans")
    compose_step("Чистая СУБД: docker compose up -d --build postgres",
                 "up", "-d", "--build", "postgres")

    def postgres_ready():
        return psql_scalar("SELECT 1") == "1"

    def postgres_wait():
        ok = wait_for(postgres_ready, timeout=120)
        return ok, [] if ok else ["PostgreSQL не отвечает на SELECT 1 за 120 c"]
    step("Ожидание готовности PostgreSQL", postgres_wait)

    compose_step("Подготовка схемы: setup_db.py",
                 "run", "--rm", "--build", "setup",
                 expect_in_output=("Таблицы и роль приложения созданы.",))

    def migrate():
        with migration_stdin() as stdin:
            result = compose("exec", "-T", "postgres", "sh", "-c",
                             'psql -v ON_ERROR_STOP=1 -1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"',
                             stdin=stdin)
        if result.returncode != 0:
            return False, [f"psql вернул код {result.returncode}", *result.stdout.strip().splitlines()[-5:]]
        indexes = psql_scalar(
            "SELECT count(*) FROM pg_indexes WHERE schemaname = 'public' AND indexname IN ("
            + ", ".join(f"'{name}'" for name in MIGRATION_INDEXES) + ")"
        )
        if indexes != "3":
            return False, [f"после миграции индексов: {indexes!r}, ожидалось 3"]
        # Повторный запуск безопасен: CREATE INDEX IF NOT EXISTS пропускает существующие
        with migration_stdin() as stdin:
            rerun = compose("exec", "-T", "postgres", "sh", "-c",
                            'psql -v ON_ERROR_STOP=1 -1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"',
                            stdin=stdin)
        return rerun.returncode == 0, [] if rerun.returncode == 0 else ["повторная миграция завершилась ошибкой"]
    step("Миграция структуры: analytics_indexes.sql (+ повторный запуск)", migrate)

    compose_step("Демо-данные: scripts/demo.py",
                 "run", "--rm", "--build", "setup", "python", "scripts/demo.py")
    counters_step("Счётчики демо-набора и миграционных индексов")

    compose_step("Запуск интерфейса: docker compose up -d --build frontend",
                 "up", "-d", "--build", "frontend")
    health_step("Здоровье приложения /_stcore/health")

    base = counter_values()
    compose_step("Перезапуск без удаления тома: docker compose restart", "restart")
    health_step("Здоровье приложения после перезапуска")
    counters_step("Сохранность данных после перезапуска", base=base)

    failed = [title for title, ok in results if not ok]
    print("\n==== Итог ====")
    for title, ok in results:
        print(f"{'PASS' if ok else 'FAIL'}  {title}")
    if failed:
        print(f"\nНе пройдено шагов: {len(failed)} из {len(results)}")
        return 1
    print(f"\nВсе шаги пройдены: {len(results)}. Данные пережили перезапуск.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
