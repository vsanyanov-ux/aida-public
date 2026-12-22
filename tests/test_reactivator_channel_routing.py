import pytest
from unittest.mock import patch, MagicMock
from services.campaign_manager import resolve_campaign_channel, _run_campaign_thread
from core.tenant import get_tenant_primary_channel
from core.db.store import get_store


def test_reactivator_html_and_ui_neutral_labels():
    """Проверяет, что в HTML шаблоне reactivator.html нет привязки к конкретному мессенджеру в заголовке и кнопке."""
    with open("templates/crm/sections/reactivator.html", "r", encoding="utf-8") as f:
        html = f.read()

    assert "Пульт рассылки и реактивации" in html
    assert "Пульт WhatsApp" not in html
    assert "Пульт MAX" not in html

    assert "Запустить рассылку" in html
    assert "Запустить в WA" not in html
    assert "Запустить в MAX" not in html


def test_core_js_apply_channel_labels_neutral():
    """Проверяет, что core.js выставляет нейтральный заголовок и кнопку 'Запустить рассылку'."""
    with open("static/js/crm/core.js", "r", encoding="utf-8") as f:
        js = f.read()

    assert "Пульт рассылки и реактивации" in js
    assert "Запустить рассылку" in js
    assert "Запустить в WA" not in js
    assert "Запустить в MAX" not in js


def test_resolve_campaign_channel_defaults():
    """По умолчанию для gladkaya -> whatsapp, для test -> max_personal."""
    with (
        patch("services.max_personal_service.get_max_bridge_status", return_value={"authenticated": False, "status": "DISCONNECTED"}),
        patch("services.whatsapp_service.get_whatsapp_bridge_status", return_value={"authenticated": False, "status": "DISCONNECTED"}),
    ):
        ch_gladkaya = resolve_campaign_channel("gladkaya")
        assert ch_gladkaya == "whatsapp"

        ch_test = resolve_campaign_channel("test")
        assert ch_test == "max_personal"


def test_resolve_campaign_channel_when_max_connected():
    """Если в личном кабинете подключен MAX (authenticated=True), рассылка идет в MAX."""
    with (
        patch("services.max_personal_service.get_max_bridge_status", return_value={"authenticated": True, "status": "READY"}),
        patch("services.whatsapp_service.get_whatsapp_bridge_status", return_value={"authenticated": False, "status": "DISCONNECTED"}),
    ):
        ch = resolve_campaign_channel("gladkaya")
        assert ch == "max_personal"


def test_resolve_campaign_channel_when_whatsapp_connected():
    """Если в личном кабинете подключен WhatsApp (authenticated=True), рассылка идет в WhatsApp."""
    with (
        patch("services.max_personal_service.get_max_bridge_status", return_value={"authenticated": False, "status": "DISCONNECTED"}),
        patch("services.whatsapp_service.get_whatsapp_bridge_status", return_value={"authenticated": True, "status": "READY"}),
    ):
        ch = resolve_campaign_channel("test")
        assert ch == "whatsapp"


def test_resolve_campaign_channel_explicit_override():
    """Явно указанный в запросе/ЛК канал имеет приоритет."""
    ch = resolve_campaign_channel("gladkaya", requested_channel="max_personal")
    assert ch == "max_personal"

    ch = resolve_campaign_channel("test", requested_channel="whatsapp")
    assert ch == "whatsapp"


def test_campaign_thread_dispatches_to_connected_messenger():
    """Проверяет отправку именно в тот мессенджер, который подключен в кабинете."""
    mock_clients = [{"name": "Анна", "phone": "79001112233"}]

    # 1. Подключен MAX -> отправка идет в MAX Personal
    with (
        patch("services.campaign_manager.load_salon_clients", return_value=mock_clients),
        patch("services.max_personal_service.get_max_bridge_status", return_value={"authenticated": True, "status": "READY"}),
        patch("services.whatsapp_service.get_whatsapp_bridge_status", return_value={"authenticated": False, "status": "DISCONNECTED"}),
        patch("services.max_personal_service.send_max_personal_message", return_value={"status": "sent"}) as mock_max_send,
        patch("services.whatsapp_service.send_whatsapp_message") as mock_wa_send,
        patch("services.campaign_manager.time.sleep"),
    ):
        _run_campaign_thread(
            prompt="Тест",
            delay_sec=0.0,
            limit=1,
            business_type="gladkaya",
            raw_mode=True
        )
        assert mock_max_send.call_count == 1
        mock_wa_send.assert_not_called()

    # 2. Подключен WhatsApp -> отправка идет в WhatsApp
    with (
        patch("services.campaign_manager.load_salon_clients", return_value=mock_clients),
        patch("services.max_personal_service.get_max_bridge_status", return_value={"authenticated": False, "status": "DISCONNECTED"}),
        patch("services.whatsapp_service.get_whatsapp_bridge_status", return_value={"authenticated": True, "status": "READY"}),
        patch("services.max_personal_service.send_max_personal_message") as mock_max_send,
        patch("services.whatsapp_service.send_whatsapp_message", return_value={"status": "sent"}) as mock_wa_send,
        patch("services.campaign_manager.time.sleep"),
    ):
        _run_campaign_thread(
            prompt="Тест",
            delay_sec=0.0,
            limit=1,
            business_type="test",
            raw_mode=True
        )
        assert mock_wa_send.call_count == 1
        mock_max_send.assert_not_called()


def test_tenant_primary_channel_setting_in_db():
    """Проверяет, что get_tenant_primary_channel учитывает сохраненную настройку в БД."""
    store = get_store("test")
    orig_val = store.get_setting("primary_channel")
    try:
        store.set_setting("primary_channel", "whatsapp")
        assert get_tenant_primary_channel("test") == "whatsapp"

        store.set_setting("primary_channel", "max_personal")
        assert get_tenant_primary_channel("test") == "max_personal"
    finally:
        if orig_val is not None:
            store.set_setting("primary_channel", orig_val)
        else:
            with store.db.connect() as conn:
                conn.execute("DELETE FROM system_settings WHERE setting_key = 'primary_channel'")
                conn.commit()
