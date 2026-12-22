"""
System Doctor: Pre-Flight & Runtime System Diagnostics.
Проверяет целостность SQLite баз данных, состояние экосистемы MAX (bot, personal, notifier),
доступность AI-провайдеров, настройки безопасности и окружение.

Запуск через CLI:
    python -m core.doctor
    python -m core.doctor --strict
    python -m core.doctor --json
"""

import sys
import os
import json
import time
import socket
import sqlite3
import urllib.request
import urllib.error
import urllib.parse
from typing import Dict, Any, List, Optional
from dataclasses import dataclass, field, asdict
from dotenv import load_dotenv

load_dotenv()

# Безопасный UTF-8 вывод для Windows консоли
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# ── МОДЕЛИ РЕЗУЛЬТАТОВ ДИАГНОСТИКИ ──────────────────────────────────────────

@dataclass
class CheckResult:
    category: str
    name: str
    passed: bool
    severity: str  # "CRITICAL", "WARNING", "INFO"
    detail: str
    latency_ms: Optional[float] = None
    recommendation: Optional[str] = None

@dataclass
class DoctorReport:
    timestamp: float = field(default_factory=time.time)
    health_score: float = 100.0  # 0 to 100
    total_checks: int = 0
    passed_checks: int = 0
    failed_critical: int = 0
    failed_warnings: int = 0
    checks: List[CheckResult] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "health_score": round(self.health_score, 1),
            "total_checks": self.total_checks,
            "passed_checks": self.passed_checks,
            "failed_critical": self.failed_critical,
            "failed_warnings": self.failed_warnings,
            "checks": [asdict(c) for c in self.checks]
        }


# ── ПРОВЕРКИ SQLITE БАЗ ДАННЫХ ───────────────────────────────────────────────

def check_sqlite_databases(project_root: str) -> List[CheckResult]:
    results = []
    db_names = ["crm.db", "gladkaya.db", "test.db"]

    # Автоматическое обнаружение баз данных динамических тенантов
    tenants_dir = os.path.join(project_root, "tenants")
    if os.path.isdir(tenants_dir):
        for f in sorted(os.listdir(tenants_dir)):
            if f.endswith(".db"):
                rel_path = os.path.join("tenants", f)
                if rel_path not in db_names:
                    db_names.append(rel_path)

    for db_name in db_names:
        db_path = os.path.join(project_root, db_name)
        if not os.path.exists(db_path):
            results.append(CheckResult(
                category="Database",
                name=f"SQLite: {db_name} file exists",
                passed=False,
                severity="WARNING",
                detail=f"Файл {db_name} не найден в корне проекта",
                recommendation=f"База данных {db_name} будет инициализирована при первом обращении."
            ))
            continue

        start_t = time.perf_counter()
        try:
            conn = sqlite3.connect(db_path, timeout=3.0)
            cursor = conn.cursor()

            # 1. PRAGMA integrity_check
            cursor.execute("PRAGMA integrity_check;")
            row = cursor.fetchone()
            latency = (time.perf_counter() - start_t) * 1000

            if row and row[0] == "ok":
                results.append(CheckResult(
                    category="Database",
                    name=f"SQLite: {db_name} integrity",
                    passed=True,
                    severity="CRITICAL",
                    detail=f"PRAGMA integrity_check = OK ({os.path.getsize(db_path) // 1024} KB)",
                    latency_ms=round(latency, 2)
                ))
            else:
                results.append(CheckResult(
                    category="Database",
                    name=f"SQLite: {db_name} integrity",
                    passed=False,
                    severity="CRITICAL",
                    detail=f"PRAGMA integrity_check FAILED: {row}",
                    latency_ms=round(latency, 2),
                    recommendation=f"Восстановите базу {db_name} из резервной копии!"
                ))

            # 2. PRAGMA journal_mode (WAL check)
            cursor.execute("PRAGMA journal_mode;")
            j_mode = cursor.fetchone()
            current_mode = (j_mode[0] if j_mode else "").upper()
            if current_mode == "WAL":
                results.append(CheckResult(
                    category="Database",
                    name=f"SQLite: {db_name} WAL Mode",
                    passed=True,
                    severity="WARNING",
                    detail="WAL (Write-Ahead Logging) активен, конкурентный доступ защищен"
                ))
            else:
                results.append(CheckResult(
                    category="Database",
                    name=f"SQLite: {db_name} WAL Mode",
                    passed=False,
                    severity="WARNING",
                    detail=f"Текущий режим: {current_mode} (рекомендуется WAL)",
                    recommendation="Выполните PRAGMA journal_mode=WAL для исключения блокировок базы."
                ))

            conn.close()
        except Exception as e:
            results.append(CheckResult(
                category="Database",
                name=f"SQLite: {db_name} connection",
                passed=False,
                severity="CRITICAL",
                detail=f"Ошибка открытия {db_name}: {e}",
                recommendation="Проверьте права доступа и наличие lock-файлов SQLite."
            ))

    return results


