# -*- coding: utf-8 -*-
import os
import pytest

from core.pii_guard import PIIMaskingContext, is_pii_masking_enabled, redact_pii
import metrics
import llm


def test_pii_masking_and_unmasking_roundtrip():
    ctx = PIIMaskingContext(enabled=True, client_name="Мария Иванова")
    raw_messages = [
        {
            "role": "system",
            "content": (
                "Вы ассистент Татьяны Гладкой. Запись к Татьяне стоит 3500 руб. в 14:00.\n"
                "Имя контакта: Мария Иванова\nТелефон: +7 (900) 131-29-82\nПочта: maria@example.com"
            ),
        },
        {
            "role": "user",
            "content": "Здравствуйте! Меня зовут Мария Иванова, мой номер 89001312982, запишите на чистку.",
        },
    ]

    masked = ctx.mask_messages(raw_messages)
    sys_masked = masked[0]["content"]
    usr_masked = masked[1]["content"]

    assert "+7 (900) 131-29-82" not in sys_masked
    assert "89001312982" not in usr_masked
    assert "Мария" not in sys_masked
    assert "Мария" not in usr_masked
    assert "maria@example.com" not in sys_masked

    # Имя мастера, цена и время не затронуты
    assert "Татьяны Гладкой" in sys_masked
    assert "3500" in sys_masked
    assert "14:00" in sys_masked
    assert "[CLIENT_NAME]" in sys_masked
    assert "[PHONE_1]" in sys_masked
    assert "[EMAIL_1]" in sys_masked

    # Модель отвечает с плейсхолдерами (включая ORDER_JSON)
    model_reply = (
        "Отлично, [CLIENT_NAME]! Записала вас на чистку.\n\n"
        '[ORDER_JSON]\n{"client_name": "[CLIENT_NAME]", "phone": "[PHONE_1]", "service": "Чистка лица"}\n[/ORDER_JSON]'
    )
    restored = ctx.unmask_text(model_reply)
    assert "Мария Иванова" in restored
    assert "+7 (900) 131-29-82" in restored
    assert "[CLIENT_NAME]" not in restored
    assert "[PHONE_1]" not in restored


def test_redact_pii_for_telemetry():
    sample = "Имя контакта: Иван Петров, Телефон: +79991112233, email: ivan@mail.ru, Дата рождения: 12.05.1995"
    redacted = redact_pii(sample)
    assert "Иван Петров" not in redacted
    assert "+79991112233" not in redacted
    assert "ivan@mail.ru" not in redacted
    assert "12.05.1995" not in redacted
    assert "[REDACTED_PHONE]" in redacted
    assert "[REDACTED_EMAIL]" in redacted
    assert "[REDACTED_NAME]" in redacted
    assert "[REDACTED_DATE]" in redacted


def test_provider_masking_policy(monkeypatch):
    monkeypatch.setenv("PII_MASKING_ENABLED", "auto")
    assert is_pii_masking_enabled("deepseek") is True
    assert is_pii_masking_enabled("qwen") is True
    assert is_pii_masking_enabled("yandex") is False
    assert is_pii_masking_enabled("mock") is False

    monkeypatch.setenv("PII_MASKING_ENABLED", "true")
    assert is_pii_masking_enabled("yandex") is True

    monkeypatch.setenv("PII_MASKING_ENABLED", "false")
    assert is_pii_masking_enabled("deepseek") is False


def test_phoenix_cloud_blocked_by_default(monkeypatch):
    monkeypatch.setenv("PHOENIX_BASE_URL", "https://app.phoenix.arize.com")
    monkeypatch.delenv("PHOENIX_ALLOW_CLOUD", raising=False)
    assert metrics.is_cloud_phoenix_url() is True
    assert metrics.is_phoenix_tracing_allowed() is False

    monkeypatch.setenv("PHOENIX_ALLOW_CLOUD", "true")
    assert metrics.is_phoenix_tracing_allowed() is True

    monkeypatch.setenv("PHOENIX_BASE_URL", "http://localhost:6006")
    monkeypatch.setenv("PHOENIX_ALLOW_CLOUD", "false")
    assert metrics.is_cloud_phoenix_url() is False
    assert metrics.is_phoenix_tracing_allowed() is True


def test_call_deepseek_masks_outbound_payload(monkeypatch):
    monkeypatch.setenv("PII_MASKING_ENABLED", "auto")
    captured_payloads = []

    def fake_send(url, headers, payload):
        captured_payloads.append(payload)
        import re
        user_content = payload["messages"][-1]["content"]
        phone_tokens = re.findall(r"\[PHONE_\d+\]", user_content)
        phone_tok = phone_tokens[0] if phone_tokens else "[PHONE_1]"
        return True, f"Привет, [CLIENT_NAME]! Ваш номер {phone_tok} подтверждён.", 10, 12

    monkeypatch.setattr(llm, "_send_deepseek_http_request", fake_send)

    res = llm.call_deepseek(
        api_key="test-key",
        history=[{"role": "user", "text": "Меня зовут Елена, мой телефон +79185554433"}],
        business_type="gladkaya",
        additional_context="Имя контакта: Елена, Телефон: +79185554433",
    )

    assert len(captured_payloads) == 1
    sent_str = str(captured_payloads[0])
    assert "+79185554433" not in sent_str
    assert "Елена" not in sent_str
    assert "[CLIENT_NAME]" in sent_str
    assert "[PHONE_" in sent_str

    assert "Елена" in str(res)
    assert "+79185554433" in str(res)


