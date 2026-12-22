# -*- coding: utf-8 -*-
"""
Golden-тесты защит Care-First, кросс-канального стоп-листа, кулдауна,
окна отправки и авто-отключения подвала для личного MAX.
"""

from datetime import datetime, timedelta, timezone
import time
from unittest.mock import patch

from core.db.store import SQLiteStore
from services.campaign_manager import (
    _get_campaign_state_for_tenant,
    _run_campaign_thread,
    is_client_opted_out,
    is_within_campaign_send_window,
    launch_campaign_async,
    mark_client_opted_out,
)
from services.proactive_care_service import (
    collect_procedure_candidates,
    create_and_notify_draft,
    handle_proactive_draft_callback,
)
from services.reactivation.templates import generate_personalized_message_salon

MSK_TZ = timezone(timedelta(hours=3))


def test_cross_channel_opt_out_without_client_row(tmp_path):
    """Отписка в WhatsApp без записи в clients блокирует рассылку и в MAX Personal."""
    real_store = SQLiteStore(db_path=str(tmp_path / "cross_optout.db"))
    phone = "79281112233"
    wa_sid = f"whatsapp_{phone}@c.us"
    max_sid = f"max_personal_{phone}"

    # Предварительно есть обе сессии, но строки в clients нет
    real_store.save_session_state(wa_sid, {"phone": phone, "ai_paused": False})
    real_store.save_session_state(max_sid, {"phone": phone, "ai_paused": False})

    assert mark_client_opted_out(real_store, phone=phone, session_id=wa_sid, reason="стоп")
    assert is_client_opted_out(store=real_store, phone=phone) is True

    max_state = real_store.get_session_state(max_sid)
    assert max_state["unsubscribed"] is True
    assert max_state["ai_paused"] is True

    sent_max = []
    with (
        patch("database.get_store", return_value=real_store),
        patch(
            "services.campaign_manager.load_salon_clients",
            return_value=[{"name": "Ольга", "phone": phone, "balance": "0", "notes": ""}],
        ),
        patch("services.campaign_manager.resolve_campaign_channel", return_value="max_personal"),
        patch(
            "services.max_personal_service.check_max_personal_phone",
            return_value={"status": "ok", "exists": True, "chatId": "100200"},
        ),
        patch(
            "services.max_personal_service.send_max_personal_message",
            side_effect=lambda *a, **kw: sent_max.append((a, kw)) or {"status": "ok"},
        ),
        patch("time.sleep"),
    ):
        _run_campaign_thread(
            prompt="Привет, {имя}! Как кожа?",
            delay_sec=0.0,
            limit=5,
            target_phones=[phone],
            business_type="test",
            channel="max_personal",
        )

    assert sent_max == []
    after_max_state = real_store.get_session_state(max_sid)
    assert after_max_state["unsubscribed"] is True
    assert after_max_state["ai_paused"] is True


def test_post_send_unpause_sync_never_unpauses_unsubscribed_session(tmp_path):
    """После отправки в одном канале синхронное снятие паузы не трогает отписанную альт-сессию."""
    real_store = SQLiteStore(db_path=str(tmp_path / "sync_guard.db"))
    phone = "79281113344"
    wa_sid = f"whatsapp_{phone}@c.us"
    max_sid = f"max_personal_{phone}"

    # Сценарий: на alt-сессии стоит unsubscribed=True и ai_paused=True, а мы проверяем защиту синка
    real_store.save_session_state(wa_sid, {"phone": phone, "ai_paused": False})
    real_store.save_session_state(max_sid, {"phone": phone, "ai_paused": True, "unsubscribed": True})

    # Обходим pre-check is_client_opted_out, чтобы именно протестировать внутренний guard цикла unpause
    with (
        patch("database.get_store", return_value=real_store),
        patch("services.campaign_manager.is_client_opted_out", return_value=False),
        patch(
            "services.campaign_manager.load_salon_clients",
            return_value=[{"name": "Анна", "phone": phone, "balance": "0", "notes": ""}],
        ),
        patch("services.campaign_manager.resolve_campaign_channel", return_value="whatsapp"),
        patch("services.whatsapp_service.send_whatsapp_message", return_value={"status": "success"}),
        patch("time.sleep"),
    ):
        _run_campaign_thread(
            prompt="Тест",
            delay_sec=0.0,
            limit=1,
            target_phones=[phone],
            business_type="gladkaya",
            channel="whatsapp",
            raw_mode=True,
        )

    alt_after = real_store.get_session_state(max_sid)
    assert alt_after["unsubscribed"] is True
    assert alt_after["ai_paused"] is True


