import sys
import os
sys.path.insert(0, os.path.abspath("."))
import pytest
import asyncio
from services.dialog_engine import process_dialog_turn, build_cosmetics_catalog_context
from database import get_store

def test_cosmetics_catalog_context_built_from_db():
    store = get_store("gladkaya")
    ctx = build_cosmetics_catalog_context(store, business_type="gladkaya")
    assert "АКТУАЛЬНЫЙ ОФИЦИАЛЬНЫЙ КАТАЛОГ КОСМЕТИКИ" in ctx
    assert "AIVA Cosmetics" in ctx
    assert "ANGIOPHARM" in ctx
    catalog_items_part = ctx.split("### [АКТУАЛЬНЫЙ ОФИЦИАЛЬНЫЙ КАТАЛОГ КОСМЕТИКИ")[1].split("⚠️")[0]
    assert "UTE" not in catalog_items_part
    assert "РЕКОМЕНДУЙТЕ И ПРЕДЛАГАЙТЕ К ПОКУПКЕ СРЕДСТВА ТОЛЬКО ИЗ ЭТОГО КАТАЛОГА" in ctx
    print("Catalog context verification: PASSED")

@pytest.mark.asyncio
async def test_kira_does_not_hallucinate_ute_shampoo():
    session_id = "test_hair_shampoo_rule_check"
    store = get_store("gladkaya")
    store.clear_session(session_id)
    res = await process_dialog_turn(
        session_id=session_id,
        user_message="Посоветуйте шампунь для укрепления волос. У вас есть шампунь UTE?",
        business_type="gladkaya",
        channel="web",
        client_name="Анна"
    )
    reply = res.reply_text.lower()
    if "временно недоступен" in reply:
        pytest.skip("AI Tunnel/DeepSeek live API temporarily unavailable")
    print(f"\n[Test Result - Shampoo] Kira Reply: {res.reply_text}\n")
    assert "1 200" not in reply and "1200" not in reply, f"Hallucinated price found: {res.reply_text}"
    assert "оформим заказ с доставкой или самовывозом" not in reply, f"Hallucinated order offer found: {res.reply_text}"
    assert not res.order_created, "Order must not be created for non-catalog item"
    assert any(kw in reply for kw in ["нет", "каталог", "наличи", "консультац", "подбор", "татьян"]), f"Kira should state item is not in stock or suggest consultation: {res.reply_text}"
    print("Kira UTE shampoo rejection test: PASSED")
    store.clear_session(session_id)

@pytest.mark.asyncio
async def test_kira_recommends_real_catalog_cream():
    session_id = "test_catalog_cream_check"
    store = get_store("gladkaya")
    store.clear_session(session_id)
    res = await process_dialog_turn(
        session_id=session_id,
        user_message="Хочу купить крем для жирной кожи лица, жирный блеск беспокоит, без раздражений и сухости.",
        business_type="gladkaya",
        channel="web",
        client_name="Елена"
    )
    reply = res.reply_text.lower()
    if "временно недоступен" in reply:
        pytest.skip("AI Tunnel/DeepSeek live API temporarily unavailable")
    print(f"\n[Test Result - Cream] Kira Reply: {res.reply_text}\n")
    assert any(kw in reply for kw in ["aiva", "sebum control", "1 700", "1700"]), f"Expected real catalog item AIVA Sebum Control: {res.reply_text}"
    print("Kira real catalog cream recommendation test: PASSED")
    store.clear_session(session_id)

if __name__ == "__main__":
    test_cosmetics_catalog_context_built_from_db()
    asyncio.run(test_kira_does_not_hallucinate_ute_shampoo())
    asyncio.run(test_kira_recommends_real_catalog_cream())
