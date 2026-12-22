# -*- coding: utf-8 -*-
"""
tests/test_deepseek_handover_summary.py — Проверка формирования выжимки диалога через DeepSeek.
"""

import pytest
import os
from unittest.mock import patch, MagicMock
from services.dialog_summary_service import (
    format_recent_dialog_context,
    generate_handover_summary_deepseek,
)

def test_format_recent_dialog_context():
    hist = [
        {"role": "user", "text": "Здравствуйте! Сколько стоит чистка?"},
        {"role": "assistant", "text": "Здравствуйте! Чистка стоит 3000 руб."},
        {"role": "user", "text": "А пилинг?"},
        {"role": "assistant", "text": "Пилинг от 2500 руб."}
    ]
    formatted = format_recent_dialog_context(hist, "Переведи на человека", "Перевожу", max_turns=4)
    assert "Клиент:" in formatted
    assert "ИИ:" in formatted
    assert "Переведи на человека" in formatted

def test_transfer_tag_is_stripped_from_context():
    hist = [
        {"role": "user", "text": "Переведите на мастеров."},
        {"role": "assistant", "text": "Конечно, передаю ваш диалог Александре! [TRANSFER_TO_HUMAN]"}
    ]
    formatted = format_recent_dialog_context(hist, "Переведите на мастеров.", "Передаю [TRANSFER_TO_HUMAN]", max_turns=4)
    assert "[TRANSFER_TO_HUMAN]" not in formatted
    assert "TRANSFER" not in formatted
    assert "Александре!" in formatted

def test_single_message_handover():
    # Если клиент сразу написал "позови мастера", DeepSeek не тратит токены, а выдает понятную заглушку
    summary, recent = generate_handover_summary_deepseek(
        history=[],
        user_message="Позовите мастера срочно",
        ai_reply="Передаю",
        client_name="Анна"
    )
    assert "Клиент сразу запросил" in summary
    assert "Позовите мастера срочно" in summary

@patch.dict(os.environ, {"DEEPSEEK_API_KEY": "sk-test-valid-key-12345"})
@patch("services.dialog_summary_service.requests.post")
def test_deepseek_summary_success(mock_post):
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": "Клиентка Анна интересуется чисткой и пилингом, обсуждали цены. Попросила мастера Александру, запись не оформлена."
                }
            }
        ]
    }
    mock_post.return_value = mock_resp

    hist = [
        {"role": "user", "text": "Здравствуйте! Сколько стоит чистка лица?"},
        {"role": "assistant", "text": "Здравствуйте! Чистка стоит 3000 руб."}
    ]
    summary, recent = generate_handover_summary_deepseek(
        history=hist,
        user_message="Позовите мастера Александру",
        ai_reply="Передаю",
        client_name="Анна"
    )

    assert "Клиентка Анна интересуется" in summary
    assert "чисткой" in summary
    assert mock_post.called


def test_no_duplicate_turns_in_context():
    # Проверка, что при наличии последней пары в истории она не дублируется повторно
    hist = [
        {"role": "user", "text": "Переведи танда майстера."},
        {"role": "assistant", "text": "Конечно, передаю ваш диалог Александре. 🌸"}
    ]
    formatted = format_recent_dialog_context(
        history=hist,
        current_user_msg="Переведи танда майстера.",
        current_ai_reply="Конечно, передаю ваш диалог Александре. 🌸",
        max_turns=4
    )
    # Сообщение клиента и ответ ИИ должны встретиться РОВНО один раз, без дублирования
    assert formatted.count("Переведи танда майстера.") == 1
    assert formatted.count("Конечно, передаю ваш диалог Александре") == 1


def test_max_inline_keyboard_attachments_structure():
    from services.maxbot_service import _build_max_attachments_from_reply_markup
    markup = {
        "inline_keyboard": [
            [{"text": "▶️ Включить ИИ обратно", "callback_data": "unpause_max_13649703"}]
        ]
    }
    attachments = _build_max_attachments_from_reply_markup(markup)
    assert len(attachments) == 1
    assert attachments[0]["type"] == "inline_keyboard"
    btn = attachments[0]["payload"]["buttons"][0][0]
    assert btn["type"] == "callback"
    assert btn["text"] == "▶️ Включить ИИ обратно"
    assert btn["payload"] == "unpause_max_13649703"