def test_proactive_care_opt_out_gates(tmp_path):
    """Проактивные напоминания пропускают стоп-лист при сборе кандидатов и при отправке черновика."""
    test_store = SQLiteStore(db_path=str(tmp_path / "proactive_optout.db"))

    with test_store._get_conn() as conn:
        conn.execute(
            """
            INSERT INTO clients (name, phone, source, notes, skin_profile, home_care)
            VALUES (?, ?, 'max_cards', ?, ?, ?)
            """,
            ("Ирина Стоп", "79281110001", "[стоп]", "Визит (01.03.2025)", ""),
        )
        conn.execute(
            """
            INSERT INTO clients (name, phone, source, notes, skin_profile, home_care)
            VALUES (?, ?, 'max_cards', ?, ?, ?)
            """,
            ("Мария Сессия", "79281110002", "", "Визит (01.03.2025)", ""),
        )
        conn.execute(
            """
            INSERT INTO clients (name, phone, source, notes, skin_profile, home_care)
            VALUES (?, ?, 'max_cards', ?, ?, ?)
            """,
            ("Ольга Активная", "79281110003", "", "Визит (01.03.2025)", ""),
        )
        conn.commit()

    # Отписка через сессию (без пометки в notes)
    test_store.save_session_state("whatsapp_79281110002@c.us", {"phone": "79281110002", "unsubscribed": True})

    candidates = collect_procedure_candidates(test_store, target_date="2026-12-21", min_days_since_visit=90, limit=10)
    assert [c["client_phone"] for c in candidates] == ["79281110003"]

    # Создаём черновик для Ольги, затем она отписывается до нажатия кнопки «Отправить»
    with patch("services.maxbot_service.notify_admins_max", return_value=["1"]):
        draft_id = create_and_notify_draft(test_store, candidates[0], business_type="gladkaya", channel="max_personal")
    assert draft_id is not None

    mark_client_opted_out(test_store, phone="79281110003", session_id="max_personal_79281110003", reason="стоп")

    with patch("services.max_personal_service.send_max_personal_message") as mock_send:
        ok, msg = handle_proactive_draft_callback(test_store, draft_id=draft_id, action="send", business_type="gladkaya")
    assert ok is False
    assert "стоп-листе" in msg
    mock_send.assert_not_called()

    with test_store._get_conn() as conn:
        row = conn.execute("SELECT status FROM proactive_reminder_drafts WHERE id = ?", (draft_id,)).fetchone()
    assert row["status"] == "skipped"


def test_max_personal_suppresses_footer_while_whatsapp_keeps_it(tmp_path):
    """В max_personal подвал СТОП и 📍 автоматически скрываются, в whatsapp — сохраняются."""
    test_store = SQLiteStore(db_path=str(tmp_path / "footer_test.db"))
    phone = "79281114455"
    client = {"name": "Елена", "phone": phone, "balance": "Депозит: 0,00 р.", "notes": ""}

    max_sent = []
    wa_sent = []

    with (
        patch("database.get_store", return_value=test_store),
        patch("services.campaign_manager.load_salon_clients", return_value=[client]),
        patch("services.campaign_manager.resolve_campaign_channel", return_value="max_personal"),
        patch(
            "services.max_personal_service.check_max_personal_phone",
            return_value={"status": "ok", "exists": True, "chatId": "555"},
        ),
        patch(
            "services.max_personal_service.send_max_personal_message",
            side_effect=lambda cid, text, **kw: max_sent.append(text) or {"status": "ok"},
        ),
        patch("time.sleep"),
    ):
        _run_campaign_thread(
            prompt="Здравствуйте, {имя}! Как сейчас чувствует себя кожа?",
            delay_sec=0.0,
            limit=1,
            target_phones=[phone],
            business_type="test",
            channel="max_personal",
            raw_mode=False,
            include_footer=True,
            cooldown_days=0,
        )

    assert len(max_sent) == 1
    assert "Если вы отказываетесь получать сообщения, напишите СТОП" not in max_sent[0]
    assert "📍" not in max_sent[0]

    with (
        patch("database.get_store", return_value=test_store),
        patch("services.campaign_manager.load_salon_clients", return_value=[client]),
        patch("services.campaign_manager.resolve_campaign_channel", return_value="whatsapp"),
        patch(
            "services.whatsapp_service.send_whatsapp_message",
            side_effect=lambda cid, text, **kw: wa_sent.append(text) or {"status": "success"},
        ),
        patch("time.sleep"),
    ):
        _run_campaign_thread(
            prompt="Здравствуйте, {имя}! Как сейчас чувствует себя кожа?",
            delay_sec=0.0,
            limit=1,
            target_phones=[phone],
            business_type="gladkaya",
            channel="whatsapp",
            raw_mode=False,
            include_footer=True,
            cooldown_days=0,
        )

    assert len(wa_sent) == 1
    assert "Если вы отказываетесь получать сообщения, напишите СТОП" in wa_sent[0]
    assert "📍" in wa_sent[0]


