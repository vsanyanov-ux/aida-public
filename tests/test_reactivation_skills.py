# -*- coding: utf-8 -*-
"""Тесты для навыков холодной реактивации (Skill Injection) и фильтра Этапа 2."""

from services.campaign_manager import _has_client_replied_since_broadcast
from services.reactivation.skills import (
    build_active_skill_feedback,
    list_reactivation_skills,
    load_reactivation_skill_prompt,
    normalize_skill_id,
)


class _DummyStore:
    def __init__(self, messages):
        self._messages = messages

    def get_session_messages(self, _session_id):
        return list(self._messages)


def test_normalize_and_load_reactivation_skills():
    assert normalize_skill_id("reactivation-choice") == "reactivation_choice"
    assert normalize_skill_id("reactivation_checkin") == "reactivation_checkin"

    choice_text = load_reactivation_skill_prompt("reactivation_choice")
    assert "reactivation_choice" in choice_text
    assert "2 500" in choice_text
    assert "6 000" in choice_text

    checkin_text = load_reactivation_skill_prompt("reactivation-checkin")
    assert "reactivation_checkin" in checkin_text
    assert "на паузе" in checkin_text

    assert load_reactivation_skill_prompt("non_existent_skill") == ""


def test_build_active_skill_feedback_requires_reactivation_target():
    assert build_active_skill_feedback({}) == ""
    assert build_active_skill_feedback({"active_skill": "reactivation_choice", "is_reactivation_target": False}) == ""

    fb = build_active_skill_feedback(
        {
            "active_skill": "reactivation_choice",
            "is_reactivation_target": True,
            "campaign_stage": 1,
        }
    )
    assert "<system_feedback>" in fb
    assert "reactivation_choice" in fb
    assert "Этап кампании: 1" in fb


def test_has_client_replied_since_broadcast():
    old_history = [
        {"role": "user", "text": "Старый вопрос год назад"},
        {"role": "assistant", "text": "Старый ответ"},
        {"role": "assistant", "text": "Сообщение Этапа 1"},
    ]
    store_no_reply = _DummyStore(old_history)
    assert not _has_client_replied_since_broadcast(store_no_reply, "s1", {"broadcast_reset_index": 2})

    replied_history = old_history + [{"role": "user", "text": "2"}]
    store_replied = _DummyStore(replied_history)
    assert _has_client_replied_since_broadcast(store_replied, "s1", {"broadcast_reset_index": 2})


def test_list_reactivation_skills_catalog():
    skills = list_reactivation_skills()
    ids = {s["id"] for s in skills}
    assert ids == {"winback_reactivation", "reactivation_choice", "reactivation_checkin"}
    for s in skills:
        assert s["title"]
        assert s["stage1_template"]
        if s["id"] == "winback_reactivation":
            assert s["stage2_template"] == ""
        else:
            assert s["stage2_template"]
        assert s["content"]


def test_reactivation_skills_endpoint_and_ui_cache_busting():
    import re
    from pathlib import Path

    from fastapi.testclient import TestClient

    import main
    from api.dependencies import verify_crm_auth

    client = TestClient(main.app)

    # Без авторизации эндпоинт должен возвращать 401
    unauth_resp = client.get("/api/reactivation/skills")
    assert unauth_resp.status_code == 401

    # С авторизацией должен возвращать каталог навыков
    main.app.dependency_overrides[verify_crm_auth] = lambda: {"username": "test", "business_type": "test"}
    try:
        auth_resp = client.get("/api/reactivation/skills")
        assert auth_resp.status_code == 200
        data = auth_resp.json()
        assert {s["id"] for s in data["skills"]} == {"winback_reactivation", "reactivation_choice", "reactivation_checkin"}
    finally:
        main.app.dependency_overrides.pop(verify_crm_auth, None)

    # Проверка, что в layout.html сброшен кеш для kb.js и reactivator.js
    root = Path(__file__).resolve().parents[1]
    layout_html = (root / "templates" / "crm" / "layout.html").read_text(encoding="utf-8")
    kb_js_match = re.search(r"/static/js/crm/kb\.js\?v=([0-9.]+)", layout_html)
    react_js_match = re.search(r"/static/js/crm/reactivator\.js\?v=([0-9.]+)", layout_html)
    assert kb_js_match and kb_js_match.group(1) not in ("4.46.0", "4.47.0", "4.48.0")
    assert react_js_match and react_js_match.group(1) not in ("4.48.0",)

    kb_js = (root / "static" / "js" / "crm" / "kb.js").read_text(encoding="utf-8")
    assert "subTabName === 'skills'" in kb_js
    assert "fetchKbSkills(" in kb_js
    assert "openCreateSkillModal" in kb_js
    assert "openEditSkillModal" in kb_js
    assert "deleteKbSkill" in kb_js
    assert "loadPersonaPrompt" in kb_js
    assert "toggleKbRagPanel" in kb_js
    assert "togglePlaygroundDebug" in kb_js

    kb_html = (root / "templates" / "crm" / "sections" / "kb.html").read_text(encoding="utf-8")
    for expected in ("Личность и стиль", "Ограничения и акции", "🔥 Акции", "База знаний", "Навыки", "Добавить навык", "Песочница", "Проверка поиска (RAG)", "Рентген ответа"):
        assert expected in kb_html

    modals_html = (root / "templates" / "crm" / "modals" / "system_modals.html").read_text(encoding="utf-8")
    assert 'id="kbSkillModal"' in modals_html
    assert "Обучение ИИ" in layout_html