# ── ПРОВЕРКИ ЭКОСИСТЕМЫ MAX (BOT, PERSONAL, NOTIFIER) ───────────────────────

def _check_max_endpoint_connectivity() -> CheckResult:
    """Проверяет прямую сетевую доступность облачного шлюза platform-api.max.ru:443."""
    start_t = time.perf_counter()
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(3.0)
        sock.connect(("platform-api.max.ru", 443))
        sock.close()
        latency = (time.perf_counter() - start_t) * 1000
        return CheckResult(
            category="MAX Platform",
            name="MAX Cloud API Endpoint Connectivity",
            passed=True,
            severity="CRITICAL",
            detail="platform-api.max.ru:443 доступен напрямую",
            latency_ms=round(latency, 2),
        )
    except Exception as e:
        return CheckResult(
            category="MAX Platform",
            name="MAX Cloud API Endpoint Connectivity",
            passed=False,
            severity="CRITICAL",
            detail=f"Не удается подключиться к platform-api.max.ru:443: {e}",
            recommendation="Проверьте сетевой доступ и файрвол хоста к platform-api.max.ru.",
        )


def _check_max_bot() -> List[CheckResult]:
    """Проверяет настройки и доступность входящего бота MAX (клиентские диалоги)."""
    results = []

    # Поиск токена: глобальный или тенантные (TEST, GLADKAYA и др.)
    token = (
        os.getenv("MAXBOT_TOKEN")
        or os.getenv("MAXBOT_API_TOKEN")
        or os.getenv("MAXBOT_TOKEN_TEST")
        or os.getenv("MAXBOT_TOKEN_GLADKAYA")
        or ""
    ).strip()

    bot_name = (
        os.getenv("MAXBOT_BOT_NAME")
        or os.getenv("MAXBOT_BOT_NAME_TEST")
        or "id614312877742_bot"
    ).strip()

    if not token or "your_maxbot" in token:
        results.append(
            CheckResult(
                category="MAX Bot",
                name="MAX Bot API Token",
                passed=False,
                severity="WARNING",
                detail="MAXBOT_TOKEN / MAXBOT_API_TOKEN не задан в .env",
                recommendation="Установите токен бота из dev.max.ru для входящих клиентских диалогов.",
            )
        )
        return results

    start_t = time.perf_counter()
    try:
        req = urllib.request.Request(
            "https://platform-api.max.ru/me",
            headers={"Authorization": token, "User-Agent": "AIDoctor/1.0"},
        )
        with urllib.request.urlopen(req, timeout=3.5) as resp:
            latency = (time.perf_counter() - start_t) * 1000
            if resp.status == 200:
                data = json.loads(resp.read().decode())
                username = data.get("username") or bot_name
                first_name = data.get("first_name", "MAX Bot").strip()
                uid = data.get("user_id", "N/A")
                results.append(
                    CheckResult(
                        category="MAX Bot",
                        name="MAX Bot API Token & Connectivity",
                        passed=True,
                        severity="CRITICAL",
                        detail=f"Бот @{username} ({first_name}, ID: {uid}) активен и отвечает",
                        latency_ms=round(latency, 2),
                    )
                )
            else:
                results.append(
                    CheckResult(
                        category="MAX Bot",
                        name="MAX Bot API Token & Connectivity",
                        passed=False,
                        severity="CRITICAL",
                        detail=f"MAX Bot API ответил кодом {resp.status}",
                        recommendation="Проверьте валидность MAXBOT_TOKEN в dev.max.ru.",
                    )
                )
    except urllib.error.HTTPError as he:
        latency = (time.perf_counter() - start_t) * 1000
        if he.code in (401, 403):
            results.append(
                CheckResult(
                    category="MAX Bot",
                    name="MAX Bot API Token & Connectivity",
                    passed=False,
                    severity="CRITICAL",
                    detail=f"Ошибка авторизации токена MAX Bot: HTTP {he.code}",
                    latency_ms=round(latency, 2),
                    recommendation="Проверьте правильность MAXBOT_TOKEN в dev.max.ru.",
                )
            )
        else:
            results.append(
                CheckResult(
                    category="MAX Bot",
                    name="MAX Bot API Token & Connectivity",
                    passed=False,
                    severity="WARNING",
                    detail=f"MAX API вернул ошибку HTTP {he.code}",
                    latency_ms=round(latency, 2),
                )
            )
    except Exception as e:
        results.append(
            CheckResult(
                category="MAX Bot",
                name="MAX Bot API Token & Connectivity",
                passed=False,
                severity="WARNING",
                detail=f"Сетевая ошибка обращения к MAX Bot API: {e}",
                recommendation="Проверьте интернет-соединение и доступ к platform-api.max.ru.",
            )
        )

    return results


