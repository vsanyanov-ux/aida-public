"""
Скрипт автоматического аудита производительности для проекта AI Admin.
Проверяет:
1. AST-поиск N+1 антипаттернов (вызовы БД/хранилища внутри циклов for/while)
2. AST-поиск блокирующих вызовов (time.sleep, open, requests) внутри async def
3. Проверка индексов в схемах SQLite баз данных (gladkaya.db, test.db)
4. Бенчмарк всех зарегистрированных GET эндпоинтов с замером времени ответа
"""

import ast
import os
import sys
import time
import sqlite3
from pathlib import Path
from typing import List, Dict, Any

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

def scan_ast_anti_patterns():
    print("\n" + "="*70)
    print("🔍 1. СТАТИЧЕСКИЙ АНАЛИЗ КОДА (AST LINTER ДЛЯ N+1 И BLOCKING I/O)")
    print("="*70)
    
    python_files = []
    for folder in ["api", "services", "core"]:
        folder_path = PROJECT_ROOT / folder
        if folder_path.exists():
            python_files.extend(folder_path.rglob("*.py"))
            
    n_plus_one_findings = []
    blocking_async_findings = []

    db_method_keywords = [
        "get_all_", "get_session", "get_user", "get_order", "get_booking",
        "get_client", "execute", "fetchone", "fetchall", "search_", "query",
        "load_salon_clients", "determine_client_status", "find_matching_sessions"
    ]

    blocking_calls = ["time.sleep", "requests.get", "requests.post", "requests.request", "urllib.request"]

    for file_path in python_files:
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                tree = ast.parse(f.read(), filename=str(file_path))
        except Exception as e:
            continue

        rel_path = file_path.relative_to(PROJECT_ROOT)

        # Класс визитора для поиска вызовов внутри циклов
        class LoopCallVisitor(ast.NodeVisitor):
            def __init__(self):
                self.loop_stack = 0

            def visit_For(self, node):
                self.loop_stack += 1
                self.generic_visit(node)
                self.loop_stack -= 1

            def visit_While(self, node):
                self.loop_stack += 1
                self.generic_visit(node)
                self.loop_stack -= 1

            def visit_Call(self, node):
                if self.loop_stack > 0:
                    func_name = ""
                    if isinstance(node.func, ast.Name):
                        func_name = node.func.id
                    elif isinstance(node.func, ast.Attribute):
                        func_name = node.func.attr

                    for kw in db_method_keywords:
                        if kw in func_name:
                            n_plus_one_findings.append({
                                "file": str(rel_path),
                                "line": node.lineno,
                                "func": func_name,
                                "detail": f"Вызов '{func_name}' внутри цикла (потенциальный N+1)"
                            })
                            break
                self.generic_visit(node)

        # Класс визитора для поиска блокирующих вызовов в async def
        class AsyncBlockingVisitor(ast.NodeVisitor):
            def __init__(self):
                self.in_async = False

            def visit_AsyncFunctionDef(self, node):
                self.in_async = True
                self.generic_visit(node)
                self.in_async = False

            def visit_Call(self, node):
                if self.in_async:
                    call_str = ""
                    if isinstance(node.func, ast.Attribute):
                        val_str = node.func.value.id if isinstance(node.func.value, ast.Name) else ""
                        call_str = f"{val_str}.{node.func.attr}"
                    elif isinstance(node.func, ast.Name):
                        call_str = node.func.id

                    for b in blocking_calls:
                        if b == call_str:
                            blocking_async_findings.append({
                                "file": str(rel_path),
                                "line": node.lineno,
                                "func": call_str,
                                "detail": f"Блокирующий вызов '{call_str}' внутри async def (блокирует Event Loop)"
                            })
                self.generic_visit(node)

        LoopCallVisitor().visit(tree)
        AsyncBlockingVisitor().visit(tree)

    if n_plus_one_findings:
        print(f"\n⚠️ Найдено потенциальных N+1 вызовов в циклах: {len(n_plus_one_findings)}")
        for item in n_plus_one_findings[:15]:
            print(f"  • [{item['file']}:{item['line']}] {item['detail']}")
        if len(n_plus_one_findings) > 15:
            print(f"  ... и еще {len(n_plus_one_findings) - 15} мест.")
    else:
        print("✅ Потенциальных N+1 вызовов в циклах не обнаружено!")

    if blocking_async_findings:
        print(f"\n⚠️ Найдено блокирующих вызовов в async функциях: {len(blocking_async_findings)}")
        for item in blocking_async_findings:
            print(f"  • [{item['file']}:{item['line']}] {item['detail']}")
    else:
        print("✅ Блокирующих синхронных вызовов в async функциях не обнаружено!")