def test_skills_crud_and_cabinet_isolation(tmp_path, monkeypatch):
    """Проверяет, что добавление, редактирование и удаление навыка изолированы строго по кабинетам."""
    import importlib
    from fastapi.testclient import TestClient

    import main
    from api.dependencies import verify_crm_auth
    from core.db.store import SQLiteStore

    db_store = importlib.import_module("core.db.store")

    stores = {
        "gladkaya": SQLiteStore(str(tmp_path / "gladkaya.db")),
        "test": SQLiteStore(str(tmp_path / "test.db")),
    }
    monkeypatch.setattr(db_store, "get_store", lambda business_type=None: stores.get(business_type or "gladkaya", stores["gladkaya"]))

    client = TestClient(main.app)

    # 1. Пользователь кабинета 'test' добавляет новый навык
    main.app.dependency_overrides[verify_crm_auth] = lambda: {"username": "test", "business_type": "test", "role": "master"}
    try:
        create_resp = client.post(
            "/api/reactivation/skills",
            json={
                "business_type": "test",
                "title": "Навык только для test",
                "badge": "TestBadge",
                "description": "Описание для test",
                "stage1_template": "Привет из test!",
                "stage2_template": "Дожим из test!",
                "content": "Сценарий test",
            },
        )
        assert create_resp.status_code == 200
        created_skill = create_resp.json()["skill"]
        created_id = created_skill["id"]
        assert create_resp.json()["business_type"] == "test"

        # В кабинете 'test' навык присутствует
        test_list = client.get("/api/reactivation/skills?business_type=test").json()["skills"]
        assert any(s["id"] == created_id for s in test_list)

        # Редактирование навыка в кабинете 'test'
        upd_resp = client.put(
            f"/api/reactivation/skills/{created_id}",
            json={"business_type": "test", "title": "Обновлённый навык test"},
        )
        assert upd_resp.status_code == 200
        assert upd_resp.json()["skill"]["title"] == "Обновлённый навык test"
    finally:
        main.app.dependency_overrides.pop(verify_crm_auth, None)

    # 2. Пользователь кабинета 'gladkaya' НЕ видит навык из 'test'
    main.app.dependency_overrides[verify_crm_auth] = lambda: {"username": "gladkaya", "business_type": "gladkaya", "role": "master"}
    try:
        gladkaya_list = client.get("/api/reactivation/skills?business_type=gladkaya").json()["skills"]
        assert not any(s["id"] == created_id for s in gladkaya_list)
        assert not any(s["title"] == "Обновлённый навык test" for s in gladkaya_list)

        # Попытка удалить навык из 'test' от имени 'gladkaya' возвращает 404
        del_foreign = client.delete(f"/api/reactivation/skills/{created_id}?business_type=gladkaya")
        assert del_foreign.status_code == 404
    finally:
        main.app.dependency_overrides.pop(verify_crm_auth, None)

    # 3. Удаление навыка в кабинете 'test' удаляет его только из 'test' (и удалённый базовый не воскресает)
    main.app.dependency_overrides[verify_crm_auth] = lambda: {"username": "test", "business_type": "test", "role": "master"}
    try:
        del_resp = client.delete(f"/api/reactivation/skills/{created_id}?business_type=test")
        assert del_resp.status_code == 200
        test_list_after = client.get("/api/reactivation/skills?business_type=test").json()["skills"]
        assert not any(s["id"] == created_id for s in test_list_after)

        # Удаляем базовый навык в 'test' и проверяем, что он не возвращается и остаётся в 'gladkaya'
        del_base = client.delete("/api/reactivation/skills/reactivation_choice?business_type=test")
        assert del_base.status_code == 200
        test_list_after_base = client.get("/api/reactivation/skills?business_type=test").json()["skills"]
        assert not any(s["id"] == "reactivation_choice" for s in test_list_after_base)
    finally:
        main.app.dependency_overrides.pop(verify_crm_auth, None)

    main.app.dependency_overrides[verify_crm_auth] = lambda: {"username": "gladkaya", "business_type": "gladkaya", "role": "master"}
    try:
        gladkaya_list_after = client.get("/api/reactivation/skills?business_type=gladkaya").json()["skills"]
        assert any(s["id"] == "reactivation_choice" for s in gladkaya_list_after)
    finally:
        main.app.dependency_overrides.pop(verify_crm_auth, None)


def test_winback_reactivation_care_first_no_promo():
    """Golden-тест: навык winback_reactivation работает в режиме «Забота без акций»."""
    assert normalize_skill_id("winback-reactivation") == "winback_reactivation"

    winback_text = load_reactivation_skill_prompt("winback_reactivation")
    assert "Забота вместо акций" in winback_text
    assert "ТОЛЬКО по прямому запросу клиента" in winback_text
    assert "как сейчас чувствует себя кожа" in winback_text

    fb = build_active_skill_feedback(
        {
            "active_skill": "winback-reactivation",
            "is_reactivation_target": True,
            "campaign_stage": 1,
        },
        business_type="gladkaya",
    )
    assert "<system_feedback>" in fb
    assert "winback_reactivation" in fb
    assert "Забота вместо акций" in fb
