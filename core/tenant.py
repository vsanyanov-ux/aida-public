# -*- coding: utf-8 -*-
"""
core/tenant.py — Единый модуль управления мультитенантностью и контекстом бизнеса (ADK Bounded Contexts).

Определяет:
- Загрузку универсального реестра кабинетов (`config/tenants.yaml` + `tenants/registry.yaml`)
- Нормализацию и определение типа бизнеса для произвольного числа изолированных ЛК
- Жёсткое принуждение тенанта по подписанной сессии (`enforce_user_business_type` / `enforce_target_store`)
- Конфигурацию UI (разрешённые вкладки, название, основной канал: whatsapp / max_personal / maxbot)
"""

import logging
import os
from pathlib import Path
from typing import Any, Dict, Optional

import yaml

logger = logging.getLogger("ai_admin")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BASE_TENANTS_PATH = PROJECT_ROOT / "config" / "tenants.yaml"
RUNTIME_TENANTS_PATH = PROJECT_ROOT / "tenants" / "registry.yaml"

DEFAULT_TENANT = "gladkaya"
SUPPORTED_TENANTS = ("gladkaya", "test")
STRICTLY_ISOLATED_TENANTS = ("test",)


class InvalidTenantError(ValueError):
    """Исключение при передаче неизвестного или неразрешённого business_type."""
    pass

_TENANTS_CACHE: Optional[Dict[str, Dict[str, Any]]] = None
_TENANTS_CACHE_MTIME: tuple = (-1.0, -1.0)

_DEFAULT_ALLOWED_TABS = [
    "bookings",
    "catalog",
    "clients",
    "reactivator",
    "telephony",
    "kb",
    "analytics",
    "quality",
    "models",
]
_COMPACT_ALLOWED_TABS = ["bookings", "clients", "reactivator", "kb"]

_BUILTIN_FALLBACK_TENANTS: Dict[str, Dict[str, Any]] = {
    "gladkaya": {
        "display_name": "AIDA • RSI Platform",
        "subtitle": "ИИ-экосистема бьюти-бизнеса",
        "db_file": "gladkaya.db",
        "cabinet_address": "пр. Строителей, 8",
        "primary_channel": "whatsapp",
        "strict_telegram_isolation": False,
        "ui_profile": "full",
        "allowed_tabs": list(_DEFAULT_ALLOWED_TABS),
        "default_tab": "bookings",
        "clients_label": "База клиентов 360°",
        "show_telegram_settings": False,
        "show_maxbot_settings": True,
        "show_max_personal_settings": True,
        "show_whatsapp": True,
        "aliases": ["cosmetology", "salon", "default"],
        "usernames": ["gladkaya"],
    },
    "test": {
        "display_name": "MAX • Тест-кабинет",
        "subtitle": "Репетиция: Косметолог Александра",
        "db_file": "test.db",
        "cabinet_address": "Кабинет косметолога (Александра)",
        "primary_channel": "max_personal",
        "strict_telegram_isolation": True,
        "ui_profile": "compact",
        "allowed_tabs": list(_COMPACT_ALLOWED_TABS),
        "default_tab": "bookings",
        "clients_label": "База клиентов",
        "show_telegram_settings": True,
        "show_maxbot_settings": True,
        "show_max_personal_settings": True,
        "show_whatsapp": False,
        "aliases": ["test_max", "alexandra_rehearsal"],
        "usernames": ["test"],
    },
}


def _file_mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime if path.exists() else -1.0
    except OSError:
        return -1.0


def _read_yaml_tenants(path: Path) -> Dict[str, Dict[str, Any]]:
    if not path.exists():
        return {}
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if isinstance(raw, dict):
            data = raw.get("tenants", raw)
            if isinstance(data, dict):
                return {
                    str(k).lower().strip(): dict(v)
                    for k, v in data.items()
                    if isinstance(v, dict)
                }
    except Exception as e:
        logger.warning(f"[TenantRegistry] Failed to load {path}: {e}")
    return {}