def test_campaign_30_day_cooldown_and_stage2_behavior(tmp_path):
    """Повторная рассылка Этапа 1 блокируется 30-дневным кулдауном, cooldown_days=0 и Этап 2 работают."""
    test_store = SQLiteStore(db_path=str(tmp_path / "cooldown.db"))
    phone = "79281115566"
    client = {"name": "Дарья", "phone": phone, "balance": "0", "notes": ""}
    sent_texts = []

    def _run_once(**kwargs):
        with (
            patch("database.get_store", return_value=test_store),
            patch("services.campaign_manager.load_salon_clients", return_value=[client]),
            patch("services.campaign_manager.resolve_campaign_channel", return_value="whatsapp"),
            patch(
                "services.whatsapp_service.send_whatsapp_message",
                side_effect=lambda cid, text, **kw: sent_texts.append(text) or {"status": "success"},
            ),
            patch("time.sleep"),
        ):
            _run_campaign_thread(
                prompt="Привет, {имя}!",
                delay_sec=0.0,
                limit=1,
                target_phones=[phone],
                business_type="gladkaya",
                channel="whatsapp",
                raw_mode=True,
                **kwargs,
            )

    # 1. Первая отправка Этапа 1
    _run_once()
    assert len(sent_texts) == 1

    # 2. Немедленный повтор с дефолтным кулдауном 30 дней — пропуск
    _run_once()
    assert len(sent_texts) == 1
    st = _get_campaign_state_for_tenant("gladkaya")
    assert any("кулдаун" in line.lower() for line in st["logs"])

    # 3. Явный cooldown_days=0 разрешает повтор
    _run_once(cooldown_days=0)
    assert len(sent_texts) == 2

    # 4. Этап 2 (only_unanswered=True) управляется min_hours_since_stage1, а не 30-дневным кулдауном
    sid = f"whatsapp_{phone}@c.us"
    sess_state = test_store.get_session_state(sid)
    sess_state["last_campaign_send"] = time.time() - 50 * 3600  # 50 часов назад
    test_store.save_session_state(sid, sess_state)
    _run_once(stage=2, only_unanswered=True, min_hours_since_stage1=48.0)
    assert len(sent_texts) == 3


def test_campaign_send_window_rules(tmp_path):
    """Окно отправки: будни 11:30–18:30 МСК; выходные и вечер/раннее утро отклоняются."""
    # Понедельник 21.12.2026
    assert is_within_campaign_send_window(datetime(2026, 12, 21, 11, 30, tzinfo=MSK_TZ)) is True
    assert is_within_campaign_send_window(datetime(2026, 12, 21, 12, 0, tzinfo=MSK_TZ)) is True
    assert is_within_campaign_send_window(datetime(2026, 12, 21, 18, 30, tzinfo=MSK_TZ)) is True
    assert is_within_campaign_send_window(datetime(2026, 12, 21, 10, 0, tzinfo=MSK_TZ)) is False
    assert is_within_campaign_send_window(datetime(2026, 12, 21, 19, 0, tzinfo=MSK_TZ)) is False
    # Суббота 19.12.2026 и воскресенье 20.12.2026
    assert is_within_campaign_send_window(datetime(2026, 12, 19, 13, 0, tzinfo=MSK_TZ)) is False
    assert is_within_campaign_send_window(datetime(2026, 12, 20, 13, 0, tzinfo=MSK_TZ)) is False

    test_store = SQLiteStore(db_path=str(tmp_path / "window.db"))
    with (
        patch("database.get_store", return_value=test_store),
        patch("core.utils.get_msk_now", return_value=datetime(2026, 12, 21, 21, 0, tzinfo=MSK_TZ)),
    ):
        res = launch_campaign_async(
            prompt="Привет",
            business_type="test",
            enforce_send_window=True,
        )
    assert res["status"] == "error"
    assert "11:30 до 18:30" in res["message"]


