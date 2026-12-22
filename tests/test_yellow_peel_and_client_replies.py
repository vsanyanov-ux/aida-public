import sys
from pathlib import Path
from unittest.mock import patch, MagicMock
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import llm
from database import get_store
from agent_manager import agent_manager
from core.adk_callbacks import (
    apply_response_guardrail,
    evaluate_cosmetology_safety,
    has_damaged_barrier_symptoms,
)
from core.adk_reflexion import CognitiveCritic
from services.dialog_engine import (
    is_business_autoresponder,
    build_proactive_schedule_context,
    process_dialog_turn,
    _init_turn_phone_and_logging,
)


@pytest.fixture(autouse=True)
def _reset_prompt_cache():
    llm.clear_prompt_cache("gladkaya")
    yield
    llm.clear_prompt_cache("gladkaya")


def test_barrier_detector_ignores_post_peel_faq_and_vision_labels():
    """Вопрос о шелушении ПОСЛЕ пилинга и OCR-текст этикетки не должны срабатывать как повреждённый барьер."""
    assert has_damaged_barrier_symptoms("Доброе утро \nЕсть ли шелушение после ретинолового пилинга?") is False
    assert has_damaged_barrier_symptoms("А через сколько проходит шелушение после жёлтого пилинга?") is False
    assert has_damaged_barrier_symptoms("Никаких высыпаний и шелушений нет, кожа спокойная.") is False

    vision_msg = (
        "[Клиент прислал фото средства:\n"
        "1. Бренд: Sesderma\n"
        "4. Назначение: Для сухой и чувствительной кожи\n"
        "5. Активные компоненты и состав INCI: Retinol 0.15%, ретиноиды]\n"
        "Вопрос клиента: Подойдёт ли этот крем для подготовки к пилингу?"
    )
    assert has_damaged_barrier_symptoms(vision_msg) is False

    # Настоящие текущие симптомы и системные ретиноиды должны по-прежнему блокироваться
    assert has_damaged_barrier_symptoms("У меня очень сухая кожа, шелушится и стянута после умывания.") is True
    assert has_damaged_barrier_symptoms("Вчера вернулась с моря, лицо сгорело и шелушится.") is True
    assert has_damaged_barrier_symptoms("Сейчас пью системные ретиноиды (акнекутан), кожа сохнет.") is True


def test_guardrail_and_critic_allow_post_peel_sheleniye_answer():
    """ADK Guardrail и CognitiveCritic не заменяют экспертный ответ на вопрос про шелушение после ретинолового пилинга."""
    history = [
        {"role": "assistant", "text": "Желтый (ретиноевый) пилинг — фаворит наших косметологов..."},
        {"role": "user", "text": "Доброе утро \nЕсть ли шелушение после ретинолового пилинга?"},
    ]
    good_reply = (
        "Доброе утро! Да, лёгкое шелушение после жёлтого (ретиноевого) пилинга будет — "
        "оно начинается примерно на 3-й день и может проходить в несколько этапов. "
        "Это не грубые «корки», а деликатное обновление, как после лёгкого солнечного загара. ✨\n\n"
        "Подскажите, вы сейчас уже пользуетесь кремом с ретинолом в домашнем уходе?"
    )

    guarded = apply_response_guardrail(good_reply, history, business_type="gladkaya")
    assert guarded == good_reply

    verdict = CognitiveCritic(business_type="gladkaya").evaluate(
        good_reply,
        user_query="Доброе утро \nЕсть ли шелушение после ретинолового пилинга?",
        history=history,
    )
    assert verdict.passed is True
    assert verdict.suggested_fix is None


