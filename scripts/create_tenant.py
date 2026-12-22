# -*- coding: utf-8 -*-
"""
scripts/create_tenant.py — Создание нового изолированного личного кабинета в 1 команду.

Пример:
  python scripts/create_tenant.py --slug alexandra --username alexandra --password "..." \
      --name "Кабинет Александры" --channel max_personal --chat-id 504826449
"""

import argparse
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, Optional

import yaml

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.config import APP_PUBLIC_URL
from core.db.repositories.regulations import DEFAULT_REGULATIONS_SEEDS
from core.db.store import get_store
from core.security import create_max_qr_token, hash_password
from core.tenant import RUNTIME_TENANTS_PATH, get_all_tenants, invalidate_tenant_cache

SLUG_RE = re.compile(r"^[a-z0-9_]{2,40}$")
COMPACT_TABS = ["bookings", "clients", "reactivator", "kb"]
FULL_TABS = ["bookings", "catalog", "clients", "reactivator", "telephony", "kb", "analytics", "quality", "models"]


def provision_tenant(
    slug: str,
    username: str,
    password: str,
    name: str,
    subtitle: str = "",
    channel: str = "max_personal",
    chat_id: str = "",
    profile: str = "compact",
    specialist_name: str = "",
    address: str = "",
    whatsapp_bridge_url: str = "",
    registry_path: Optional[Path] = None,
) -> Dict[str, Any]:
    clean_slug = (slug or "").strip().lower()
    if not SLUG_RE.match(clean_slug):
        raise ValueError(f"Некорректный slug '{slug}'. Разрешены латинские строчные буквы, цифры и '_' (2-40 символов).")
    if clean_slug in ("admin", "superadmin", "default", "salon", "all"):
        raise ValueError(f"Зарезервированный slug '{clean_slug}'.")

    clean_user = (username or "").strip()
    if not clean_user:
        raise ValueError("Логин (--username) обязателен.")
    if not password:
        raise ValueError("Пароль (--password) обязателен.")
    if channel not in ("max_personal", "maxbot", "whatsapp"):
        raise ValueError(f"Неподдерживаемый канал: {channel}")

    target_registry = Path(registry_path) if registry_path else RUNTIME_TENANTS_PATH
    target_registry.parent.mkdir(parents=True, exist_ok=True)

    invalidate_tenant_cache()
    existing_tenants = get_all_tenants(force_reload=True)
    for other_slug in existing_tenants:
        if other_slug == clean_slug:
            continue
        other_store = get_store(other_slug)
        if other_store.get_user_by_username(clean_user):
            raise ValueError(f"Логин '{clean_user}' уже занят в кабинете '{other_slug}'.")

    reg_data: Dict[str, Any] = {"tenants": {}}
    if target_registry.exists():
        loaded = yaml.safe_load(target_registry.read_text(encoding="utf-8")) or {}
        if isinstance(loaded, dict):
            reg_data = loaded
            if not isinstance(reg_data.get("tenants"), dict):
                reg_data["tenants"] = {}

    db_rel_path = f"tenants/{clean_slug}.db"
    if clean_slug in ("gladkaya", "forma", "it_school", "test"):
        db_rel_path = f"{clean_slug}.db"

    allowed_tabs = list(FULL_TABS if profile == "full" else COMPACT_TABS)
    clients_label = "База клиентов 360°" if profile == "full" else "База клиентов"
    sub_text = (subtitle or "").strip() or f"Личный кабинет ({name})"
    clean_address = (address or "").strip()
    clean_wa_url = (whatsapp_bridge_url or "").strip().rstrip("/")

    tenant_entry: Dict[str, Any] = {
        "display_name": name,
        "subtitle": sub_text,
        "db_file": db_rel_path,
        "specialist_name": (specialist_name or "").strip(),
        "cabinet_address": clean_address,
        "primary_channel": channel,
        "strict_telegram_isolation": True,
        "ui_profile": profile,
        "allowed_tabs": allowed_tabs,
        "default_tab": "bookings",
        "clients_label": clients_label,
        "show_telegram_settings": True,
        "aliases": [],
        "usernames": [clean_user.lower()],
    }
    if clean_wa_url:
        tenant_entry["whatsapp_bridge_url"] = clean_wa_url

    reg_data["tenants"][clean_slug] = tenant_entry

    target_registry.write_text(
        yaml.safe_dump(reg_data, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    invalidate_tenant_cache()

    t_store = get_store(clean_slug)
    existing_user = t_store.get_user_by_username(clean_user)
    if existing_user:
        user_id = int(existing_user["id"])
    else:
        try:
            with t_store.db.connect() as conn:
                conn.execute("DELETE FROM users WHERE username = 'gladkaya'")
                conn.commit()
        except Exception:
            pass
        user_id = t_store.create_user(
            username=clean_user,
            password_hash=hash_password(password),
            full_name=name,
            phone="",
            salon_address=clean_address or sub_text,
            role="master",
        )

    if not t_store.regulations.list_regulations(clean_slug):
        for seed in DEFAULT_REGULATIONS_SEEDS:
            if seed.get("business_type") == "test":
                t_store.regulations.create_regulation(
                    business_type=clean_slug,
                    category=seed.get("category", "critical"),
                    title=seed["title"],
                    rule_text=seed["rule_text"],
                    severity=seed.get("severity", "warning"),
                    is_active=int(seed.get("is_active", 1)),
                )

    clean_chat_id = (chat_id or "").strip()
    if clean_chat_id:
        t_store.set_setting("telegram_admin_chat_ids", clean_chat_id)

    if not (t_store.get_setting("reactivation_only_mode", "") or "").strip():
        t_store.set_setting("reactivation_only_mode", "1")

    prompt_path = PROJECT_ROOT / "prompts" / f"{clean_slug}.md"
    if not prompt_path.exists():
        template_prompt = PROJECT_ROOT / "prompts" / "test.md"
        if template_prompt.exists():
            prompt_content = template_prompt.read_text(encoding="utf-8")
        else:
            prompt_content = f"# Роль: Виртуальный ассистент ({name})\n\nТы вежливый и компетентный администратор.\n"
        prompt_path.parent.mkdir(parents=True, exist_ok=True)
        prompt_path.write_text(prompt_content, encoding="utf-8")

    kb_dir = PROJECT_ROOT / "knowledge_base" / clean_slug
    kb_dir.mkdir(parents=True, exist_ok=True)
    kb_file = kb_dir / "01_services_template.txt"
    if not kb_file.exists():
        template_kb = PROJECT_ROOT / "knowledge_base" / "test" / "01_cosmetologist_template.txt"
        if template_kb.exists():
            kb_file.write_text(template_kb.read_text(encoding="utf-8"), encoding="utf-8")
        else:
            kb_file.write_text(f"# Услуги и цены: {name}\n\nЗаполните актуальный прайс и правила подготовки.\n", encoding="utf-8")

    max_qr_url = ""
    if channel == "max_personal":
        max_qr_token = create_max_qr_token(clean_slug, ttl_seconds=7 * 86400)
        max_qr_url = f"{APP_PUBLIC_URL}/max/qr?tenant={clean_slug}&token={max_qr_token}"

    return {
        "slug": clean_slug,
        "username": clean_user,
        "user_id": user_id,
        "name": name,
        "address": clean_address,
        "channel": channel,
        "whatsapp_bridge_url": clean_wa_url,
        "db_file": db_rel_path,
        "telegram_chat_id": clean_chat_id,
        "prompt_file": str(prompt_path),
        "kb_dir": str(kb_dir),
        "max_qr_url": max_qr_url,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Создать новый изолированный личный кабинет AIDA.")
    parser.add_argument("--slug", required=True, help="Уникальный slug кабинета (лат. буквы/цифры/_, напр. alexandra)")
    parser.add_argument("--username", required=True, help="Логин мастера для входа в /crm")
    parser.add_argument("--password", required=True, help="Пароль мастера")
    parser.add_argument("--name", required=True, help="Отображаемое название кабинета")
    parser.add_argument("--subtitle", default="", help="Подзаголовок кабинета в шапке")
    parser.add_argument("--address", default="", help="Физический адрес кабинета/салона (для напоминаний и рассылок)")
    parser.add_argument("--channel", default="max_personal", choices=["max_personal", "maxbot", "whatsapp"], help="Основной мессенджер")
    parser.add_argument("--whatsapp-bridge-url", default="", help="URL выделенного WhatsApp Bridge (если channel=whatsapp)")
    parser.add_argument("--chat-id", default="", help="Отдельный Telegram chat_id мастера для уведомлений")
    parser.add_argument("--profile", default="compact", choices=["compact", "full"], help="Набор вкладок меню")
    parser.add_argument("--specialist", default="", help="Имя мастера/специалиста (для хэндовера)")
    args = parser.parse_args()

    res = provision_tenant(
        slug=args.slug,
        username=args.username,
        password=args.password,
        name=args.name,
        subtitle=args.subtitle,
        channel=args.channel,
        chat_id=args.chat_id,
        profile=args.profile,
        specialist_name=args.specialist,
        address=args.address,
        whatsapp_bridge_url=args.whatsapp_bridge_url,
    )
    print(
        f"[create_tenant] Создан кабинет '{res['slug']}' (user='{res['username']}', id={res['user_id']}, "
        f"channel={res['channel']}, db={res['db_file']})"
    )
    if res.get("max_qr_url"):
        print(f"[create_tenant] Подписанная ссылка MAX QR (7 дней): {res['max_qr_url']}")


if __name__ == "__main__":
    main()