def test_masked_phone_confirmation_fixes_appended_asterisks():
    from core.phone_utils import format_masked_phone, sanitize_masked_phones_in_text
    from core.formatting import markdown_to_html, markdown_to_whatsapp, strip_all_formatting

    assert format_masked_phone("79001312982") == "+7 (•••) •••-29-82"
    assert format_masked_phone("+7 (900) 131-29-82") == "+7 (•••) •••-29-82"
    assert format_masked_phone("89001312982") == "+7 (•••) •••-29-82"

    # Регрессия: бот дописывал +7**** перед [PHONE_1], раскрывая весь номер (+7****79001312982),
    # либо дублировал -29-82-29-82, либо звёздочки съедались Markdown-парсером MAX
    ctx = PIIMaskingContext(enabled=True, client_name="Анна", extra_phones=["79001312982"])
    ctx.mask_text("Данные клиента: Имя: Анна, Телефон: +7 (900) 131-29-82")

    bad_replies = [
        "Для подтверждения записи, пожалуйста, подтвердите ваш номер телефона: +7****[PHONE_1] — он у нас есть в базе, всё верно?",
        "Подтвердите номер: **+7****[PHONE_1]**",
        "Подтвердите номер: +7 (***) ***-[PHONE_1]",
        "Подтвердите номер: **+7 (***) ***-[PHONE_1]**",
        "Подтвердите номер: **+7 (***) ***-[PHONE_MASKED_1]**",
        "Подтвердите номер: +7 (900) ***-[PHONE_1]",
        "Подтвердите номер: ****[PHONE_1]",
        "Подтвердите номер: [PHONE_MASKED_1]",
        "Ваш номер в базе: **+7 (***) ***-XX-XX** (скрыт для безопасности).",
        "Ваш номер в базе: +7 (***) ***-**-**.",
    ]
    for reply in bad_replies:
        restored = ctx.unmask_text(reply)
        assert "+7 (•••) •••-29-82" in restored, f"Expected masked phone in: {restored}"
        assert "-29-82-29-82" not in restored, f"Duplicated suffix in: {restored}"
        assert "79001312982" not in restored, f"Full phone leaked in: {restored}"
        assert "XX-XX" not in restored, f"Literal XX-XX leaked in: {restored}"

    # Обычный жирный шрифт и [ORDER_JSON] продолжают восстанавливаться полностью
    normal_and_json = (
        "Записала вас, номер **[PHONE_1]** сохранён.\n"
        '[ORDER_JSON]\n{"client_name": "[CLIENT_NAME]", "phone": "[PHONE_1]", "service": "Пилинг"}\n[/ORDER_JSON]'
    )
    restored_ok = ctx.unmask_text(normal_and_json)
    assert "**79001312982**" in restored_ok
    assert '"phone": "79001312982"' in restored_ok

    # Прямая санация текста (даже без PII masking) исправляет +7****79001312982, но не ломает **+79001312982**
    assert sanitize_masked_phones_in_text("Номер: +7****79001312982 — верно?") == "Номер: +7 (•••) •••-29-82 — верно?"
    assert sanitize_masked_phones_in_text("Номер: **+7****79001312982**") == "Номер: **+7 (•••) •••-29-82**"
    assert sanitize_masked_phones_in_text("Номер: **+79001312982**") == "Номер: **+79001312982**"
    assert llm.clean_response_text("Подтвердите: +7****79001312982") == "Подтвердите: +7 (•••) •••-29-82"

    # Омниканальное форматирование не ломает маску (ни •••, ни ***) на теги <b>/<i>
    assert markdown_to_html("**+7 (•••) •••-29-82**") == "<b>+7 (•••) •••-29-82</b>"
    assert markdown_to_whatsapp("**+7 (•••) •••-29-82**") == "*+7 (•••) •••-29-82*"
    assert strip_all_formatting("**+7 (•••) •••-29-82**") == "+7 (•••) •••-29-82"
    assert markdown_to_html("**+7 (***) ***-29-82**") == "<b>+7 (***) ***-29-82</b>"
    assert markdown_to_html("+7 (***) ***-29-82") == "+7 (***) ***-29-82"
    assert markdown_to_whatsapp("**+7 (***) ***-29-82**") == "*+7 (***) ***-29-82*"
    assert strip_all_formatting("**+7 (***) ***-29-82**") == "+7 (***) ***-29-82"
    assert markdown_to_html("**+7 (***) ***-XX-XX**") == "<b>+7 (***) ***-XX-XX</b>"


def test_call_deepseek_handles_masked_phone_confirmation(monkeypatch):
    monkeypatch.setenv("PII_MASKING_ENABLED", "auto")
    captured_payloads = []

    def fake_send(url, headers, payload):
        captured_payloads.append(payload)
        return True, "Подтвердите ваш номер телефона: +7****[PHONE_1] — он у нас есть в базе, всё верно?", 10, 14

    monkeypatch.setattr(llm, "_send_deepseek_http_request", fake_send)

    res = llm.call_deepseek(
        api_key="test-key",
        history=[{"role": "user", "text": "Запишите на пятницу на 10:00"}],
        business_type="test",
        additional_context="Данные клиента из сообщения/канала связи: Имя: Анна, Телефон: +7 (900) 131-29-82.",
    )

    assert len(captured_payloads) == 1
    sent_str = str(captured_payloads[0])
    assert "900" not in sent_str
    assert "131" not in sent_str
    assert "[PHONE_MASKED_N]" in sent_str
    assert "XX-XX" not in sent_str
    assert "+7 (•••) •••-29-82" in str(res)
    assert "79001312982" not in str(res)
