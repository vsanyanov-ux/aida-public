# -*- coding: utf-8 -*-
"""Регрессионный тест актуальности акций и персоны тестового кабинета (test)."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROMPT_PATH = ROOT / "prompts" / "test.md"
KB_PATH = ROOT / "knowledge_base" / "test" / "01_cosmetologist_template.txt"


def test_test_tenant_prompt_has_no_expired_promos():
    text = PROMPT_PATH.read_text(encoding="utf-8")
    low = text.lower()
    assert "до конца ноября" not in low
    assert "дню матери" not in low
    assert "3 800" not in low
    assert "владимир" in low
    assert "виртуальн" in low
    assert "ограничения и акции" in low


def test_test_tenant_promo_regulation_seed():
    from core.db.repositories.regulations import DEFAULT_REGULATIONS_SEEDS

    promo_seeds = [
        s for s in DEFAULT_REGULATIONS_SEEDS
        if s["business_type"] == "test" and s["category"] == "promo"
    ]
    assert len(promo_seeds) == 1
    rule_low = promo_seeds[0]["rule_text"].lower()
    assert "15%" in rule_low
    assert "закончилась" in rule_low
    assert "2 500" in rule_low
    assert "звезда корпоратива" in rule_low
    assert "не один общий комплекс" not in rule_low
    assert "3 800" not in rule_low


def test_test_tenant_kb_has_no_expired_promos():
    text = KB_PATH.read_text(encoding="utf-8")
    low = text.lower()
    assert "акция ноября" not in low
    assert "до 30 ноября" not in low
    assert "дню матери" not in low
    assert "3 800" not in low
    assert "6 000" not in low
    assert "6000" not in low
    assert "15%" in low
    assert "2 500" in low
    assert "звезда корпоратива" in low
    assert "не один общий комплекс" not in low
