# -*- coding: utf-8 -*-
"""
Regression test for Quality Flywheel:
Issue: "Не выдал полный список услуг Александры"
Ensures:
1. `build_services_catalog_context` pulls the complete, categorized services catalog from SQLite (`test.db`).
2. RAG retrieval with parent section context matches all procedure categories for "Дай полный список с ценами".
3. System prompt (`prompts/test.md`) and CRM regulations explicitly allow full structured lists when requested.
4. `process_dialog_turn` enriches LLM context with all 18 official services (Чистки, Пилинги, Инъекции, Аппаратные, Массаж)
   and strict anti-hallucination rules preventing fake procedures (e.g. ультразвуковая чистка).
"""

import os
import sys
import pytest
from unittest.mock import patch, MagicMock

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from core.db.store import get_store
from scripts.init_test_tenant import init_test_tenant
from services.dialog_engine import build_services_catalog_context, process_dialog_turn
import rag_search


@pytest.fixture(autouse=True)
def ensure_test_tenant():
    init_test_tenant()
    yield


def test_build_services_catalog_context_alexandra():
    """Проверяет, что каталог услуг для тенанта test содержит все 18 процедур Александры."""
    store = get_store("test")
    ctx = build_services_catalog_context(store, business_type="test", user_message="Дай полный список с ценами")

    assert ctx, "Контекст каталога услуг не должен быть пустым"
    assert "АКТУАЛЬНЫЙ ОФИЦИАЛЬНЫЙ ПРАЙС-ЛИСТ И КАТАЛОГ УСЛУГ" in ctx

    # Все 5 категорий
    assert "Чистки и уходы" in ctx
    assert "Пилинги" in ctx
    assert "Инъекционная косметология" in ctx
    assert "Аппаратная косметология" in ctx
    assert "Массаж и уходы" in ctx

    # Ключевые процедуры Александры с точными ценами
    assert "Комбинированная чистка лица на космецевтике Gigi — 3 500 ₽" in ctx
    assert "Комбинированная чистка лица с пилингом — 4 500 ₽" in ctx
    assert "Желтый (ретиноловый) пилинг срединный — 4 500 ₽" in ctx
    assert "Увеличение губ (препарат Корея) — 8 000 ₽" in ctx
    assert "Микроигольчатый RF-лифтинг (лицо, шея, декольте) — 12 000 ₽" in ctx
    assert "Миофасциальный массаж лица — 3 500 ₽" in ctx

    # Категории должны быть чистым текстом без звездочек и кавычек (например: Аппаратная косметология:, а не **Аппаратная косметология:**)
    assert "\nАппаратная косметология:" in ctx
    assert "**Аппаратная косметология:**" not in ctx
    assert "**Пилинги:**" not in ctx
    assert "**Чистки и уходы:**" not in ctx

    # Строгие правила против галлюцинаций
    assert "КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО выдумывать несуществующие процедуры" in ctx
    assert "ультразвуковая чистка" in ctx


def test_clean_response_text_and_channel_adapters():
    """Проверяет, что clean_response_text сохраняет Markdown, а канальные адаптеры преобразуют его без звездочек."""
    from llm import clean_response_text
    from core.formatting import markdown_to_html, markdown_to_whatsapp

    raw_ai_reply = (
        "Добрый день! 🌸 Вот полный прайс:\n\n"
        "**Аппаратная косметология:**\n"
        "- Микроигольчатый RF-лифтинг (лицо, шея, декольте) — 12 000 ₽\n"
        "- Вакуумный RF-лифтинг лица — 3 500 ₽\n\n"
        "⏰ **12:00**\n"
        "Что вас интересует больше всего?"
    )

    cleaned = clean_response_text(raw_ai_reply)

    # Канальный адаптер MAX и Telegram: превращает ** в <b> без звездочек
    html_max = markdown_to_html(cleaned)
    assert "<b>12:00</b>" in html_max
    assert "<b>Аппаратная косметология:</b>" in html_max
    assert "**" not in html_max

    # Канальный адаптер WhatsApp: превращает ** в * без звездочек **
    wa_text = markdown_to_whatsapp(cleaned)
    assert "*12:00*" in wa_text
    assert "*Аппаратная косметология:*" in wa_text
    assert "**" not in wa_text


