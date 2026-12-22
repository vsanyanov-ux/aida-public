"""
Zen Architecture Auditor (scripts/zen_audit.py)
-----------------------------------------------
Статический анализатор и дзен-линтер кодовой базы по 4 канонам:
1. Тандэн (丹田) — Автономия Ядра / Запрет обратного тока
2. Кансо (簡素) — Очищение формы / «Смерть стилуса»
3. Мусин (無心) — Чистота потока / Отсутствие застревания
4. Дзансин (残心) — Устойчивость духа / Предохранители сети
"""

import os
import ast
import sys
from pathlib import Path
from typing import List, Dict, Any

# Поддержка UTF-8 в Windows-терминалах
if sys.platform.startswith("win"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

PROJECT_ROOT = Path(__file__).resolve().parent.parent

class ZenCodeVisitor(ast.NodeVisitor):
    def __init__(self, filepath: Path, rel_path: str):
        self.filepath = filepath
        self.rel_path = rel_path
        self.issues = {
            "tanden": [],
            "kanso": [],
            "mushin": [],
            "zanshin": []
        }
        self.current_function = None
        self.function_lengths = {}
        self.clients_with_timeout = set()

    def visit_Import(self, node):
        for alias in node.names:
            self._check_tanden_import(alias.name, node.lineno)
        self.generic_visit(node)

    def visit_ImportFrom(self, node):
        if node.module:
            self._check_tanden_import(node.module, node.lineno)
        self.generic_visit(node)

    def _check_tanden_import(self, module_name: str, lineno: int):
        # Если файл находится в core/ или domain/логике, он не должен зависеть от веб-ручек и мессенджеров
        if "core" in self.rel_path.split(os.sep) or "database" in self.rel_path.split(os.sep):
            prohibited_in_core = [
                "fastapi", "flask", "aiogram", "telebot", "whatsapp_bridge", "green_api"
            ]
            for bad_dep in prohibited_in_core:
                if bad_dep in module_name.lower():
                    self.issues["tanden"].append({
                        "line": lineno,
                        "msg": f"Обратный ток: ядро `{self.rel_path}` импортирует внешнюю лампочку `{module_name}`"
                    })

    def visit_FunctionDef(self, node):
        old_fn = self.current_function
        self.current_function = node.name
        fn_len = (node.end_lineno or node.lineno) - node.lineno
        self.function_lengths[node.name] = fn_len

        # Кансо: проверка на функции-монстры (> 120 строк) в рабочем коде сервисов и API
        is_script_or_eval = any(folder in self.rel_path.split(os.sep) for folder in ["scripts", "evals", "deploy"])
        is_db_schema_init = node.name in ["_init_db", "init_database", "create_tables"]

        if fn_len > 120 and not is_script_or_eval and not is_db_schema_init:
            self.issues["kanso"].append({
                "line": node.lineno,
                "msg": f"Стилус (раздутая форма): функция `{node.name}` занимает {fn_len} строк. Нужна декомпозиция."
            })

        # Мусин: функция с именем get_* не должна иметь сайд-эффектов мутации (commit, save, update, delete)
        if node.name.startswith("get_") or node.name.startswith("fetch_") or node.name.startswith("read_"):
            for child in ast.walk(node):
                if isinstance(child, ast.Attribute) and child.attr in ["commit", "delete", "save", "update", "execute_update"]:
                    self.issues["mushin"].append({
                        "line": child.lineno,
                        "msg": f"Скрытый сайд-эффект: функция `{node.name}` называется как запрос, но вызывает мутацию `.{child.attr}`"
                    })

        self.generic_visit(node)
        self.current_function = old_fn

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ExceptHandler(self, node):
        # Дзансин: проверка на bare except или пустой pass без логирования
        is_auxiliary = any(folder in self.rel_path.split(os.sep) for folder in ["scripts", "evals", "deploy", "tests", "scratch"])
        if not is_auxiliary:
            is_bare = node.type is None
            is_broad = isinstance(node.type, ast.Name) and node.type.id in ["Exception", "BaseException"]
            
            is_only_pass = len(node.body) == 1 and isinstance(node.body[0], ast.Pass)

            if is_bare:
                self.issues["zanshin"].append({
                    "line": node.lineno,
                    "msg": "Опасный предохранитель: bare `except:` скрывает реальные фатальные сбои системы"
                })
            elif (is_bare or is_broad) and is_only_pass:
                self.issues["zanshin"].append({
                    "line": node.lineno,
                    "msg": f"Потерянный дзансин: `except {getattr(node.type, 'id', '')}: pass` проглатывает аварию в тишине"
                })

        self.generic_visit(node)

    def visit_With(self, node):
        self._register_with_timeouts(node)
        self.generic_visit(node)

    def visit_AsyncWith(self, node):
        self._register_with_timeouts(node)
        self.generic_visit(node)

    def _register_with_timeouts(self, node):
        for item in node.items:
            if isinstance(item.context_expr, ast.Call):
                has_to = any(kw.arg == "timeout" for kw in item.context_expr.keywords)
                if has_to and isinstance(item.optional_vars, ast.Name):
                    self.clients_with_timeout.add(item.optional_vars.id)

    def visit_Call(self, node):
        # Дзансин: сетевые вызовы requests.get/post/put/delete и urlopen без таймаута
        is_auxiliary = any(folder in self.rel_path.split(os.sep) for folder in ["scripts", "evals", "deploy", "tests", "scratch"])
        if not is_auxiliary and isinstance(node.func, ast.Attribute):
            has_timeout = any(kw.arg == "timeout" for kw in node.keywords)

            # Проверка urlopen(...)
            if node.func.attr == "urlopen" and not has_timeout:
                self.issues["zanshin"].append({
                    "line": node.lineno,
                    "msg": "Зависание цепи: сетевой вызов `urlopen` без явного `timeout=...`"
                })

            elif node.func.attr in ["get", "post", "put", "delete", "patch"]:
                caller_name = ""
                if isinstance(node.func.value, ast.Name):
                    caller_name = node.func.value.id
                elif isinstance(node.func.value, ast.Attribute):
                    caller_name = node.func.value.attr

                is_network_caller = caller_name in ["requests", "http", "session", "httpx"]
                
                # Если вызывающий объект назван 'client':
                # Это сетевой HTTP-клиент, если метод post/put/delete/patch,
                # либо get() с URL-аргументом (http/https//url/endpoint) или HTTP-параметрами.
                if caller_name == "client":
                    if caller_name in self.clients_with_timeout:
                        has_timeout = True
                    if node.func.attr in ["post", "put", "delete", "patch"]:
                        is_network_caller = True
                    elif node.func.attr == "get":
                        has_url_arg = False
                        if node.args:
                            first_arg = node.args[0]
                            if isinstance(first_arg, ast.Constant) and isinstance(first_arg.value, str):
                                if "http://" in first_arg.value or "https://" in first_arg.value or "/" in first_arg.value:
                                    has_url_arg = True
                            elif isinstance(first_arg, ast.JoinedStr):
                                has_url_arg = True
                            elif isinstance(first_arg, ast.Name) and any(u in first_arg.id.lower() for u in ["url", "endpoint", "path"]):
                                has_url_arg = True

                        has_http_kwargs = any(kw.arg in ["params", "headers", "json", "data", "auth"] for kw in node.keywords)
                        if has_url_arg or has_http_kwargs:
                            is_network_caller = True

                if is_network_caller and not has_timeout:
                    self.issues["zanshin"].append({
                        "line": node.lineno,
                        "msg": f"Зависание цепи: сетевой вызов `{caller_name}.{node.func.attr}` без явного `timeout=...`"
                    })

        self.generic_visit(node)


def audit_file(filepath: Path) -> Dict[str, List[Any]]:
    rel_path = str(filepath.relative_to(PROJECT_ROOT))
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            code = f.read()
        tree = ast.parse(code, filename=str(filepath))
        visitor = ZenCodeVisitor(filepath, rel_path)
        visitor.visit(tree)
        return visitor.issues
    except Exception as e:
        return {
            "tanden": [],
            "kanso": [],
            "mushin": [],
            "zanshin": [{"line": 1, "msg": f"Не удалось распарсить файл (синтаксис): {e}"}]
        }


def run_zen_audit():
    print("\n" + "="*60)
    print("🥋 ЗАПУСК ZEN ARCHITECTURE AUDITOR (4 КАНОНА ДЗЕНА)")
    print("="*60)
    print(f"Корень проекта: {PROJECT_ROOT}\n")

    target_dirs = ["core", "services", "api", "database", "."]
    scanned_files = 0
    all_issues = {
        "tanden": [],
        "kanso": [],
        "mushin": [],
        "zanshin": []
    }

    ignore_dirs = {".venv", ".git", "__pycache__", "backups", "scratch", "media_29036565", ".pytest_cache", "node_modules"}

    for root, dirs, files in os.walk(PROJECT_ROOT):
        dirs[:] = [d for d in dirs if d not in ignore_dirs]
        for f in files:
            if f.endswith(".py") and not f.startswith("test_") and f != "zen_audit.py":
                py_path = Path(root) / f
                scanned_files += 1
                issues = audit_file(py_path)
                rel = str(py_path.relative_to(PROJECT_ROOT))
                for canon in all_issues:
                    for item in issues[canon]:
                        all_issues[canon].append((rel, item["line"], item["msg"]))

    # Вывод результатов
    canons_meta = [
        ("tanden", "1. 丹田 ТАНДЭН (Автономия Ядра / Запрет Обратного Тока)", "🟢 ЧИСТО", "🔴 ОБРАТНЫЙ ТОК"),
        ("kanso", "2. 簡素 КАНСО (Очищение Формы / Смерть Стилуса)", "🟢 ЧИСТО", "🟡 НАЙДЕН СТИЛУС / ИЗБЫТОК"),
        ("mushin", "3. 無心 МУСИН (Чистота Потока & Сайд-эффекты)", "🟢 ЧИСТО", "🟡 СОПРОТИВЛЕНИЕ СРЕДЫ"),
        ("zanshin", "4. 残心 ДЗАНСИН (Устойчивость Духа & Предохранители)", "🟢 ЧИСТО", "🔴 СЛАБЫЙ ПРЕДОХРАНИТЕЛЬ")
    ]

    total_warnings = sum(len(all_issues[c]) for c in all_issues)

    for key, title, ok_label, warn_label in canons_meta:
        issues = all_issues[key]
        status = ok_label if not issues else f"{warn_label} ({len(issues)})"
        print(f"\n{title}")
        print(f"Статус: {status}")
        if issues:
            for file, line, msg in issues[:8]:  # Показываем топ-8
                print(f"  • [{file}:{line}] {msg}")
            if len(issues) > 8:
                print(f"  ... и еще {len(issues) - 8} замечаний.")

    print("\n" + "-"*60)
    print(f"📊 ИТОГ: Просканировано файлов: {scanned_files}. Всего замечаний: {total_warnings}")
    
    if total_warnings == 0:
        print("✨ Сатори! Архитектура находится в состоянии кристальной чистоты и баланса.")
    else:
        recs = []
        if all_issues["zanshin"]:
            recs.append("устраните замечания Дзансин (сетевые таймауты и скрытые ошибки)")
        if all_issues["tanden"]:
            recs.append("укрепите автономию Тандэн (ликвидируйте обратный ток)")
        if all_issues["mushin"]:
            recs.append("спрямите поток Мусин (уберите скрытые мутации)")
        if all_issues["kanso"]:
            recs.append("проведите плановую декомпозицию узлов Кансо (> 120 строк)")
        print("💡 Рекомендация: " + "; ".join(recs) + ".")
    print("="*60 + "\n")


if __name__ == "__main__":
    run_zen_audit()