def _check_max_personal(project_root: str) -> List[CheckResult]:
    """Проверяет состояние self-hosted моста личного MAX (PyMax) и хранилища сессий."""
    results = []

    # 1. Проверка доступности шлюза max_bridge
    candidate_urls = [
        os.getenv("MAX_PERSONAL_BRIDGE_URL_TEST", "").rstrip("/"),
        os.getenv("MAX_PERSONAL_BRIDGE_URL", "").rstrip("/"),
        os.getenv("MAX_BRIDGE_URL", "").rstrip("/"),
        "http://localhost:3005",
        "http://127.0.0.1:3005",
        "http://max-bridge-test:3005",
        "http://localhost:8004",
    ]
    candidate_urls = [u for u in dict.fromkeys(candidate_urls) if u]

    bridge_found = False
    for b_url in candidate_urls:
        # Быстрый socket pre-check для хоста и порта
        try:
            parsed = urllib.parse.urlparse(b_url)
            host = parsed.hostname or "127.0.0.1"
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(0.3)
            sock.connect((host, port))
            sock.close()
        except Exception:
            continue

        start_t = time.perf_counter()
        try:
            health_url = f"{b_url}/health"
            req = urllib.request.Request(health_url, headers={"User-Agent": "AIDoctor/1.0"})
            with urllib.request.urlopen(req, timeout=1.5) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode())
                    latency = (time.perf_counter() - start_t) * 1000
                    bridge_type = data.get("bridge", "max-personal")
                    connected = data.get("connected", False)
                    tenants = data.get("tenants", {})
                    ready_tenants = [k for k, v in tenants.items() if v]

                    status_str = "READY" if connected or ready_tenants else "INITIALIZING / STANDBY"
                    results.append(
                        CheckResult(
                            category="MAX Personal",
                            name="MAX Personal Bridge Health",
                            passed=True,
                            severity="CRITICAL",
                            detail=f"Bridge ({bridge_type}) доступен на {b_url} [Статус: {status_str}, Тенантов: {len(tenants)}]",
                            latency_ms=round(latency, 2),
                        )
                    )
                    bridge_found = True
                    break
        except Exception:
            pass

    if not bridge_found:
        results.append(
            CheckResult(
                category="MAX Personal",
                name="MAX Personal Bridge Health",
                passed=False,
                severity="WARNING",
                detail="Локальный мост MAX Personal Bridge недоступен по портам 3005/8004",
                recommendation="Запустите мост через docker-compose up -d max-bridge или python max_bridge/server.py",
            )
        )

    # 2. Проверка директории сессий max_sessions
    sessions_dir = os.path.join(project_root, "max_sessions")
    if os.path.isdir(sessions_dir):
        active_session_dbs = []
        for root, _, files in os.walk(sessions_dir):
            for f in files:
                if f == "session.db":
                    active_session_dbs.append(os.path.relpath(os.path.join(root, f), project_root))
        if active_session_dbs:
            results.append(
                CheckResult(
                    category="MAX Personal",
                    name="MAX Personal Sessions Storage",
                    passed=True,
                    severity="INFO",
                    detail=f"Папка max_sessions активна ({len(active_session_dbs)} сохраненных session.db)",
                )
            )
        else:
            results.append(
                CheckResult(
                    category="MAX Personal",
                    name="MAX Personal Sessions Storage",
                    passed=True,
                    severity="INFO",
                    detail="Папка max_sessions готова к авторизации тенантов",
                )
            )
    else:
        results.append(
            CheckResult(
                category="MAX Personal",
                name="MAX Personal Sessions Storage",
                passed=True,
                severity="INFO",
                detail="Папка max_sessions будет создана при первом запуске моста",
            )
        )

    return results


