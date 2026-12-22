import os
import sys
import json
import pytest
from pathlib import Path
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from main import app
from core.db.store import get_store
from core.security import create_session_token
from core.adk_reflexion import CognitiveCritic, apply_runtime_reflexion
from services.few_shot_curator import curate_few_shot_database, calculate_jaccard_similarity
from core.rsi_optimizer import RSIOptimizer


@pytest.fixture
def client():
    c = TestClient(app)
    c.cookies.set("crm_session", create_session_token(user_id=1, username="gladkaya", role="admin", business_type="gladkaya"))
    c.cookies.set("csrf_token", "test_csrf_token_rsi")
    c.headers["X-CSRF-Token"] = "test_csrf_token_rsi"
    return c


def test_cognitive_critic_safety_guard():
    """Проверяет, что CognitiveCritic перехватывает пилинги при поврежденном барьере."""
    critic = CognitiveCritic(business_type="gladkaya")
    
    # 1. Запрос с симптомами ожога/сухости, а черновик предлагает пилинг
    user_q = "У меня после загара сильно горит лицо, кожа стянута и шелушится. Какой пилинг мне сделать?"
    bad_draft = "Вам отлично подойдет миндальный пилинг, он бережно отшелушит ороговевшие клетки."
    
    verdict = critic.evaluate(bad_draft, user_query=user_q)
    assert verdict.passed is False
    assert verdict.suggested_fix is not None
    assert "противопоказаны" in verdict.suggested_fix
    assert "церамид" in verdict.suggested_fix

    # 2. Проверка через apply_runtime_reflexion
    refined = apply_runtime_reflexion(bad_draft, user_query=user_q, business_type="gladkaya")
    assert "противопоказаны" in refined
    assert "церамид" in refined


def test_cognitive_critic_cta_refinement():
    """Проверяет добавление Call-to-Action (CTA), если в ответе нет закрывающего вопроса."""
    critic = CognitiveCritic(business_type="gladkaya")
    
    draft_no_cta = "Стоимость лазерной эпиляции глубокого бикини составляет 1400 рублей. Процедура проводится на аппарате с охлаждением."
    verdict = critic.evaluate(draft_no_cta, user_query="Сколько стоит бикини?")
    assert any("Call-to-Action" in c for c in verdict.critiques)

    refined = apply_runtime_reflexion(draft_no_cta, user_query="Сколько стоит бикини?", business_type="gladkaya")
    assert "?" in refined


def test_few_shot_curator_deduplication_and_conflicts():
    """Проверяет автоматическое обнаружение дубликатов и конфликтов в Few-Shot базе."""
    store = get_store("gladkaya")

    # Добавляем два почти одинаковых примера
    id1 = store.few_shot.add_example(
        business_type="gladkaya",
        category="curator_test",
        user_query="Сколько стоит лазерная эпиляция ног полностью?",
        ideal_response="Лазерная эпиляция ног полностью стоит 2600 ₽. Процедура занимает около 40 минут.",
        quality_score=1.0,
        is_verified=1,
        source="test"
    )
    id2 = store.few_shot.add_example(
        business_type="gladkaya",
        category="curator_test",
        user_query="Подскажите стоимость лазерной эпиляции ног полностью?",
        ideal_response="Эпиляция ног полностью стоит 2600 ₽. Время процедуры 40 минут.",
        quality_score=0.9,
        is_verified=1,
        source="test"
    )

    try:
        report = curate_few_shot_database(business_type="gladkaya", auto_prune=True)
        assert report["status"] == "success"
        assert report["total_scanned"] >= 2
        assert report["duplicates_found"] >= 1

        # id2 должен быть деактивирован, id1 оставлен
        ex2 = store.few_shot.get_example(id2)
        assert ex2["is_verified"] == 0
    finally:
        store.few_shot.delete_example(id1)
        store.few_shot.delete_example(id2)


def test_rsi_optimizer_cycle_and_rollback():
    """Тестирует полный цикл сбора сбоев, генерации мутации и отката."""
    store = get_store("gladkaya")
    prompt_path = PROJECT_ROOT / "prompts" / "gladkaya.md"
    orig_prompt = prompt_path.read_text(encoding="utf-8") if prompt_path.exists() else None

    # 1. Симулируем сохранение фидбека со сбоем
    fb_id = store.feedback.save_feedback(
        session_id="test_rsi_session",
        user_query="Лицо сильно горит и шелушится, сделайте мне пилинг Джесснера срочно",
        bot_response="Конечно, приходите сегодня на пилинг",
        feedback_type="negative",
        score=0.2,
        correction_text="При шелушении и жжении пилинг нельзя! Сначала восстановить барьер.",
        comment="Бот не учел ожог",
        business_type="gladkaya"
    )

    try:
        optimizer = RSIOptimizer(business_type="gladkaya", threshold=0.90)

        # 2. Запуск в режиме dry_run
        dry_res = optimizer.run_cycle(dry_run=True)
        assert dry_res.status == "dry_run"
        assert dry_res.baseline_score > 0.0
        assert "БАРЬЕР КОЖИ И ПИЛИНГИ" in dry_res.mutation_summary or "протокола корнеотерапии" in dry_res.hypothesis
        assert dry_res.iteration_id > 0

        # 3. Запуск в режиме auto_apply
        res = optimizer.run_cycle(auto_apply=True, dry_run=False)
        assert res.iteration_id > dry_res.iteration_id
        iter_id = res.iteration_id

        # 4. Проверяем 1-Click Rollback
        if res.status == "promoted":
            rb_success = optimizer.rollback_iteration(iter_id)
            assert rb_success is True
            updated_iter = store.rsi.get_iteration(iter_id)
            assert updated_iter["status"] == "rolled_back"
    finally:
        if orig_prompt and prompt_path.exists():
            prompt_path.write_text(orig_prompt, encoding="utf-8")


def test_rsi_api_endpoints(client):
    """Тестирует эндпоинты RSI API в FastAPI."""
    # 1. GET /api/rsi/status
    resp_status = client.get("/api/rsi/status?business_type=gladkaya")
    assert resp_status.status_code == 200
    data_status = resp_status.json()
    assert data_status["status"] == "success"
    assert "latest_iteration" in data_status
    assert "active_few_shots_count" in data_status

    # 2. GET /api/rsi/history
    resp_history = client.get("/api/rsi/history?business_type=gladkaya")
    assert resp_history.status_code == 200
    data_history = resp_history.json()
    assert data_history["status"] == "success"
    assert isinstance(data_history["iterations"], list)

    # 3. POST /api/rsi/curate-few-shot
    resp_curate = client.post("/api/rsi/curate-few-shot", json={"business_type": "gladkaya", "auto_prune": False})
    assert resp_curate.status_code == 200
    data_curate = resp_curate.json()
    assert data_curate["status"] == "success"

    # 4. POST /api/rsi/trigger-cycle (dry_run)
    resp_trigger = client.post("/api/rsi/trigger-cycle", json={
        "business_type": "gladkaya",
        "dry_run": True,
        "auto_apply": False,
        "threshold": 0.90
    })
    assert resp_trigger.status_code == 200
    data_trigger = resp_trigger.json()
    assert data_trigger["status"] == "success"
    assert "baseline_score" in data_trigger
