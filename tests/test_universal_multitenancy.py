# -*- coding: utf-8 -*-
"""
Universal multi-tenancy, zero cross-tenant visibility, multi-tenant max_bridge,
and seamless future migration (`max_personal` -> `maxbot`) verification suite.
"""

import importlib.util
import os
import shutil
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from main import app
from core.config import get_maxbot_token
from core.db.store import _STORES_CACHE, get_store
from core.tenant import (
    RUNTIME_TENANTS_PATH,
    enforce_user_business_type,
    get_tenant_primary_channel,
    get_tenant_ui_config,
    invalidate_tenant_cache,
)
from scripts.create_tenant import provision_tenant
from scripts.init_test_tenant import init_test_tenant


@pytest.fixture
def temp_dynamic_tenant():
    """Creates a real dynamic tenant in `tenants/` via provision_tenant and cleans all artifacts."""
    slug = "alexandra_tmp"
    had_registry = RUNTIME_TENANTS_PATH.exists()
    prev_registry = RUNTIME_TENANTS_PATH.read_text(encoding="utf-8") if had_registry else None

    info = provision_tenant(
        slug=slug,
        username="alexandra_tmp",
        password="alex_pass_2026",
        name="Косметолог Александра",
        subtitle="Личный кабинет косметолога",
        channel="max_personal",
        chat_id="504826449",
        profile="compact",
    )
    yield info

    if had_registry and prev_registry is not None:
        RUNTIME_TENANTS_PATH.write_text(prev_registry, encoding="utf-8")
    elif RUNTIME_TENANTS_PATH.exists():
        RUNTIME_TENANTS_PATH.unlink()

    invalidate_tenant_cache()
    db_rel = info["db_file"]
    _STORES_CACHE.pop(os.path.normpath(db_rel), None)

    for suffix in ("", "-wal", "-shm"):
        p = PROJECT_ROOT / f"{db_rel}{suffix}"
        if p.exists():
            try:
                p.unlink()
            except OSError:
                pass

    prompt_file = Path(info["prompt_file"])
    if prompt_file.exists():
        prompt_file.unlink()
    kb_dir = Path(info["kb_dir"])
    if kb_dir.exists():
        shutil.rmtree(kb_dir, ignore_errors=True)


def test_dynamic_tenant_provisioning_login_and_zero_cross_tenant_leakage(temp_dynamic_tenant):
    slug = temp_dynamic_tenant["slug"]
    client = TestClient(app)

    login_res = client.post(
        "/api/auth/login",
        json={"username": "alexandra_tmp", "password": "alex_pass_2026"},
    )
    assert login_res.status_code == 200, login_res.text
    user = login_res.json()["user"]
    assert user["business_type"] == slug
    assert user["ui_config"]["primary_channel"] == "max_personal"
    assert user["ui_config"]["allowed_tabs"] == ["bookings", "clients", "reactivator", "kb"]
    assert user["ui_config"]["clients_label"] == "База клиентов"
    assert user["ui_config"]["show_telegram_settings"] is True

    check_res = client.get("/api/auth/check")
    assert check_res.status_code == 200
    assert check_res.json()["user"]["business_type"] == slug
    assert check_res.json()["user"]["ui_config"]["slug"] == slug

    # Forged foreign ?business_type=gladkaya MUST be ignored for non-admin master
    assert client.get("/api/bookings?business_type=gladkaya").json() == []
    assert client.get("/api/clients?business_type=gladkaya").json() == []

    # Foreign WhatsApp status & reset MUST return DISABLED without calling Gladkaya bridge
    with patch("api.whatsapp.reset_whatsapp_bridge_session") as mock_wa_reset:
        wa_st = client.get("/api/whatsapp/status?business_type=gladkaya")
        assert wa_st.status_code == 200
        assert wa_st.json()["status"] == "DISABLED"
        assert wa_st.json()["phone"] is None

        wa_rst = client.post("/api/whatsapp/reset-session", json={"business_type": "gladkaya"})
        assert wa_rst.status_code == 200
        assert wa_rst.json()["status"] == "DISABLED"
        mock_wa_reset.assert_not_called()

    # KB files/prompts are locked strictly to dynamic tenant
    kb_files = client.get("/api/kb/files?business_type=gladkaya").json()
    assert all(f["filename"] != "gladkaya.md" for f in kb_files)
    assert any(f["filename"] == f"{slug}.md" for f in kb_files)

    forbidden_prompt = client.get("/api/kb/file?filename=gladkaya.md&is_prompt=true&business_type=gladkaya")
    assert forbidden_prompt.status_code == 403

    forbidden_trav = client.get("/api/kb/file?filename=../gladkaya.md&is_prompt=true")
    assert forbidden_trav.status_code == 403