def _check_max_notifier() -> List[CheckResult]:
    """Проверяет настройки и доступность общего бота операционных оповещений MAX (se15084870_1_bot)."""
    results = []

    notify_token = (os.getenv("MAX_NOTIFY_BOT_TOKEN") or "").strip()
    bot_name = (os.getenv("MAX_NOTIFY_BOT_NAME") or "se15084870_1_bot").strip()

    if not notify_token or "your_max" in notify_token:
        results.append(
            CheckResult(
                category="MAX Notifier",
                name="MAX Notifier Bot Token",
                passed=False,
                severity="WARNING",
                detail="MAX_NOTIFY_BOT_TOKEN не задан в .env",
                recommendation="Установите токен бота оповещений se15084870_1_bot для доставки алертов мастера.",
            )
        )
    else:
        start_t = time.perf_counter()
        try:
            req = urllib.request.Request(
                "https://platform-api.max.ru/me",
                headers={"Authorization": notify_token, "User-Agent": "AIDoctor/1.0"},
            )
            with urllib.request.urlopen(req, timeout=3.5) as resp:
                latency = (time.perf_counter() - start_t) * 1000
                if resp.status == 200:
                    data = json.loads(resp.read().decode())
                    username = data.get("username") or bot_name
                    first_name = data.get("first_name", "MAX Notifier").strip()
                    uid = data.get("user_id", "N/A")
                    results.append(
                        CheckResult(
                            category="MAX Notifier",
                            name="MAX Notifier Bot Token & Connectivity",
                            passed=True,
                            severity="CRITICAL",
                            detail=f"Бот оповещений @{username} ({first_name}, ID: {uid}) активен",
                            latency_ms=round(latency, 2),
                        )
                    )
                else:
                    results.append(
                        CheckResult(
                            category="MAX Notifier",
                            name="MAX Notifier Bot Token & Connectivity",
                            passed=False,
                            severity="CRITICAL",
                            detail=f"MAX Notifier API ответил кодом {resp.status}",
                            recommendation="Проверьте валидность MAX_NOTIFY_BOT_TOKEN в dev.max.ru.",
                        )
                    )
        except urllib.error.HTTPError as he:
            latency = (time.perf_counter() - start_t) * 1000
            if he.code in (401, 403):
                results.append(
                    CheckResult(
                        category="MAX Notifier",
                        name="MAX Notifier Bot Token & Connectivity",
                        passed=False,
                        severity="CRITICAL",
                        detail=f"Ошибка авторизации токена MAX Notifier: HTTP {he.code}",
                        latency_ms=round(latency, 2),
                        recommendation="Проверьте правильность MAX_NOTIFY_BOT_TOKEN в dev.max.ru.",
                    )
                )
            else:
                results.append(
                    CheckResult(
                        category="MAX Notifier",
                        name="MAX Notifier Bot Token & Connectivity",
                        passed=False,
                        severity="WARNING",
                        detail=f"MAX API вернул ошибку HTTP {he.code}",
                        latency_ms=round(latency, 2),
                    )
                )
        except Exception as e:
            results.append(
                CheckResult(
                    category="MAX Notifier",
                    name="MAX Notifier Bot Token & Connectivity",
                    passed=False,
                    severity="WARNING",
                    detail=f"Сетевая ошибка обращения к MAX Notifier API: {e}",
                    recommendation="Проверьте доступность platform-api.max.ru с хоста.",
                )
            )

    # Проверка получателей операционных уведомлений мастера (user_id в MAX)
    recipients = []
    try:
        from core.config import get_admin_max_chat_ids
        for b_t in ("test", "gladkaya"):
            for r in get_admin_max_chat_ids(business_type=b_t):
                if str(r) not in recipients:
                    recipients.append(str(r))
    except Exception:
        pass

    for env_k in (
        "MAX_ADMIN_USER_IDS_TEST",
        "MAX_ADMIN_USER_IDS_GLADKAYA",
        "MAX_ADMIN_CHAT_IDS",
        "MAX_ADMIN_CHAT_ID",
        "MAX_ADMIN_USER_IDS",
        "MAX_ADMIN_USER_ID",
    ):
        val = os.getenv(env_k, "").strip()
        if val:
            for p in val.replace(";", ",").split(","):
                p_clean = p.strip()
                if p_clean and p_clean not in recipients:
                    recipients.append(p_clean)

    if recipients:
        results.append(
            CheckResult(
                category="MAX Notifier",
                name="MAX Admin Alert Recipients",
                passed=True,
                severity="INFO",
                detail=f"Настроены получатели алертов MAX (user_id): {', '.join(recipients)}",
            )
        )
    else:
        results.append(
            CheckResult(
                category="MAX Notifier",
                name="MAX Admin Alert Recipients",
                passed=False,
                severity="WARNING",
                detail="Получатели алертов MAX не настроены (max_admin_chat_ids пуст). При сбоях оповещения не придут!",
                recommendation="Укажите user_id администраторов в настройках тенанта или переменной MAX_ADMIN_CHAT_IDS.",
            )
        )

    return results