def test_default_test_tenant_template_is_care_first():
    """Дефолтный шаблон кабинета test (Александра) представляется Владимиром (ИИ) без промо-триггеров."""
    msg = generate_personalized_message_salon(
        {"name": "Ольга", "phone": "79281112233", "balance": "0"},
        prompt="",
        business_type="test",
        include_footer=False,
    )
    assert "Владимир" in msg
    assert "виртуальный ассистент" in msg.lower()
    assert "Александры" in msg
    assert "кожа" in msg.lower()
    assert "Поймала" not in msg
    assert "Специальное предложение" not in msg
    assert "🎁" not in msg


def test_winback_skill_seeds_and_migrates_without_resurrection(tmp_path):
    """winback_reactivation засевается в новые и существующие БД ровно один раз и не воскресает после удаления."""
    from services.reactivation.skills import _load_builtin_skill_file

    # 1. Свежая БД для test получает адаптированный годовой шаблон Александры
    fresh_store = SQLiteStore(db_path=str(tmp_path / "fresh_skills.db"))
    fresh_store.skills.ensure_default_seeds("test", _load_builtin_skill_file)
    skills = fresh_store.skills.list_skills("test")
    assert {s["id"] for s in skills} == {"winback_reactivation", "reactivation_choice", "reactivation_checkin"}
    wb = fresh_store.skills.get_skill("test", "winback_reactivation")
    assert wb is not None
    assert "Владимир" in wb["stage1_template"]
    assert "виртуальный ассистент" in wb["stage1_template"].lower()
    assert "Александры" in wb["stage1_template"]
    assert "Поймала" not in wb["stage1_template"]
    assert wb["stage2_template"] == ""
    assert "Забота вместо акций" in wb["content"]

    # 2. Существующая БД (где уже стоит seeded_v1) однократно получает winback_reactivation
    legacy_store = SQLiteStore(db_path=str(tmp_path / "legacy_skills.db"))
    with legacy_store.db.connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO reactivation_skills_meta (key, value) VALUES ('seeded_v1:gladkaya', '2026-01-01')"
        )
        conn.commit()
    legacy_store.skills.ensure_default_seeds("gladkaya", _load_builtin_skill_file)
    assert legacy_store.skills.get_skill("gladkaya", "winback_reactivation") is not None

    # 3. После удаления навык не воскресает
    assert legacy_store.skills.delete_skill("gladkaya", "winback_reactivation") is True
    legacy_store.skills.ensure_default_seeds("gladkaya", _load_builtin_skill_file)
    assert legacy_store.skills.get_skill("gladkaya", "winback_reactivation") is None


def test_reactivator_ui_wave_filters_and_care_first_option():
    """UI реактиватора поддерживает поиск по notes, фильтры волн и выбор winback_reactivation."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    js = (root / "static" / "js" / "crm" / "reactivator.js").read_text(encoding="utf-8")
    html = (root / "templates" / "crm" / "sections" / "reactivator.html").read_text(encoding="utf-8")
    layout = (root / "templates" / "crm" / "layout.html").read_text(encoding="utf-8")

    assert "c.notes || ''" in js
    assert "notes.includes(query)" in js
    assert "function setReactWaveFilter(" in js
    assert "🥇 В1" in js and "🥈 В2" in js and "🧊 Карантин" in js

    for expected in ('value="winback_reactivation"', 'data-wave="волна1"', 'data-wave="волна2"', 'data-wave="карантин"'):
        assert expected in html

    assert "reactivator.js?v=4.53.0" in layout