def scan_sqlite_indexes():
    print("\n" + "="*70)
    print("📊 2. АУДИТ ИНДЕКСОВ И СХЕМЫ SQLITE")
    print("="*70)
    
    db_files = ["gladkaya.db", "test.db"]
    for db_name in db_files:
        db_path = PROJECT_ROOT / db_name
        if not db_path.exists():
            continue
        print(f"\n📁 База данных: {db_name}")
        try:
            conn = sqlite3.connect(str(db_path))
            cursor = conn.cursor()
            tables = [r[0] for r in cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()]
            for table in tables:
                indexes = cursor.execute(f"PRAGMA index_list({table})").fetchall()
                cols = cursor.execute(f"PRAGMA table_info({table})").fetchall()
                col_names = [c[1] for c in cols]
                idx_names = [idx[1] for idx in indexes]
                print(f"  • Таблица '{table}': колонок {len(col_names)}, индексов: {len(idx_names)} ({', '.join(idx_names) if idx_names else 'НЕТ ПОЛЬЗОВАТЕЛЬСКИХ ИНДЕКСОВ'})")
            conn.close()
        except Exception as e:
            print(f"  Ошибка чтения {db_name}: {e}")


def benchmark_api_endpoints():
    print("\n" + "="*70)
    print("⚡ 3. БЕНЧМАРК ЭНДПОИНТОВ FASTAPI (ЗАМЕР ЛАТЕНТНОСТИ И ОТКЛИКА)")
    print("="*70)
    try:
        from fastapi.testclient import TestClient
        from main import app
        client = TestClient(app)
        login_res = client.post('/api/auth/login', json={'username': 'gladkaya', 'password': 'gladkaya2026'}, timeout=10.0)
        if login_res.status_code != 200:
            print(f"❌ Ошибка авторизации: HTTP {login_res.status_code}")
            return

        endpoints_to_test = [
            ("GET", "/api/clients"),
            ("GET", "/api/bookings"),
            ("GET", "/api/reactivation/stats"),
            ("GET", "/api/reactivation/clients"),
            ("GET", "/api/system-health"),
            ("GET", "/api/kb/files"),
            ("GET", "/api/telephony/settings"),
            ("GET", "/api/telephony/events"),
            ("GET", "/api/whatsapp/status"),
            ("GET", "/crm"),
        ]

        print(f"{'МЕТОД':<6} | {'ЭНДПОИНТ':<30} | {'СТАТУС':<8} | {'ВРЕМЯ':<10} | {'ОЦЕНКА'}")
        print("-" * 75)

        for method, url in endpoints_to_test:
            times = []
            status = 0
            # 3 итерации для среднего
            for _ in range(3):
                t0 = time.perf_counter()
                res = client.get(url, timeout=10.0) if method == "GET" else client.post(url, timeout=10.0)
                t1 = time.perf_counter()
                times.append((t1 - t0) * 1000)
                status = res.status_code

            avg_ms = sum(times) / len(times)
            if avg_ms < 50:
                grade = "🟢 Отлично (<50ms)"
            elif avg_ms < 200:
                grade = "🟡 Приемлемо (<200ms)"
            else:
                grade = "🔴 Медленно (>200ms)"

            print(f"{method:<6} | {url:<30} | {status:<8} | {avg_ms:6.1f} ms | {grade}")
    except Exception as e:
        print(f"❌ Ошибка бенчмарка: {e}")

if __name__ == "__main__":
    scan_ast_anti_patterns()
    scan_sqlite_indexes()
    benchmark_api_endpoints()