def check_max_platform(project_root: Optional[str] = None) -> List[CheckResult]:
    """
    Комплексная диагностика экосистемы MAX:
    1. Сетевая доступность облачного шлюза platform-api.max.ru
    2. Входящий бот MAX (bot)
    3. Self-hosted мост личного MAX (personal)
    4. Бот операционных уведомлений и алертов мастера (notifier)
    """
    if not project_root:
        project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

    results = []
    results.append(_check_max_endpoint_connectivity())
    results.extend(_check_max_bot())
    results.extend(_check_max_personal(project_root))
    results.extend(_check_max_notifier())
    return results


# ── ПРОВЕРКИ AI ПРОВАЙДЕРОВ ─────────────────────────────────────────────────

def check_ai_providers() -> List[CheckResult]:
    """Проверяет настройки внешних AI провайдеров (DeepSeek / AITunnel)."""
    results = []

    api_key = os.getenv("AITUNNEL_API_KEY") or os.getenv("DEEPSEEK_API_KEY", "")
    if not api_key:
        results.append(CheckResult(
            category="AI Provider",
            name="DeepSeek / AITunnel API Key",
            passed=False,
            severity="CRITICAL",
            detail="Ключ DEEPSEEK_API_KEY / AITUNNEL_API_KEY не установлен в .env",
            recommendation="Добавьте действительный API-ключ в файл .env"
        ))
    else:
        results.append(CheckResult(
            category="AI Provider",
            name="DeepSeek / AITunnel API Key",
            passed=True,
            severity="CRITICAL",
            detail=f"Ключ обнаружен ({api_key[:6]}...{api_key[-4:]})"
        ))

    return results


# Обратная совместимость для внешних вызовов check_external_providers
check_external_providers = check_ai_providers


# ── ПРОВЕРКИ БЕЗОПАСНОСТИ И КОМПЛАЕНСА ────────────────────────────────────────

def check_security_and_compliance() -> List[CheckResult]:
    results = []
    env_name = (os.getenv("APP_ENV") or os.getenv("ENV") or os.getenv("ENVIRONMENT") or "development").strip().lower()
    is_prod = env_name in ("prod", "production")
    session_secret = os.getenv("SESSION_SECRET_KEY", "")

    if not session_secret:
        if is_prod:
            results.append(CheckResult(
                category="Security",
                name="Session Secret & HMAC Key",
                passed=False,
                severity="CRITICAL",
                detail="SESSION_SECRET_KEY не задан в .env для продакшена!",
                recommendation="Сгенерируйте и установите стойкий SESSION_SECRET_KEY для защиты кук и HMAC QR-токенов."
            ))
        else:
            results.append(CheckResult(
                category="Security",
                name="Session Secret & HMAC Key",
                passed=True,
                severity="INFO",
                detail="SESSION_SECRET_KEY не задан (активен временный ключ разработки)"
            ))
    else:
        results.append(CheckResult(
            category="Security",
            name="Session Secret & HMAC Key",
            passed=True,
            severity="INFO",
            detail="Стойкий ключ сессий и HMAC-подписей активен"
        ))

    admin_pwd = (os.getenv("ADMIN_CRM_PASSWORD") or os.getenv("ADMIN_PASSWORD") or "").strip()
    weak_defaults = {
        "admin", "password", "123456", "12345678", "qwerty",
        "your_admin_password_here", "replace_with_strong_admin_password",
    }
    if not admin_pwd or admin_pwd.lower() in weak_defaults or len(admin_pwd) < 8:
        results.append(CheckResult(
            category="Security",
            name="Admin CRM Password",
            passed=not is_prod,
            severity="CRITICAL" if is_prod else "WARNING",
            detail=(
                "ADMIN_CRM_PASSWORD не задан или использует слабый/дефолтный пароль!"
                if is_prod
                else "ADMIN_CRM_PASSWORD не задан или слабый (встроенный вход 'admin' заблокирован)"
            ),
            recommendation="Задайте стойкий ADMIN_CRM_PASSWORD (не короче 8 символов) в .env."
        ))
    else:
        results.append(CheckResult(
            category="Security",
            name="Admin CRM Password",
            passed=True,
            severity="INFO",
            detail="Стойкий пароль встроенного администратора CRM настроен"
        ))

    return results


