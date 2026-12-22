"""
scripts/agent_worktree.py — Менеджер Git Worktree для параллельной работы AI-субагентов (Канон Шумейко)

Позволяет запускать независимых агентов в параллельных изолированных директориях:
- create <task_name> — создать изолированный worktree и ветку agent/<task_name>
- list              — показать все активные worktree
- remove <task_name> — безопасно удалить worktree после мерджа/завершения
"""

import sys
import os
import shutil
import subprocess
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PARENT_DIR = PROJECT_ROOT.parent
WORKTREES_BASE_DIR = PARENT_DIR / "AI-Admin-worktrees"

def run_git(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(PROJECT_ROOT)] + args, capture_output=True, text=True, check=False)

def list_worktrees():
    print("\n\033[96m🌿 Активные Git Worktrees:\033[0m")
    res = run_git(["worktree", "list"])
    if res.stdout:
        print(res.stdout)
    else:
        print("  Worktree не найдены или ошибка:", res.stderr)

def create_worktree(task_name: str):
    clean_name = task_name.strip().replace(" ", "-").replace("/", "-")
    branch_name = f"agent/{clean_name}"
    target_path = WORKTREES_BASE_DIR / clean_name

    WORKTREES_BASE_DIR.mkdir(parents=True, exist_ok=True)

    if target_path.exists():
        print(f"\033[91m❌ Каталог {target_path} уже существует!\033[0m")
        return

    print(f"\033[96m🚀 Создание изолированного worktree для агента...\033[0m")
    print(f"  Ветка:  {branch_name}")
    print(f"  Путь:   {target_path}")

    res = run_git(["worktree", "add", "-b", branch_name, str(target_path)])
    if res.returncode != 0:
        print(f"\033[91m❌ Ошибка git worktree add: {res.stderr}\033[0m")
        return

    # Копирование .env файла для мгновенной работоспособности
    src_env = PROJECT_ROOT / ".env"
    dst_env = target_path / ".env"
    if src_env.exists() and not dst_env.exists():
        shutil.copy2(src_env, dst_env)
        print(f"  ✅ Скопирован .env в рабочую копию worktree.")

    print(f"\n\033[92m🎉 Worktree успешно создан!\033[0m")
    print(f"Агент может безопасно работать в: {target_path}")
    print(f"Команда для перехода: cd '{target_path}'\n")

def remove_worktree(task_name: str):
    clean_name = task_name.strip().replace(" ", "-").replace("/", "-")
    target_path = WORKTREES_BASE_DIR / clean_name

    print(f"\033[93m🧹 Удаление worktree {clean_name}...\033[0m")
    res = run_git(["worktree", "remove", str(target_path)])
    if res.returncode != 0:
        # Попытка с флагом --force
        res = run_git(["worktree", "remove", "--force", str(target_path)])

    if res.returncode == 0:
        print(f"\033[92m✅ Worktree {clean_name} успешно удален.\033[0m")
    else:
        print(f"\033[91m❌ Не удалось удалить worktree: {res.stderr}\033[0m")

def main():
    if len(sys.argv) < 2:
        print("Использование:")
        print("  python scripts/agent_worktree.py list")
        print("  python scripts/agent_worktree.py create <task_name>")
        print("  python scripts/agent_worktree.py remove <task_name>")
        sys.exit(1)

    cmd = sys.argv[1].lower()
    if cmd == "list":
        list_worktrees()
    elif cmd == "create" and len(sys.argv) >= 3:
        create_worktree(sys.argv[2])
    elif cmd == "remove" and len(sys.argv) >= 3:
        remove_worktree(sys.argv[2])
    else:
        print(f"Неизвестная команда или отсутствуют аргументы: {cmd}")
        sys.exit(1)

if __name__ == "__main__":
    main()