def test_yellow_peel_guardrail_blocks_premature_tomorrow_slots():
    """На ответ «Да» или вопрос цены по жёлтому пилингу нельзя сразу предлагать окна на сегодня/завтра без вопроса о ретиноле."""
    # Кейс Седаевой Марины / Татьяны Бердукаевой: реакция «Да» на рассылку о жёлтом пилинге
    history_da = [
        {
            "role": "assistant",
            "text": "Здравствуйте, Марина! Желтый (ретиноевый) пилинг — фаворит наших косметологов. Напишите «ДА» в ответном сообщении!",
        },
        {"role": "user", "text": "Да"},
    ]
    bad_slots_reply = (
        "Отлично, Марина! ✨ Свободные окошки есть уже сегодня с 09:00 до 19:00 или завтра в 11:00. "
        "Какое время вам удобно?"
    )
    guarded = apply_response_guardrail(bad_slots_reply, history_da, business_type="gladkaya")
    assert "ретинолом" in guarded.lower()
    assert "сегодня с 09:00" not in guarded.lower()

    # Кейс клиентки от 14.11: спрашивает стоимость жёлтого пилинга, модель срывается на окна
    history_cost = [{"role": "user", "text": "А стоимость жёлтого пилинга?"}]
    bad_cost_reply = "Жёлтый пилинг — от 3 500 ₽. Подсказать свободные окошки на сегодня?"
    guarded_cost = apply_response_guardrail(bad_cost_reply, history_cost, business_type="gladkaya")
    assert "4 500" in guarded_cost
    assert "ретинолом" in guarded_cost.lower()

    # Если у клиентки НЕТ крема с ретинолом — перевод на Татьяну без MAX и без навязывания 2 000 ₽
    history_no_cream = [
        {"role": "assistant", "text": "Подскажите, вы уже пользуетесь кремом с ретинолом для подготовки к жёлтому пилингу?"},
        {"role": "user", "text": "Нет, у меня нет крема с ретинолом"},
    ]
    bad_no_cream_book = "Тогда приходите завтра в 12:00 на жёлтый пилинг!"
    guarded_no_cream = apply_response_guardrail(bad_no_cream_book, history_no_cream, business_type="gladkaya")
    assert "[TRANSFER_TO_HUMAN]" in guarded_no_cream
    assert "предварительная подготовка кожи" in guarded_no_cream.lower()
    assert "стойкое покраснение и сильное шелушение" in guarded_no_cream.lower()
    assert "рецептор" not in guarded_no_cream.lower()
    assert "дерматит" not in guarded_no_cream.lower()
    assert "max" not in guarded_no_cream.lower()

    # Переключение на всесезонный пилинг должно пропускаться свободно
    history_switch = [
        {"role": "assistant", "text": "Для жёлтого пилинга нужна подготовка ретинолом 3–6 недель."},
        {"role": "user", "text": "Давайте лучше обычный миндальный пилинг завтра в 12:00"},
    ]
    all_season_reply = "С удовольствием! Завтра в 12:00 свободно для миндального пилинга (3 500 ₽). Подскажите ваш номер телефона?"
    assert apply_response_guardrail(all_season_reply, history_switch, business_type="gladkaya") == all_season_reply


def test_prompt_and_regulations_include_yellow_peel_sop_and_exact_price():
    """Системный промпт и активные SOP включают цену 4 500 ₽, 3-й день шелушения и перевод на человека без MAX."""
    prompt = llm.get_system_prompt("gladkaya")
    assert "4 500" in prompt
    assert "SOP: Консультация и запись на жёлтый (ретиноловый) пилинг" in prompt
    assert "2–3 сутки" in prompt
    assert "фото баночки" in prompt.lower()
    assert "стойкое покраснение и сильное шелушение" in prompt.lower()
    assert "ЯЗЫК ЭКСПЕРТНОЙ ЗАБОТЫ И ДОВЕРИТЕЛЬНЫХ ПРОДАЖ" in prompt

    agent = agent_manager.get_agent("gladkaya")
    sched_ctx = build_proactive_schedule_context(
        agent,
        business_type="gladkaya",
        store=get_store("gladkaya"),
        user_message="Да",
        session_messages=[{"role": "assistant", "text": "Предлагаем вам жёлтый (ретиноевый) пилинг"}],
    )
    assert "КРИТИЧЕСКОЕ ПРАВИЛО ДЛЯ ЖЁЛТОГО" in sched_ctx
    assert "2–3 КОНКРЕТНЫХ" in sched_ctx


def test_business_autoresponder_detector():
    """Автоответчики бизнес-аккаунтов вроде AMIROOM игнорируются, обычные сообщения клиентов — нет."""
    amiroom_msg = (
        "Спасибо за обращение в AMIROOM!🤍\n"
        "Мы постараемся ответить вам как можно быстрее.\n\n"
        "Вотсап: https://chat.whatsapp.com/GYRj3ZQlpVDHNHSsyRBWY1\n"
        "Тг-канал: https://t.me/amirroom01"
    )
    assert is_business_autoresponder(amiroom_msg) is True
    assert is_business_autoresponder("Спасибо за ответ! А сколько стоит пилинг?") is False
    assert is_business_autoresponder("Добрый день! Есть ли шелушение после ретинолового пилинга?") is False


def test_init_turn_heals_poisoned_real_phone_on_c_us():
    """Если в session_state записан чужой real_phone от тёзки, @c.us принудительно исправляет его."""
    store = get_store("gladkaya")
    sid = "whatsapp_79885405550@c.us"
    orig_state = store.get_session_state(sid)
    orig_msgs = store.get_session_messages(sid)

    try:
        store.clear_session(sid)
        store.save_session_state(sid, {"real_phone": "79298015507", "phone": "79298015507", "client_name": "Ольга"})
        state = store.get_session_state(sid)

        fixed_phone = _init_turn_phone_and_logging(
            session_id=sid,
            user_message="Есть ли шелушение после ретинолового пилинга?",
            business_type="gladkaya",
            channel="whatsapp",
            chat_id="79885405550@c.us",
            sender_phone="79298015507",
            client_name="Ольга",
            session_state=state,
            active_store=store,
        )
        assert fixed_phone == "79885405550"
        reloaded = store.get_session_state(sid)
        assert reloaded["real_phone"] == "79885405550"
        assert reloaded["phone"] == "79885405550"
    finally:
        store.clear_session(sid)
        if orig_state:
            store.save_session_state(sid, orig_state)
        if orig_msgs:
            store.save_session_messages(sid, orig_msgs)


