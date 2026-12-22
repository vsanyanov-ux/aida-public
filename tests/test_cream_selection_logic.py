import pytest
import asyncio
from services.dialog_engine import process_dialog_turn
from database import get_store
import llm

@pytest.fixture(autouse=True)
def setup_prompt_cache():
    llm.clear_prompt_cache('gladkaya')


@pytest.mark.asyncio
async def test_cream_first_turn_asks_questions_not_immediate_consultation():
    session_id = 'test_cream_turn1_qualify'
    store = get_store('gladkaya')
    store.clear_session(session_id)

    res = await process_dialog_turn(
        session_id=session_id,
        user_message='Хочу купить крем.',
        business_type='gladkaya',
        channel='web',
        client_name='Анна'
    )
    assert res.status == 'ok'
    reply_lower = res.reply_text.lower()
    assert '?' in res.reply_text
    assert '2 000' not in res.reply_text and '2000' not in res.reply_text
    assert 'записаться на консультацию' not in reply_lower
    assert any(kw in reply_lower for kw in ('кожа', 'кожи', 'задач', 'эффект', 'увлажнен', 'матирован', 'питан', 'тип', 'чувств', 'беспоко'))
    store.clear_session(session_id)


@pytest.mark.asyncio
async def test_cream_turn2_with_problem_keywords_leads_to_consultation():
    session_id = 'test_cream_turn2_problem'
    store = get_store('gladkaya')
    store.clear_session(session_id)

    await process_dialog_turn(
        session_id=session_id,
        user_message='Хочу купить крем.',
        business_type='gladkaya',
        channel='web',
        client_name='Ольга'
    )

    res2 = await process_dialog_turn(
        session_id=session_id,
        user_message='Беспокоит сильная сухость и постоянная стянутость после умывания.',
        business_type='gladkaya',
        channel='web',
        client_name='Ольга'
    )
    assert res2.status in ('ok', 'handover')
    reply_lower = res2.reply_text.lower()
    assert any(kw in reply_lower for kw in ('консультаци', 'подбор домашнего ухода', 'диагностик', 'татьян'))
    store.clear_session(session_id)


@pytest.mark.asyncio
async def test_cream_turn2_without_problem_keywords_recommends_from_catalog():
    session_id = 'test_cream_turn2_no_problem'
    store = get_store('gladkaya')
    store.clear_session(session_id)

    await process_dialog_turn(
        session_id=session_id,
        user_message='Хочу купить крем.',
        business_type='gladkaya',
        channel='web',
        client_name='Елена'
    )

    res2 = await process_dialog_turn(
        session_id=session_id,
        user_message='Мне нужен крем для жирной кожи на каждый день, чтобы убрать жирный блеск и матировать. Никаких высыпаний и шелушений нет, кожа спокойная.',
        business_type='gladkaya',
        channel='web',
        client_name='Елена'
    )
    assert res2.status == 'ok'
    reply_lower = res2.reply_text.lower()
    assert any(kw in reply_lower for kw in ('aiva', 'sebum control', '1 700', '1700', 'матирующ', 'себорегулирующ'))
    assert '2 000 ₽' not in res2.reply_text and '2000 руб' not in reply_lower
    store.clear_session(session_id)