def test_crm_ui_has_no_cross_tenant_whatsapp_switcher():
    init_test_tenant()
    client = TestClient(app)
    crm_html = client.get("/crm").text
    assert "crmModalTenantGladkayaBtn" not in crm_html
    assert "crmModalTenantFormaBtn" not in crm_html
    assert "switchCrmModalTenant" not in crm_html
    assert "maxbot-pill" in crm_html
    assert "tenantMaxBotModal" in crm_html

    wa_modal_js = (PROJECT_ROOT / "static" / "js" / "crm" / "whatsapp_modal.js").read_text(encoding="utf-8")
    assert "switchCrmModalTenant" not in wa_modal_js
    assert "gladkaya.db" not in wa_modal_js
    assert "forma.db" not in wa_modal_js


def test_admin_can_switch_while_master_is_pinned():
    master_user = {"user_id": 1, "username": "gladkaya", "role": "master", "business_type": "gladkaya"}
    admin_user = {"user_id": 1, "username": "gladkaya", "role": "admin", "business_type": "gladkaya"}

    assert enforce_user_business_type(master_user, "test") == "gladkaya"
    assert enforce_user_business_type(admin_user, "test") == "test"


def test_multitenant_max_bridge_server(tmp_path):
    bridge_path = PROJECT_ROOT / "max_bridge" / "server.py"
    spec = importlib.util.spec_from_file_location("max_bridge_server_testmod", str(bridge_path))
    bridge_mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(bridge_mod)

    tmp_manager = bridge_mod.TenantBridgeManager(tmp_path)
    orig_manager = bridge_mod.manager
    bridge_mod.manager = tmp_manager
    try:
        b_client = TestClient(bridge_mod.app)
        st_test = b_client.get("/tenants/test/status")
        st_alex = b_client.get("/tenants/alexandra_demo/status")
        assert st_test.status_code == 200
        assert st_alex.status_code == 200
        assert st_test.json()["tenant"] == "test"
        assert st_alex.json()["tenant"] == "alexandra_demo"

        bad_tenant = b_client.get("/tenants/../../etc/status")
        assert bad_tenant.status_code in (400, 404)

        health = b_client.get("/health")
        assert health.status_code == 200
        assert health.json()["multi_tenant"] is True
        assert set(health.json()["tenants"].keys()) == {"test", "alexandra_demo"}
    finally:
        bridge_mod.manager = orig_manager