@pytest.mark.asyncio
async def test_dialog_turn_autoresponder_and_paused_eta_ack():
    """E2E без реального LLM: автоответчик игнорируется, а вопрос в паузе про срок ответа получает 1 вежливую отбивку."""
    store = get_store("gladkaya")
    sid_auto = "test_autoresponder_amiroom"
    sid_paused = "test_paused_followup_eta"
    store.clear_session(sid_auto)
    store.clear_session(sid_paused)

    try:
        # 1. Бизнес-автоответчик не вызывает LLM
        with patch("services.dialog_engine.call_yandex_gpt") as mock_llm:
            res_auto = await process_dialog_turn(
                session_id=sid_auto,
                user_message=(
                    "Спасибо за обращение в AMIROOM!🤍\n"
                    "Мы постараемся ответить вам как можно быстрее.\n"
                    "Тг-канал: https://t.me/amirroom01"
                ),
                business_type="gladkaya",
                channel="whatsapp",
                chat_id="79282895382@c.us",
                sender_phone="79282895382",
                client_name="•AMIROOM•",
            )
            mock_llm.assert_not_called()
            assert res_auto.status == "ignored"
            assert res_auto.reply_text == ""

        # 2. В паузе: первый вопрос про время ответа даёт одноразовый paused_ack и шлёт уведомление
        store.save_session_state(sid_paused, {"ai_paused": True, "session_active": True})
        with patch("services.dialog_engine.notify_admins_telegram") as mock_tg:
            res_eta = await process_dialog_turn(
                session_id=sid_paused,
                user_message="В течении какого времени ждать ответ ?",
                business_type="gladkaya",
                channel="whatsapp",
                chat_id="79112223344@c.us",
                sender_phone="79112223344",
                client_name="Марина",
            )
            assert res_eta.status == "paused_ack"
            assert "татьяна" in res_eta.reply_text.lower()
            assert mock_tg.called

            # Повторный уточняющий вопрос в паузе не спамит автоответом, но пересылается мастеру
            res_q2 = await process_dialog_turn(
                session_id=sid_paused,
                user_message="Какие препараты ?",
                business_type="gladkaya",
                channel="whatsapp",
                chat_id="79112223344@c.us",
                sender_phone="79112223344",
                client_name="Марина",
            )
            assert res_q2.status == "paused"
            assert res_q2.reply_text == ""
            assert mock_tg.call_count == 2
    finally:
        store.clear_session(sid_auto)
        store.clear_session(sid_paused)


@pytest.mark.asyncio
async def test_dialog_turn_handover_for_missing_retinol_cream():
    """Если клиентка отвечает, что крема с ретинолом нет — переводим на Татьяну (ai_paused=True, без MAX)."""
    store = get_store("gladkaya")
    sid = "test_yellow_no_retinol_handover"
    store.clear_session(sid)

    try:
        store.save_session_messages(
            sid,
            [
                {"role": "assistant", "text": "К жёлтому пилингу нужна подготовка. Пользуетесь ли вы кремом с ретинолом?"}
            ],
        )
        llm_mock_reply = (
            "Для безопасного проведения жёлтого пилинга необходима предварительная подготовка кожи. "
            "Без неё возможны побочные эффекты: стойкое покраснение и сильное шелушение. "
            "Наш специалист Татьяна свяжется с вами, чтобы подобрать подходящий крем с ретинолом "
            "и составить схему его применения. ✨\n\n[TRANSFER_TO_HUMAN]"
        )
        with patch("services.dialog_engine.call_yandex_gpt", return_value=llm_mock_reply), patch(
            "services.dialog_engine.notify_admins_telegram"
        ) as mock_tg:
            res = await process_dialog_turn(
                session_id=sid,
                user_message="У меня нет крема с ретинолом",
                business_type="gladkaya",
                channel="whatsapp",
                chat_id="79112223355@c.us",
                sender_phone="79112223355",
                client_name="Марина",
            )
            assert res.status == "handover"
            assert res.is_handover is True
            assert res.is_paused is True
            assert "[TRANSFER_TO_HUMAN]" not in res.reply_text
            assert "max" not in res.reply_text.lower()
            assert mock_tg.called
    finally:
        store.clear_session(sid)
