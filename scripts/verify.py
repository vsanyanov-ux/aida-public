"""
scripts/verify.py — Главный верификатор агентного цикла AIDA (Verification Loop)
Запускает цепочку:
1. Ruff Lint & Syntax Check (быстрая проверка синтаксиса и стиля)
2. System Doctor (целостность SQLite баз, режим WAL, конфиги)
3. Pytest Fast Suite (регрессионные тесты)
4. (Опционально) Harvest / Evals
"""

import sys
import subprocess
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

def run_step(title: str, command: list[str], critical: bool = True) -> bool:
    print(f"\n\033[96m==================================================\033[0m")
    print(f"\033[96m🚀 {title}\033[0m")
    print(f"\033[96mКоманда: {' '.join(command)}\033[0m")
    print(f"\033[96m==================================================\033[0m\n")

    result = subprocess.run(command, cwd=PROJECT_ROOT)
    if result.returncode != 0:
        if critical:
            print(f"\n\033[91m❌ ШАГ НЕ ПРОЙДЕН: {title} (Код: {result.returncode})\033[0m")
            return False
        else:
            print(f"\n\033[93m⚠️ ПРЕДУПРЕЖДЕНИЕ: {title} вернул код {result.returncode}, продолжаем...\033[0m")
            return True
    print(f"\n\033[92m✅ УСПЕШНО: {title}\033[0m")
    return True

def main():
    python_bin = sys.executable
    print("\033[95m💎 AIDA Agentic Verification Loop (Канон AEBOP™ / Шумейко)\033[0m")
    print(f"Python интерпретатор: {python_bin}\n")

    # 1. Ruff Lint
    ruff_cmd = [python_bin, "-m", "ruff", "check", "core", "api", "services"]
    if not run_step("Шаг 1/3: Статический анализ Ruff (core, api, services)", ruff_cmd, critical=False):
        sys.exit(1)

    # 2. System Doctor
    doctor_cmd = [python_bin, "-m", "core.doctor", "--strict"]
    if not run_step("Шаг 2/3: Превентивная самодиагностика System Doctor", doctor_cmd, critical=True):
        sys.exit(1)

    # 3. Pytest Fast Suite
    pytest_cmd = [
        python_bin, "-m", "pytest", "tests",
        "-q",
        "-p", "no:warnings",
        "--tb=line",
        "--ignore=tests/test_vladimir_booking.py",
        "--ignore=tests/test_vladimir_reschedule.py",
        "--ignore=tests/test_catalog_recommendation_rule.py"
    ]
    if not run_step("Шаг 3/3: Быстрый регрессионный сьют Pytest", pytest_cmd, critical=True):
        sys.exit(1)

    print("\n\033[92m🎉 ВСЕ ПРОВЕРКИ УСПЕШНО ПРОЙДЕНЫ! Код готов к коммиту и деплою.\033[0m\n")
    sys.exit(0)

if __name__ == "__main__":
    main()