def _normalize_tenant_entry(slug: str, raw: Dict[str, Any]) -> Dict[str, Any]:
    clean_slug = slug.lower().strip()
    entry = dict(raw)
    entry["slug"] = clean_slug
    entry.setdefault("display_name", clean_slug)
    entry.setdefault("subtitle", "Изолированный личный кабинет")
    entry.setdefault(
        "db_file",
        f"{clean_slug}.db" if clean_slug in ("gladkaya", "test") else f"tenants/{clean_slug}.db",
    )
    entry["primary_channel"] = str(entry.get("primary_channel") or "whatsapp").lower().strip()
    entry["strict_telegram_isolation"] = bool(entry.get("strict_telegram_isolation", clean_slug not in ("gladkaya",)))
    entry.setdefault("ui_profile", "compact" if entry["primary_channel"] != "whatsapp" else "full")
    allowed_tabs = list(entry.get("allowed_tabs") or _COMPACT_ALLOWED_TABS)
    entry["allowed_tabs"] = allowed_tabs
    default_tab = str(entry.get("default_tab") or (allowed_tabs[0] if allowed_tabs else "bookings"))
    if default_tab not in allowed_tabs and allowed_tabs:
        default_tab = allowed_tabs[0]
    entry["default_tab"] = default_tab
    entry.setdefault("clients_label", "База клиентов" if entry["ui_profile"] == "compact" else "База клиентов 360°")
    entry["show_telegram_settings"] = bool(entry.get("show_telegram_settings", entry["strict_telegram_isolation"]))
    entry["show_maxbot_settings"] = bool(entry.get("show_maxbot_settings", True))
    entry["show_max_personal_settings"] = bool(
        entry.get("show_max_personal_settings", True)
    )
    entry["show_whatsapp"] = bool(entry.get("show_whatsapp", entry["primary_channel"] == "whatsapp"))
    raw_positions = entry.get("positions")
    if raw_positions and isinstance(raw_positions, list):
        entry["positions"] = [str(p).lower().strip() for p in raw_positions if str(p).strip()]
    else:
        entry["positions"] = ["receptionist", "care_manager", "secretary"]
    entry.setdefault(
        "specialist_name",
        "Татьяна" if clean_slug == "gladkaya" else ("Александра" if clean_slug == "test" else ""),
    )
    entry.setdefault(
        "cabinet_address",
        "пр. Строителей, 8" if clean_slug == "gladkaya" else ""
    )
    entry["aliases"] = [str(a).lower().strip() for a in (entry.get("aliases") or []) if str(a).strip()]
    entry["usernames"] = [str(u).lower().strip() for u in (entry.get("usernames") or []) if str(u).strip()]
    entry["requires_booking_time"] = bool(entry.get("requires_booking_time", True))
    return entry


def get_all_tenants(force_reload: bool = False) -> Dict[str, Dict[str, Any]]:
    """Возвращает объединённый реестр тенантов из `config/tenants.yaml` и `tenants/registry.yaml`."""
    global _TENANTS_CACHE, _TENANTS_CACHE_MTIME
    mtimes = (_file_mtime(BASE_TENANTS_PATH), _file_mtime(RUNTIME_TENANTS_PATH))
    if not force_reload and _TENANTS_CACHE is not None and mtimes == _TENANTS_CACHE_MTIME:
        return _TENANTS_CACHE

    merged: Dict[str, Dict[str, Any]] = {
        k: dict(v) for k, v in _BUILTIN_FALLBACK_TENANTS.items()
    }
    for source_path in (BASE_TENANTS_PATH, RUNTIME_TENANTS_PATH):
        for slug, data in _read_yaml_tenants(source_path).items():
            existing = merged.get(slug, {})
            combined = dict(existing)
            combined.update(data)
            merged[slug] = combined

    _TENANTS_CACHE = {
        slug: _normalize_tenant_entry(slug, cfg)
        for slug, cfg in merged.items()
    }
    _TENANTS_CACHE_MTIME = mtimes
    return _TENANTS_CACHE


