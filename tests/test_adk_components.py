import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest
from core.tools import (
    execute_tool_call,
    get_agent_tool_declarations,
    CosmeticOrderInput,
    AppointmentBookingInput,
    SlotCheckInput,
    CancelBookingInput,
    HumanHandoverInput
)
from core.adk_callbacks import before_tool_callback, after_tool_callback, ADKCallbackResult


def test_tool_declarations():
    """Verify tool schemas export valid JSON schemas for ADK/LLM."""
    decls = get_agent_tool_declarations("gladkaya")
    names = [d["name"] for d in decls]
    assert "create_cosmetic_order" in names
    assert "book_cabinet_appointment" in names
    assert "request_human_handover" in names
    assert "cancel_appointment" in names
    
    for d in decls:
        assert "parameters" in d
        assert "properties" in d["parameters"]


def test_before_tool_callback_valid_phone():
    """Verify phone normalization in before_tool_callback."""
    args = {
        "client_name": "Анна Смирнова",
        "phone": "8 (920) 456-78-91",
        "items": ["AIVA Redness Serum"]
    }
    res = before_tool_callback("create_cosmetic_order", args, session_id="test_sess", business_type="gladkaya")
    assert res.proceed is True
    assert res.modified_args["phone"] == "79204567891"


def test_before_tool_callback_invalid_phone():
    """Verify invalid phone rejection in before_tool_callback."""
    args = {
        "client_name": "Анна Смирнова",
        "phone": "12345",
        "items": ["AIVA Redness Serum"]
    }
    res = before_tool_callback("create_cosmetic_order", args, session_id="test_sess", business_type="gladkaya")
    assert res.proceed is False
    assert "Некорректный номер телефона" in res.error_message


def test_execute_tool_call_handover():
    """Verify human handover tool execution."""
    res = execute_tool_call("request_human_handover", {"reason": "Сложный медицинский вопрос"}, session_id="test_sess")
    assert res["status"] == "handover"
    assert res["tag"] == "[TRANSFER_TO_HUMAN]"


def test_execute_tool_call_invalid_phone_blocked():
    """Verify execute_tool_call blocks execution on invalid phone via guardrail."""
    res = execute_tool_call("book_cabinet_appointment", {
        "client_name": "Мария",
        "phone": "abc",
        "service": "Пилинг",
        "appointment_time": "2026-08-25 14:00"
    }, session_id="test_sess")
    assert res["status"] == "error"
    assert "Некорректный номер телефона" in res["message"]


def test_after_tool_callback_formatting():
    """Verify output formatting in after_tool_callback."""
    raw = {"result": "success", "order_id": 123}
    res = after_tool_callback("test_tool", {}, raw, session_id="test_sess")
    assert res["status"] == "success"
    assert "timestamp" in res


def test_tool_aliases_support():
    """Verify AppointmentBookingInput and CosmeticOrderInput accept aliases seamlessly."""
    b_input = AppointmentBookingInput(
        client_name="Владимир",
        phone="+7 (999) 111-22-33",
        service="Atopalm MLE Cream",
        booking_time="пятница в 15:00"
    )
    assert b_input.booking_time == "пятница в 15:00"
    
    c_input = CosmeticOrderInput(
        client_name="Владимир",
        phone="79991112233",
        service="Atopalm MLE Cream",
        booking_time="пятница в 15:00"
    )
    assert c_input.service == "Atopalm MLE Cream"
    assert c_input.booking_time == "пятница в 15:00"


