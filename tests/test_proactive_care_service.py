from datetime import datetime
from unittest.mock import patch

from database import SQLiteStore
from services.cosmetic_reminder_service import (
    get_personalized_cosmetic_reminder_text,
    prepare_daily_proactive_drafts,
)
from services.proactive_care_service import (
    CREAM_LIFECYCLE_DAYS,
    SERUM_LIFECYCLE_DAYS,
    get_cosmetic_lifecycle_days,
    handle_proactive_draft_callback,
    parse_proactive_callback_data,
    sync_clients_to_cosmetic_purchases,
    sync_clients_to_visit_history,
)


def test_lifecycle_days_cream_and_serum():
    assert 90 <= CREAM_LIFECYCLE_DAYS <= 120
    assert 75 <= SERUM_LIFECYCLE_DAYS <= 90
    assert get_cosmetic_lifecycle_days("Ламеллярный крем Angiopharm", "cream") == CREAM_LIFECYCLE_DAYS
    assert get_cosmetic_lifecycle_days("AIVA Sensitive сыворотка", "cream") == SERUM_LIFECYCLE_DAYS
    assert get_cosmetic_lifecycle_days("Sesderma C-Vit флюид", "serum") == SERUM_LIFECYCLE_DAYS


def test_personalized_text_mentions_new_periods():
    serum_text = get_personalized_cosmetic_reminder_text("Ольга", "Антикуперозная сыворотка", "serum")
    assert "2,5–3 месяца" in serum_text
    assert "Баночка, скорее всего, уже подходит к концу" in serum_text

    cream_text = get_personalized_cosmetic_reminder_text("Валентина", "Крем Etimia с НУФ", "cream")
    assert "3–4 месяца" in cream_text
    assert "Баночка, скорее всего, уже подходит к концу" in cream_text


def test_sync_clients_and_approval_flow_to_max(tmp_path):
    test_db = str(tmp_path / "test_proactive.db")
    test_store = SQLiteStore(test_db)

    with test_store._get_conn() as conn:
        conn.execute(
            """
            INSERT INTO clients (name, phone, source, skin_profile, home_care)
            VALUES (?, ?, 'max_cards', ?, ?)
            """,
            (
                "Саянова Валентина",
                "79064210475",
                "Купероз на щеках, эритема.",
                "Терапия (03.04.2025): Дома: ламеллярный крем Angiopharm, антикуперозная сыворотка.",
            ),
        )
        conn.commit()

    added = sync_clients_to_cosmetic_purchases(test_store, business_type="gladkaya")
    assert added == 2
    # Повторный запуск не создает дубликатов
    assert sync_clients_to_cosmetic_purchases(test_store, business_type="gladkaya") == 0

    purchases = test_store.get_all_cosmetic_purchases(client_phone="79064210475")
    lifecycles = {p["product_name"]: p["lifecycle_days"] for p in purchases}
    assert lifecycles["ламеллярный крем Angiopharm"] == CREAM_LIFECYCLE_DAYS
    assert lifecycles["антикуперозная сыворотка"] == SERUM_LIFECYCLE_DAYS

    fake_now = datetime(2026, 12, 3, 12, 0, 0)
    with patch("services.cosmetic_reminder_service.store", test_store), \
         patch("services.cosmetic_reminder_service.get_msk_now", return_value=fake_now), \
         patch("services.maxbot_service.notify_admins_max", return_value=["13649703"]) as mock_max_notify:
        drafts_created = prepare_daily_proactive_drafts(target_date="2026-12-03", business_type="gladkaya", max_drafts=3)
        assert drafts_created >= 1
        assert mock_max_notify.call_count == drafts_created
        # Проверяем наличие inline-кнопок одобрения для бота-секретаря MAX
        markup = mock_max_notify.call_args_list[0].kwargs["reply_markup"]
        buttons = markup["inline_keyboard"][0]
        assert "Отправить в MAX" in buttons[0]["text"]
        assert buttons[0]["callback_data"].startswith("proactive_send_gladkaya_")
        parsed = parse_proactive_callback_data(buttons[0]["callback_data"])
        assert parsed == ("send", "gladkaya", 1)

    with test_store._get_conn() as conn:
        draft_rows = conn.execute("SELECT id, reminder_kind FROM proactive_reminder_drafts ORDER BY id ASC").fetchall()
    assert len(draft_rows) >= 1
    first_draft_id = draft_rows[0]["id"]

    # Одобряем первый черновик -> должна уйти отправка в MAX Personal и сохраниться история
    with patch("services.max_personal_service.send_max_personal_message") as mock_max:
        ok, msg = handle_proactive_draft_callback(test_store, draft_id=first_draft_id, action="send", business_type="gladkaya")
        assert ok is True
        assert "MAX" in msg
        assert mock_max.call_count == 1

    # Повторное нажатие на ту же кнопку не отправляет дубль и не шлет лишнее сообщение
    ok_again, msg_again = handle_proactive_draft_callback(test_store, draft_id=first_draft_id, action="send", business_type="gladkaya")
    assert ok_again is False
    assert msg_again == ""


def test_sync_clients_to_visit_history(tmp_path):
    test_db = str(tmp_path / "test_visits.db")
    test_store = SQLiteStore(test_db)

    with test_store._get_conn() as conn:
        conn.execute(
            """
            INSERT INTO clients (name, phone, source, skin_profile, home_care)
            VALUES (?, ?, 'max_cards', ?, ?)
            """,
            (
                "Кирилихина Анна",
                "79888946661",
                "Кожа тонкая, не загорает.",
                "РФ-лифтинг лица и шеи (23.05.26, 08.07.26). Азелаиновый пилинг (08.01.23).",
            ),
        )
        conn.commit()

    added = sync_clients_to_visit_history(test_store, business_type="gladkaya")
    assert added == 3
    # Повторный запуск не создает дубликаты
    assert sync_clients_to_visit_history(test_store, business_type="gladkaya") == 0

    with test_store._get_conn() as conn:
        rows = conn.execute(
            "SELECT service_name, booking_date, status, reminder_sent_24h, reminder_sent_noshow FROM bookings ORDER BY booking_date ASC"
        ).fetchall()
    assert len(rows) == 3
    assert rows[0]["booking_date"] == "2023-01-08"
    assert rows[-1]["booking_date"] == "2026-07-08"
    assert all(r["status"] == "completed" and r["reminder_sent_24h"] == 1 and r["reminder_sent_noshow"] == 1 for r in rows)


def test_filter_clinic_steps_and_old_purchase_text():
    from services.proactive_care_service import _extract_cosmetic_items_from_home_care

    items = _extract_cosmetic_items_from_home_care(
        "липосомальный гель холодного гидрирования 20 мин, маска Aknon 20 мин, крем Азелик"
    )
    assert items == ["крем Азелик"]

    old_text = get_personalized_cosmetic_reminder_text("Ирина", "крем Азелик", "cream", days_passed=700)
    assert "Ранее мы подбирали вам крем Азелик" in old_text
    assert "3–4 месяца назад" not in old_text