def invalidate_tenant_cache() -> None:
    global _TENANTS_CACHE, _TENANTS_CACHE_MTIME
    _TENANTS_CACHE = None
    _TENANTS_CACHE_MTIME = (-1.0, -1.0)


def resolve_tenant_from_username(username: Optional[str]) -> Optional[str]:
    """Определяет slug тенанта по логину пользователя с учётом реестра и легаси-эвристик."""
    u_lower = (username or "").lower().strip()
    if not u_lower:
        return None

    tenants = get_all_tenants()
    for slug, cfg in tenants.items():
        if u_lower == slug or u_lower in cfg.get("usernames", []):
            return slug

    if u_lower == "test" or u_lower.startswith("test_") or "alexandra" in u_lower:
        return "test"
    if "gladkaya" in u_lower:
        return "gladkaya"
    return None


def resolve_business_type(
    current_user: Optional[Dict[str, Any]] = None,
    business_type: Optional[str] = None,
) -> str:
    """
    Определяет изолированный бизнес-контекст:
    1. Явный business_type (если не 'salon'/'default'/''/'all')
    2. Данные авторизованного пользователя (user.business_type, username, user_id)
    3. DEFAULT_TENANT ('gladkaya')
    """
    tenants = get_all_tenants()

    if business_type and str(business_type).lower().strip() not in ("salon", "default", "", "all"):
        b_lower = str(business_type).lower().strip()
        if b_lower.endswith(".db") or "/" in b_lower or "\\" in b_lower or ".." in b_lower:
            raise InvalidTenantError(f"Недопустимый формат business_type: '{business_type}'")
        if b_lower in ("test", "test_max", "alexandra_rehearsal"):
            return "test"
        if b_lower in ("gladkaya", "cosmetology"):
            return "gladkaya"
        for slug, cfg in tenants.items():
            if b_lower == slug or b_lower in cfg.get("aliases", []):
                return slug
        raise InvalidTenantError(f"Неизвестный или неразрешённый business_type: '{business_type}'")

    if current_user:
        b_type = current_user.get("business_type")
        if b_type and str(b_type).lower().strip() not in ("", "default", "all", "salon"):
            return resolve_business_type(None, str(b_type))

        username = (current_user.get("username") or "").lower().strip()
        user_id = current_user.get("user_id") if current_user.get("user_id") is not None else current_user.get("id")

        matched = resolve_tenant_from_username(username)
        if matched:
            return matched

        if user_id == 1:
            return "gladkaya"

    return DEFAULT_TENANT


def is_admin_user(current_user: Optional[Dict[str, Any]]) -> bool:
    if not current_user:
        return False
    role = str(current_user.get("role") or "master").lower().strip()
    return role in ("admin", "superadmin")


def enforce_user_business_type(
    current_user: Optional[Dict[str, Any]],
    requested_business_type: Optional[str] = None,
) -> str:
    """
    Жёстко изолирует CRM-пользователей (role != 'admin'/'superadmin'):
    даже если клиент передал чужой ?business_type=..., обычный пользователь
    всегда привязывается только к своему кабинету из подписанной сессии.
    """
    if current_user and not is_admin_user(current_user):
        return resolve_business_type(current_user=current_user, business_type=None)
    return resolve_business_type(current_user=current_user, business_type=requested_business_type)


def get_tenant_config(business_type: Optional[str] = None) -> Dict[str, Any]:
    b_type = resolve_business_type(business_type=business_type)
    tenants = get_all_tenants()
    if b_type in tenants:
        return dict(tenants[b_type])
    return _normalize_tenant_entry(b_type, {})