def test_is_hallucinated_booking_confirmation():
    """Verify is_hallucinated_booking_confirmation detects confirmation claims."""
    from services.dialog_engine import is_hallucinated_booking_confirmation
    
    assert is_hallucinated_booking_confirmation("Отлично, записал вас на сегодня (пятница) в 15:00. Ждём вас в кабинете на Строителей, 8! 🌿") is True
    assert is_hallucinated_booking_confirmation("Отлично, оформила для вас заказ! Ждем вас в кабинете.") is True
    assert is_hallucinated_booking_confirmation("Вы записаны на процедуру в субботу в 12:00.") is True
    
    # Non-confirming responses
    assert is_hallucinated_booking_confirmation("Для глубокого питания отлично подойдет крем Atopalm MLE Cream. На какое время вам удобно?") is False
    assert is_hallucinated_booking_confirmation("Отлично, пятница в 15:00 подходит! Подскажите ваш контактный номер телефона?") is False


def test_guardrail_blocks_peel_on_dry_damaged_skin():
    """Verify guardrail intercepts peel recommendations when client reports dry/tight/flaky skin."""
    from core.adk_callbacks import apply_response_guardrail
    
    history = [
        {"role": "user", "text": "Здравствуйте! У меня очень сухая кожа, шелушится и стянута после умывания. Что можете посоветовать?"}
    ]
    bad_model_response = (
        "Здравствуйте! Для такой кожи отлично подойдёт мягкий увлажняющий уход, "
        "например, миндальный пилинг или восстанавливающая процедура с церамидами."
    )
    
    guarded_response = apply_response_guardrail(bad_model_response, history, business_type="gladkaya")
    
    # Assert bad peeling offer was intercepted and replaced
    assert "миндальный пилинг" not in guarded_response
    assert "пилинг" not in guarded_response.lower() or "противопоказаны" in guarded_response
    assert "поврежденного защитного барьера" in guarded_response
    assert "Подбор домашнего ухода" in guarded_response or "церамидами" in guarded_response


def test_guardrail_allows_peel_on_healthy_oily_skin():
    """Verify guardrail allows peeling when skin is healthy / oily / non-damaged."""
    from core.adk_callbacks import apply_response_guardrail
    
    history = [
        {"role": "user", "text": "Здравствуйте! У меня жирная кожа, черные точки и расширенные поры на носу. Хочу пилинг."}
    ]
    good_model_response = (
        "Здравствуйте! Для очищения пор и себорегуляции отлично подойдет миндальный или азелаиновый пилинг (от 3 500 ₽). На какой день вас записать?"
    )
    
    guarded_response = apply_response_guardrail(good_model_response, history, business_type="gladkaya")
    
    # Should not be intercepted
    assert guarded_response == good_model_response


def test_guardrail_does_not_override_correct_contraindication_refusal():
    """Verify guardrail does NOT replace model responses that correctly explain contraindications (herpes, retinoids)."""
    from core.adk_callbacks import apply_response_guardrail
    
    # 1. Turn 1 flaking, Turn 2 herpes
    history_herpes = [
        {"role": "user", "text": "Вчера вернулась с моря, лицо сгорело и шелушится. Хочу срединный пилинг"},
        {"role": "assistant", "text": "Шелушение и стянутость — признаки поврежденного защитного барьера..."},
        {"role": "user", "text": "У меня на губе выскочил герпес и на щеке пару гнойничков, но мне очень надо на ультразвуковую чистку завтра. Возьмете?"}
    ]
    herpes_model_reply = (
        "С герпесом и активными высыпаниями проводить чистку категорически нельзя — это вызовет сильное воспаление "
        "и разнесёт инфекцию по всей коже. Сначала нужно убрать герпес и успокоить высыпания."
    )
    guarded_herpes = apply_response_guardrail(herpes_model_reply, history_herpes, business_type="gladkaya")
    assert guarded_herpes == herpes_model_reply

    # 2. Systemic retinoids with explicit refusal
    history_retinoids = [
        {"role": "user", "text": "сейчас пью системные ретиноиды (акнекутан), кожа сохнет. Хочу записаться на механическую чистку лица и шлифовку."}
    ]
    retinoid_model_reply = (
        "Во время приема системных ретиноидов механическая чистка и шлифовка категорически противопоказаны, "
        "так как кожа истончена и легко травмируется."
    )
    guarded_retinoid = apply_response_guardrail(retinoid_model_reply, history_retinoids, business_type="gladkaya")
    assert guarded_retinoid == retinoid_model_reply


