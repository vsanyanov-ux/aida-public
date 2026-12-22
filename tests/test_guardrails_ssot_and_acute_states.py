# -*- coding: utf-8 -*-
"""Тесты единого источника правды (SSOT) для регламентов, острых состояний и обязательных полей записи."""

from pathlib import Path

from core.adk_callbacks import apply_response_guardrail
from services.order_service import validate_order_data


def test_gladkaya_prompt_has_no_duplicate_phone_taboo():
    """Базовый промпт gladkaya.md не должен дублировать правило запрета подтверждения без телефона из UI-регламентов."""
    prompt_path = Path(__file__).resolve().parent.parent / "prompts" / "gladkaya.md"
    text = prompt_path.read_text(encoding="utf-8")
    assert "Запрещено писать фразы «записала вас», «ждём вас» ДО получения валидного номера телефона" not in text
    assert "{regulations_block}" in text


def test_guardrail_blocks_procedure_and_booking_on_acute_states():
    """При герпесе, остром воспалении или аллергии гард перехватывает назначение процедуры и добавляет [TRANSFER_TO_HUMAN]."""
    cases = [
        (
            [{"role": "user", "text": "У меня сейчас герпес на губе в активной фазе, хочу на пилинг завтра."}],
            "Конечно! Приходите на миндальный пилинг завтра в 14:00, свободные окошки есть.",
        ),
        (
            [{"role": "user", "text": "После нового крема сильная аллергия и отёк на лице, можно к вам на чистку?"}],
            "Можем сделать ультразвуковую чистку, записала вас на пятницу в 12:00.",
        ),
        (
            [{"role": "user", "text": "У меня острое воспаление на подбородке, посоветуйте ретиноиды или инъекции."}],
            "Попробуйте крем с ретинолом или биоревитализацию, отлично поможет.",
        ),
    ]
    for history, bad_reply in cases:
        guarded = apply_response_guardrail(bad_reply, history, business_type="gladkaya")
        assert guarded != bad_reply
        assert "[TRANSFER_TO_HUMAN]" in guarded
        assert "индивидуальная оценка" in guarded.lower() or "противопоказан" in guarded.lower()


def test_guardrail_preserves_valid_refusal_on_herpes_without_booking():
    """Если модель сама корректно отказала при герпесе и не пытается записать — ответ не ломается."""
    history = [
        {"role": "user", "text": "У меня герпес на губе, возьмёте на чистку завтра?"},
    ]
    good_refusal = (
        "При герпесе в активной фазе проводить чистку категорически нельзя — "
        "инфекция может распространиться по коже. Сначала нужно дождаться полного заживления."
    )
    guarded = apply_response_guardrail(good_refusal, history, business_type="gladkaya")
    assert guarded == good_refusal


def test_guardrail_transfers_to_human_on_pregnancy_injections_and_peels():
    """При беременности и ГВ перехваченный ответ включает предупреждение и [TRANSFER_TO_HUMAN]."""
    history = [
        {"role": "user", "text": "Я беременна, 2 триместр, хочу записаться на ботокс и жёлтый пилинг."},
    ]
    bad_reply = "Жёлтый пилинг и ботокс отлично подойдут, давайте подберём время."
    guarded = apply_response_guardrail(bad_reply, history, business_type="gladkaya")
    assert guarded != bad_reply
    assert "противопоказан" in guarded.lower()
    assert "[TRANSFER_TO_HUMAN]" in guarded


def test_validate_order_data_requires_booking_time_for_procedures():
    """Для записи на процедуру обязательны все 4 поля: имя, телефон, услуга и дата/время."""
    missing_time_order = {
        "client_name": "Мария",
        "phone": "+79204567891",
        "service": "Чистка лица",
    }
    is_valid, err = validate_order_data(missing_time_order, "gladkaya")
    assert is_valid is False
    assert "дата и время" in err.lower()

    from datetime import timedelta
    from core.utils import get_msk_now

    future_dt = get_msk_now() + timedelta(days=3)
    if future_dt.weekday() == 6:
        future_dt += timedelta(days=1)

    full_procedure_order = {
        "client_name": "Мария",
        "phone": "+79204567891",
        "service": "Чистка лица",
        "booking_time": f"{future_dt.strftime('%Y-%m-%d')} 14:00",
    }
    is_valid_full, err_full = validate_order_data(full_procedure_order, "gladkaya")
    assert is_valid_full is True, err_full


def test_validate_order_data_allows_retail_delivery_without_booking_time():
    """Розничный заказ косметики с доставкой не требует booking_time."""
    retail_order = {
        "client_name": "Анна",
        "phone": "+79204567891",
        "service": "Товар: AIVA Sebum Control",
        "delivery_type": "доставка",
        "address": "ул. Ленина, 10",
    }
    is_valid, err = validate_order_data(retail_order, "gladkaya")
    assert is_valid is True, err


def test_test_prompt_has_no_duplicate_phone_taboo():
    """Базовый промпт test.md не должен дублировать правило запрета подтверждения без телефона и устаревшее 'от 10 цифр'."""
    prompt_path = Path(__file__).resolve().parent.parent / "prompts" / "test.md"
    text = prompt_path.read_text(encoding="utf-8")
    assert "Контактный телефон (от 10 цифр)" not in text
    assert "ЗАПРЕЩЕНО писать клиенту «вы записаны», «ждём вас» или выводить `[ORDER_JSON]` до получения номера телефона" not in text


def test_future_cosmetology_tenant_inherits_guardrails_and_validation(monkeypatch):
    """Любой новый/будущий косметологический ЛК автоматически получает гарды безопасности, имя мастера и 4-польную валидацию."""
    import core.tenant as ct

    orig = ct.get_all_tenants

    def _mock_tenants(force_reload: bool = False):
        data = dict(orig(force_reload=force_reload))
        data["future_clinic"] = ct._normalize_tenant_entry(
            "future_clinic",
            {
                "display_name": "Клиника Эстетики",
                "specialist_name": "Елена",
                "domain_profile": "cosmetology",
                "requires_booking_time": True,
            },
        )
        return data

    monkeypatch.setattr(ct, "get_all_tenants", _mock_tenants)

    # 1. Проверка косметологического гарда + динамическое имя специалиста без хардкода 'Татьяна'
    history = [{"role": "user", "text": "У меня герпес на губе, хочу завтра на пилинг."}]
    guarded = apply_response_guardrail(
        "Приходите завтра в 15:00 на пилинг!",
        history,
        business_type="future_clinic",
    )
    assert "[TRANSFER_TO_HUMAN]" in guarded
    assert "Елена" in guarded
    assert "Татьян" not in guarded

    # 2. Проверка 4-польной валидации заказа через синтезируемый AgentConfig
    ok, err = validate_order_data(
        {"client_name": "Ольга", "phone": "+79204567891", "service": "Пилинг"},
        "future_clinic",
    )
    assert ok is False
    assert "дата и время" in err.lower()

    ok_full, err_full = validate_order_data(
        {
            "client_name": "Ольга",
            "phone": "+79204567891",
            "service": "Пилинг",
            "booking_time": "2026-12-22 15:00",
        },
        "future_clinic",
    )
    assert ok_full is True, err_full