def get_tenant_positions(business_type: Optional[str] = None) -> list:
    """Возвращает список активных должностей Аиды для данного тенанта."""
    cfg = get_tenant_config(business_type)
    return list(cfg.get("positions") or ["receptionist", "care_manager", "secretary"])


def is_position_enabled(position: str, business_type: Optional[str] = None) -> bool:
    """Проверяет, включена ли конкретная должность для данного тенанта."""
    active_positions = get_tenant_positions(business_type)
    return str(position).lower().strip() in active_positions


def is_tenant_whatsapp_enabled(business_type: Optional[str] = None) -> bool:
    """Проверяет, включен ли WhatsApp для указанного тенанта (БД setting 'whatsapp_enabled' -> config 'show_whatsapp' -> primary_channel == 'whatsapp')."""
    b_slug = resolve_business_type(business_type=business_type)
    try:
        from core.db.store import get_store
        store = get_store(b_slug)
        db_val = store.get_setting("whatsapp_enabled")
        if db_val is not None:
            return str(db_val).strip().lower() not in ("0", "false", "no", "off")
    except Exception:
        pass
    cfg = get_tenant_config(b_slug)
    if "show_whatsapp" in cfg:
        return bool(cfg["show_whatsapp"])
    return cfg.get("primary_channel") == "whatsapp"


def get_tenant_ui_config(business_type: Optional[str] = None) -> Dict[str, Any]:
    cfg = get_tenant_config(business_type)
    return {
        "slug": cfg["slug"],
        "display_name": cfg["display_name"],
        "subtitle": cfg["subtitle"],
        "primary_channel": cfg["primary_channel"],
        "strict_telegram_isolation": cfg["strict_telegram_isolation"],
        "ui_profile": cfg["ui_profile"],
        "allowed_tabs": list(cfg["allowed_tabs"]),
        "default_tab": cfg["default_tab"],
        "clients_label": cfg["clients_label"],
        "show_telegram_settings": cfg["show_telegram_settings"],
        "show_maxbot_settings": bool(cfg.get("show_maxbot_settings", True)),
        "show_max_personal_settings": bool(cfg.get("show_max_personal_settings", True)),
        "show_whatsapp": is_tenant_whatsapp_enabled(cfg["slug"]),
        "specialist_name": str(cfg.get("specialist_name") or ""),
    }


def _resolve_sandboxed_test_db(rel_db_file: str) -> str:
    """
    Если установлен AI_ADMIN_TEST_DB_DIR (при запуске pytest / evals),
    прозрачно перенаправляет работу с БД в изолированную временную копию,
    чтобы тесты НИКОГДА не загрязняли и не затирали боевые файлы gladkaya.db / test.db.
    """
    sandbox_dir = os.getenv("AI_ADMIN_TEST_DB_DIR", "").strip()
    if not sandbox_dir:
        return rel_db_file
    if os.path.isabs(rel_db_file):
        return rel_db_file

    target_path = Path(sandbox_dir) / rel_db_file
    target_path.parent.mkdir(parents=True, exist_ok=True)
    if not target_path.exists():
        src_path = PROJECT_ROOT / rel_db_file
        if src_path.exists():
            import shutil
            import sqlite3
            try:
                # Безопасное горячее резервное копирование SQLite (с учётом возможных WAL-журналов)
                with sqlite3.connect(str(src_path)) as src_conn, sqlite3.connect(str(target_path)) as dst_conn:
                    src_conn.backup(dst_conn)
            except Exception:
                shutil.copy2(src_path, target_path)
    return str(target_path)


def get_tenant_db_path(business_type: Optional[str] = None) -> str:
    raw = (business_type or os.getenv("DEFAULT_BUSINESS_TYPE", DEFAULT_TENANT)).lower().strip()
    canon = resolve_business_type(business_type=raw)
    tenants = get_all_tenants()
    if canon in tenants:
        return _resolve_sandboxed_test_db(tenants[canon]["db_file"])
    return _resolve_sandboxed_test_db("gladkaya.db")