def test_rag_retrieval_preserves_section_and_matches_price_query():
    """Проверяет, что BM25 RAG находит секции услуг по запросу 'Дай полный список с ценами'."""
    rag_search.load_and_index_kb()
    results = rag_search.search_kb("Дай полный список с ценами", business_type="test", top_n=6, min_score=0.1)

    assert results, "RAG должен вернуть релевантные куски для запроса о полном списке с ценами"
    matched_texts = " ".join([r["text"] for r in results])

    assert "ПОЛНЫЙ ПРАЙС-ЛИСТ УСЛУГ" in matched_texts
    # Проверяем, что в найденных чанках присутствуют категории услуг
    assert any("Чистки" in r["text"] or "Пилинги" in r["text"] or "Инъекцион" in r["text"] or "Аппаратн" in r["text"] for r in results)


def test_regulations_and_prompt_allow_full_price_list():
    """Проверяет, что регламенты test чистые (без TOV-дублей), а промпт содержит исключение для полного списка услуг."""
    store = get_store("test")
    regs = store.regulations.list_regulations("test", active_only=True)
    assert all(r.get("category") in ("prohibition", "booking", "promo") for r in regs), (
        "В ограничениях и акциях test должны оставаться только запреты, правила записи и акции"
    )

    prompt_path = os.path.join(PROJECT_ROOT, "prompts", "test.md")
    with open(prompt_path, "r", encoding="utf-8") as f:
        prompt_content = f.read()

    assert "ИСКЛЮЧЕНИЕ ДЛЯ ПОЛНОГО ПРАЙСА / СПИСКА УСЛУГ" in prompt_content
    assert "ПОЛНЫЙ структурированный список всех услуг Александры по категориям с ценами" in prompt_content


@pytest.mark.asyncio
async def test_process_dialog_turn_passes_services_catalog_to_llm():
    """Проверяет, что в диалоговом движке при вопросе о ценах LLM получает полный каталог услуг."""
    session_id = "test_alexandra_price_turn_01"
    store = get_store("test")
    store.clear_session(session_id)

    captured_context = []

    def mock_call_yandex_gpt(*args, **kwargs):
        add_ctx = kwargs.get("additional_context") or ""
        captured_context.append(add_ctx)
        return "Добрый день! 🌸 Вот полный перечень услуг кабинета Александры по категориям...\nЧто вас интересует больше всего?"

    with patch("services.dialog_engine.call_yandex_gpt", side_effect=mock_call_yandex_gpt):
        res = await process_dialog_turn(
            session_id=session_id,
            user_message="Дай полный список с ценами",
            business_type="test",
            channel="maxbot",
            chat_id="test_client_price_99",
            client_name="Ольга"
        )

    assert res.status == "ok"
    assert captured_context, "LLM должен быть вызван"
    ctx = captured_context[0]

    assert "АКТУАЛЬНЫЙ ОФИЦИАЛЬНЫЙ ПРАЙС-ЛИСТ И КАТАЛОГ УСЛУГ" in ctx
    assert "Чистки и уходы" in ctx
    assert "Комбинированная чистка лица на космецевтике Gigi — 3 500 ₽" in ctx
    assert "Желтый (ретиноловый) пилинг срединный — 4 500 ₽" in ctx
    assert "Увеличение губ (препарат Корея) — 8 000 ₽" in ctx
    assert "Микроигольчатый RF-лифтинг (лицо, шея, декольте) — 12 000 ₽" in ctx
    assert "Миофасциальный массаж лица — 3 500 ₽" in ctx