# ── ГЛАВНЫЙ ОРКЕСТРАТОР ДИАГНОСТИКИ ──────────────────────────────────────────

def diagnose_system(project_root: Optional[str] = None) -> DoctorReport:
    """
    Запускает полный цикл проверок и формирует диагностический отчет.
    """
    if not project_root:
        project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

    report = DoctorReport()
    
    # Сбор результатов по всем категориям
    all_checks: List[CheckResult] = []
    all_checks.extend(check_sqlite_databases(project_root))
    all_checks.extend(check_max_platform(project_root))
    all_checks.extend(check_ai_providers())
    all_checks.extend(check_security_and_compliance())

    report.checks = all_checks
    report.total_checks = len(all_checks)
    
    # Подсчет статистики и Health Score
    critical_weight = 15.0
    warning_weight = 5.0
    penalty = 0.0

    for c in all_checks:
        if c.passed:
            report.passed_checks += 1
        else:
            if c.severity == "CRITICAL":
                report.failed_critical += 1
                penalty += critical_weight
            elif c.severity == "WARNING":
                report.failed_warnings += 1
                penalty += warning_weight

    report.health_score = max(0.0, 100.0 - penalty)
    return report


# ── CLI РЕНДЕРИНГ И ВЫВОД В ТЕРМИНАЛ ─────────────────────────────────────────

def print_cli_report(report: DoctorReport, use_color: bool = True):
    GREEN = "\033[92m" if use_color else ""
    YELLOW = "\033[93m" if use_color else ""
    RED = "\033[91m" if use_color else ""
    BOLD = "\033[1m" if use_color else ""
    RESET = "\033[0m" if use_color else ""

    print(f"\n{BOLD}=============================================================={RESET}")
    print(f"{BOLD}SYSTEM DOCTOR: ПРЕВЕНТИВНАЯ ДИАГНОСТИКА СИСТЕМЫ{RESET}")
    print(f"{BOLD}=============================================================={RESET}\n")

    current_cat = None
    for c in report.checks:
        if c.category != current_cat:
            current_cat = c.category
            print(f"\n{BOLD}[{current_cat}]{RESET}")

        latency_str = f" ({c.latency_ms} ms)" if c.latency_ms is not None else ""
        if c.passed:
            status_badge = f"{GREEN}[PASS]{RESET}"
            print(f"  {status_badge} {c.name}{latency_str}")
            if c.detail:
                print(f"         {c.detail}")
        else:
            if c.severity == "CRITICAL":
                status_badge = f"{RED}[FAIL CRITICAL]{RESET}"
            elif c.severity == "WARNING":
                status_badge = f"{YELLOW}[WARN]{RESET}"
            else:
                status_badge = "[INFO]"

            print(f"  {status_badge} {c.name}{latency_str}")
            print(f"         {c.detail}")
            if c.recommendation:
                print(f"         {BOLD}Рекомендация:{RESET} {c.recommendation}")

    # Сводный итог
    score_color = GREEN if report.health_score >= 85 else (YELLOW if report.health_score >= 65 else RED)
    print(f"\n{BOLD}--------------------------------------------------------------{RESET}")
    print(f"{BOLD}ИТОГОВЫЙ ИНДЕКС ЗДОРОВЬЯ СИСТЕМЫ:{RESET} {score_color}{BOLD}{report.health_score}%{RESET}")
    print(f"   Всего проверок: {report.total_checks} | Успешно: {report.passed_checks} | "
          f"Критических ошибок: {report.failed_critical} | Предупреждений: {report.failed_warnings}")
    print(f"{BOLD}--------------------------------------------------------------{RESET}\n")


def main():
    use_json = "--json" in sys.argv
    strict_mode = "--strict" in sys.argv

    report = diagnose_system()

    if use_json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        print_cli_report(report)

    if strict_mode and report.failed_critical > 0:
        sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    main()