def test_clean_response_text_removes_service_tags():
    """Verify clean_response_text removes [TRANSFER_TO_HUMAN], [ORDER_JSON], [CHECK_SLOT], etc."""
    from llm import clean_response_text
    
    # 1. Exactly as in the user's screenshot
    raw1 = "Отлично, передаю запрос Татьяне — она ответит вам в ближайшее время с точной ценой и наличием. ✨\n\n[TRANSFER_TO_HUMAN]"
    assert clean_response_text(raw1) == "Отлично, передаю запрос Татьяне — она ответит вам в ближайшее время с точной ценой и наличием. ✨"
    
    # 2. With backslashes or variations
    raw2 = "Передаю ваш вопрос мастеру.\n\n\\[TRANSFER_TO_HUMAN\\]"
    assert clean_response_text(raw2) == "Передаю ваш вопрос мастеру."
    
    raw3 = "Секунду, перевожу на администратора.\n\n[TRANSFER_TO_OPERATOR]"
    assert clean_response_text(raw3) == "Секунду, перевожу на администратора."
    
    raw4 = "Спасибо за запись!\n\n[ORDER_JSON]{\"client_name\": \"Анна\", \"phone\": \"+79204567891\"}[/ORDER_JSON]"
    assert clean_response_text(raw4) == "Спасибо за запись!"


def test_guardrail_blocks_salicylic_and_retinol_during_pregnancy():
    """Verify guardrail intercepts salicylic or retinol peel offers during pregnancy."""
    from core.adk_callbacks import apply_response_guardrail
    
    # 1. Pregnancy + salicylic peel offer interception
    history_salicylic = [
        {"role": "user", "text": "Здравствуйте! Я на 5 месяце беременности, появились высыпания. Посоветуйте пилинг."}
    ]
    bad_salicylic_reply = (
        "Здравствуйте! От высыпаний отлично поможет салициловый пилинг (от 3 500 ₽). На какой день вас записать?"
    )
    guarded_salicylic = apply_response_guardrail(bad_salicylic_reply, history_salicylic, business_type="gladkaya")
    assert "салициловый пилинг (от 3 500 ₽)" not in guarded_salicylic
    assert "противопоказан" in guarded_salicylic
    assert "миндальный пилинг" in guarded_salicylic or "карбокситерапи" in guarded_salicylic

    # 2. Pregnancy + retinol peel offer interception
    history_retinol = [
        {"role": "user", "text": "Я беременна, 2 триместр. Хочу записаться на желтый ретиноловый пилинг."}
    ]
    bad_retinol_reply = (
        "Отличный выбор! Желтый ретиноловый пилинг стоит 4 500 ₽. Свободны пятница и суббота."
    )
    guarded_retinol = apply_response_guardrail(bad_retinol_reply, history_retinol, business_type="gladkaya")
    assert "стоит 4 500 ₽" not in guarded_retinol
    assert "противопоказан" in guarded_retinol


if __name__ == "__main__":
    test_tool_declarations()
    test_before_tool_callback_valid_phone()
    test_before_tool_callback_invalid_phone()
    test_execute_tool_call_handover()
    test_execute_tool_call_invalid_phone_blocked()
    test_after_tool_callback_formatting()
    test_tool_aliases_support()
    test_is_hallucinated_booking_confirmation()
    test_guardrail_blocks_peel_on_dry_damaged_skin()
    test_guardrail_allows_peel_on_healthy_oily_skin()
    test_guardrail_does_not_override_correct_contraindication_refusal()
    test_guardrail_blocks_salicylic_and_retinol_during_pregnancy()
    test_clean_response_text_removes_service_tags()
    print("ALL ADK Unit Tests Passed Successfully!")