def is_strictly_isolated_tenant(business_type: Optional[str] = None) -> bool:
    """Возвращает True для тенантов со строгой изоляцией (без фолбека на общие токены/БД)."""
    b_lower = (business_type or "").lower().strip()
    if b_lower in STRICTLY_ISOLATED_TENANTS or b_lower in ("test_max", "alexandra_rehearsal"):
        return True
    tenants = get_all_tenants()
    try:
        canon = resolve_business_type(business_type=b_lower) if b_lower else ""
    except InvalidTenantError:
        return True
    if canon in tenants:
        return bool(tenants[canon].get("strict_telegram_isolation", False))
    return bool(b_lower and b_lower not in ("gladkaya", "test", "salon", "default"))


def get_tenant_primary_channel(business_type: Optional[str] = None) -> str:
    """Возвращает основной канал коммуникации тенанта ('whatsapp', 'max_personal' или 'maxbot')."""
    b_slug = resolve_business_type(business_type=business_type)
    try:
        from core.db.store import get_store
        store = get_store(b_slug)
        db_val = store.get_setting("primary_channel") or store.get_setting("active_channel")
        if db_val:
            val_clean = str(db_val).strip().lower()
            if val_clean in ("whatsapp", "max_personal", "maxbot", "max"):
                return "max_personal" if val_clean == "max" else val_clean
    except Exception:
        pass
    cfg = get_tenant_config(b_slug)
    return str(cfg.get("primary_channel") or "whatsapp").lower().strip()


def resolve_target_store(
    current_user: Optional[Dict[str, Any]] = None,
    business_type: Optional[str] = None,
):
    """Возвращает изолированный SQLiteStore для запроса."""
    from core.db.store import get_store

    b_type = resolve_business_type(current_user, business_type)
    return get_store(b_type)


def enforce_target_store(
    current_user: Optional[Dict[str, Any]] = None,
    requested_business_type: Optional[str] = None,
):
    """Возвращает изолированный SQLiteStore с жёстким запретом чтения чужого тенанта для не-админов."""
    from core.db.store import get_store

    b_type = enforce_user_business_type(current_user, requested_business_type)
    return get_store(b_type)


def get_tenant_cabinet_address(business_type: Optional[str] = None) -> str:
    """
    Возвращает физический адрес кабинета для активного тенанта.
    Для ИП Гладкая: 'пр. Строителей, 8'.
    Для остальных тенантов: их индивидуальный адрес из tenants.yaml / БД.
    """
    cfg = get_tenant_config(business_type)
    if cfg and cfg.get("cabinet_address"):
        return str(cfg["cabinet_address"]).strip()
    b_type = resolve_business_type(business_type=business_type)
    if b_type == "gladkaya":
        return "пр. Строителей, 8"
    return "Кабинет"


def get_tenant_specialist_name(business_type: Optional[str] = None) -> str:
    """Возвращает имя специалиста/мастера для активного тенанта (из конфига или БД)."""
    cfg = get_tenant_config(business_type)
    spec = str(cfg.get("specialist_name") or "").strip()
    if spec:
        return spec
    b_type = resolve_business_type(business_type=business_type)
    try:
        from core.db.store import get_store
        t_store = get_store(b_type)
        users = t_store.users.get_all_users()
        if users:
            full_name = str(users[0].get("full_name") or "").strip()
            if full_name:
                return full_name.split()[0]
    except Exception:
        pass
    if b_type == "gladkaya":
        return "Татьяна"
    return ""


def requires_booking_time_for_tenant(business_type: Optional[str] = None) -> bool:
    """Проверяет по реестру тенантов, обязательна ли дата/время при записи на услугу."""
    cfg = get_tenant_config(business_type)
    return bool(cfg.get("requires_booking_time", True))