def test_future_maxbot_upgrade_isolation(monkeypatch):
    init_test_tenant()
    t_store = get_store("test")
    prev_mb_token = t_store.get_setting("maxbot_token", "")
    prev_mb_name = t_store.get_setting("maxbot_bot_name", "")
    try:
        t_store.set_setting("maxbot_token", "")
        monkeypatch.setenv("MAXBOT_TOKEN", "GLOBAL_SHARED_MAXBOT_TOKEN")
        monkeypatch.setenv("MAXBOT_TOKEN_TEST", "")

        # Strict isolation prevents falling back to global MAXBOT_TOKEN
        assert get_maxbot_token("test") == ""

        client = TestClient(app)
        login_res = client.post("/api/auth/login", json={"username": "test", "password": "test2026"})
        assert login_res.status_code == 200

        save_res = client.post(
            "/api/maxbot/tenant-config",
            json={"bot_token": "MB_TEST_ISOLATED_123456", "bot_name": "alexandra_max_bot"},
        )
        assert save_res.status_code == 200
        data = save_res.json()
        assert data["configured"] is True
        assert data["source"] == "db"
        assert data["bot_name"] == "alexandra_max_bot"
        assert data["webhook_url"].endswith("/api/maxbot/test/webhook")
        assert get_maxbot_token("test") == "MB_TEST_ISOLATED_123456"

        # Switching primary_channel to maxbot updates UI config cleanly with zero code rewrite
        from core import tenant as tenant_mod
        with patch.object(
            tenant_mod,
            "get_all_tenants",
            return_value={
                "test": {
                    **tenant_mod.get_tenant_config("test"),
                    "primary_channel": "maxbot",
                }
            },
        ):
            assert get_tenant_primary_channel("test") == "maxbot"
            assert get_tenant_ui_config("test")["primary_channel"] == "maxbot"
    finally:
        t_store.set_setting("maxbot_token", prev_mb_token or "")
        t_store.set_setting("maxbot_bot_name", prev_mb_name or "")


def test_provision_tenant_persists_address_and_whatsapp_bridge(monkeypatch):
    """provision_tenant с --address и --whatsapp-bridge-url прокидывает данные в реестр, профиль, рассылки и WhatsApp-мост."""
    from core.tenant import get_tenant_cabinet_address, get_tenant_config
    from services.reactivation.templates import _get_tenant_footer_parts
    from services.whatsapp_service import get_bridge_url

    slug = "elena_addr_tmp"
    had_registry = RUNTIME_TENANTS_PATH.exists()
    prev_registry = RUNTIME_TENANTS_PATH.read_text(encoding="utf-8") if had_registry else None
    info = None

    monkeypatch.delenv("WHATSAPP_BRIDGE_URL_ELENA_ADDR_TMP", raising=False)

    try:
        info = provision_tenant(
            slug=slug,
            username="elena_addr_tmp",
            password="elena_pass_2026",
            name="Студия Елены",
            subtitle="Эстетическая косметология",
            address="г. Ростов-на-Дону, ул. Пушкинская, 15",
            channel="whatsapp",
            whatsapp_bridge_url="http://wa-elena:3015/",
            profile="compact",
        )
        assert info["address"] == "г. Ростов-на-Дону, ул. Пушкинская, 15"
        assert info["whatsapp_bridge_url"] == "http://wa-elena:3015"

        cfg = get_tenant_config(slug)
        assert cfg["cabinet_address"] == "г. Ростов-на-Дону, ул. Пушкинская, 15"
        assert cfg["whatsapp_bridge_url"] == "http://wa-elena:3015"
        assert get_tenant_cabinet_address(slug) == "г. Ростов-на-Дону, ул. Пушкинская, 15"

        t_store = get_store(slug)
        user = t_store.get_user_by_username("elena_addr_tmp")
        assert user is not None
        assert user["salon_address"] == "г. Ростов-на-Дону, ул. Пушкинская, 15"

        _, contact_line, _ = _get_tenant_footer_parts(slug)
        assert "Студия Елены" in contact_line
        assert "ул. Пушкинская, 15" in contact_line

        assert get_bridge_url(slug) == "http://wa-elena:3015"
    finally:
        if had_registry and prev_registry is not None:
            RUNTIME_TENANTS_PATH.write_text(prev_registry, encoding="utf-8")
        elif RUNTIME_TENANTS_PATH.exists():
            RUNTIME_TENANTS_PATH.unlink()

        invalidate_tenant_cache()
        if info:
            db_rel = info["db_file"]
            _STORES_CACHE.pop(os.path.normpath(db_rel), None)
            for suffix in ("", "-wal", "-shm"):
                p = PROJECT_ROOT / f"{db_rel}{suffix}"
                if p.exists():
                    try:
                        p.unlink()
                    except OSError:
                        pass
            prompt_file = Path(info["prompt_file"])
            if prompt_file.exists():
                prompt_file.unlink()
            kb_dir = Path(info["kb_dir"])
            if kb_dir.exists():
                shutil.rmtree(kb_dir, ignore_errors=True)
