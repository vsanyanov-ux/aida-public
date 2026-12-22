from unittest.mock import MagicMock, patch

from core.llm_router import execute_model_request
from llm import clean_response_text, extract_text_from_llm_result


def test_extract_text_rejects_reasoning_when_content_empty():
    payload = {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": "",
                    "reasoning": "Мы сейчас находимся в процессе диалога. Клиент просит записать...",
                }
            }
        ]
    }
    assert extract_text_from_llm_result(payload) == ""


def test_extract_text_rejects_reasoning_content_when_content_none():
    payload = {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": None,
                    "reasoning_content": "Внутренние размышления модели...",
                }
            }
        ]
    }
    assert extract_text_from_llm_result(payload) == ""


def test_extract_text_returns_content_when_both_present():
    payload = {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": "Владимир, записала вас на жёлтый пилинг завтра в 11:00.",
                    "reasoning": "Внутренние размышления...",
                }
            }
        ]
    }
    assert (
        extract_text_from_llm_result(payload)
        == "Владимир, записала вас на жёлтый пилинг завтра в 11:00."
    )


def test_clean_response_text_strips_think_and_thought_tags():
    raw = "<think>Нужно проверить свободные окна.\n11:00 свободно.</think>\n\nЗаписала вас на 11:00!"
    assert clean_response_text(raw) == "Записала вас на 11:00!"

    raw_thought = "<thought>Размышления</thought>Добрый день!"
    assert clean_response_text(raw_thought) == "Добрый день!"

    raw_unclosed = "Добрый день!\n<think>Незакрытый блок мыслей"
    assert clean_response_text(raw_unclosed) == "Добрый день!"


def test_llm_router_rejects_reasoning_only_response():
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": "",
                    "reasoning": "Секретные размышления модели",
                }
            }
        ],
        "usage": {"prompt_tokens": 100, "completion_tokens": 50},
    }

    with patch("core.llm_router.httpx.Client") as mock_client_cls:
        mock_client = mock_client_cls.return_value.__enter__.return_value
        mock_client.post.return_value = mock_resp

        res = execute_model_request(
            api_key="test-key",
            base_url="https://api.aitunnel.ru/v1",
            model_name="deepseek-v4-flash",
            payload_messages=[{"role": "user", "content": "Привет"}],
        )

    assert res["success"] is False
    assert res["text"] == ""
    assert "reasoning" in res["error"].lower()


def test_clean_response_text_strips_special_tokens_and_service_comments():
    # Ситуация из боевого инцидента: специальный токен BOS + служебный комментарий модели
    raw = (
        "< | begin_of_sentence | ># Комментарий: Пользователь хочет записаться на процедуру. Передаю управление ассистенту.\n\n"
        "Здравствуйте! ✨\n\n"
        "Отличный выбор! Желтый (ретиноловый) пилинг — это золотой стандарт омоложения."
    )
    cleaned = clean_response_text(raw)
    assert "< | begin_of_sentence | >" not in cleaned
    assert "Комментарий:" not in cleaned
    assert "Передаю управление ассистенту" not in cleaned
    assert cleaned.startswith("Здравствуйте! ✨")

    # Варианты токенов DeepSeek/Qwen/ChatML
    raw_variations = [
        "<|begin_of_sentence|># Пояснение: Передаю управление\nОтличный выбор!",
        "<｜begin of sentence｜>### Комментарий: Клиент согласен\nПодскажите дату.",
        "<|im_start|>assistant\n# Примечание: ответ клиенту\nЖдем вас в салоне!<|im_end|>",
    ]
    for r in raw_variations:
        c = clean_response_text(r)
        assert "begin" not in c
        assert "im_start" not in c
        assert "Пояснение" not in c
        assert "Комментарий" not in c
        assert "Примечание" not in c


def test_handover_unpause_turn_flow_and_no_greeting_leak():
    import pytest
    import asyncio
    from database import get_store
    from services.dialog_engine import process_dialog_turn

    store = get_store("test")
    session_id = "test_handover_alexandra_turn"
    store.clear_session(session_id)

    # 1. Заполняем историю до момента передачи управления
    store.save_session_messages(
        session_id,
        [
            {"role": "user", "text": "Позовите Александру"},
            {"role": "assistant", "text": "Обязательно передал ваше сообщение лично Александре! 🌸"},
            {"role": "assistant", "text": "Чем могу помочь? Я Александра."},
            {"role": "user", "text": "Я хочу записаться на процедуру. Желтый пилинг"},
            {"role": "assistant", "text": "Отлично. Сейчас мой ассистент вас запишет."},
        ],
    )

    fake_llm_reply = (
        "< | begin_of_sentence | ># Комментарий: Пользователь хочет записаться на процедуру. Передаю управление ассистенту.\n\n"
        "Здравствуйте! ✨\n\n"
        "Отличный выбор! Желтый (ретиноловый) пилинг — это золотой стандарт омоложения. "
        "Подскажите, на какой день и время вам было бы удобно прийти?"
    )

    async def _run():
        with patch("services.dialog_engine.call_yandex_gpt", return_value=fake_llm_reply):
            unpause_text = (
                "<system_feedback>Мастер только что ответил клиенту Клиент: \"Отлично. Сейчас мой ассистент вас запишет.\". "
                "Управление диалогом передано вам. НЕ здоровайтесь заново и сразу предложите целевое действие.</system_feedback>"
            )
            return await process_dialog_turn(
                session_id=session_id,
                user_message=unpause_text,
                business_type="test",
                channel="max_personal",
                chat_id="test_chat_123",
                client_name="Клиент",
                is_unpause_trigger=True,
            )

    res = asyncio.run(_run())

    # Проверяем, что служебная запись и повторное приветствие удалены из ответа
    assert "< | begin_of_sentence | >" not in res.reply_text
    assert "Комментарий:" not in res.reply_text
    assert "Передаю управление ассистенту" not in res.reply_text
    assert not res.reply_text.startswith("Здравствуйте")
    assert res.reply_text.startswith("Отличный выбор! Желтый (ретиноловый) пилинг")

    # Проверяем, что <system_feedback> не попал в БД, а финальный ответ ассистента сохранен
    final_msgs = store.get_session_messages(session_id)
    assert not any("<system_feedback>" in str(m.get("text", "")) for m in final_msgs)
    assert final_msgs[-1]["role"] == "assistant"
    assert "Отличный выбор!" in final_msgs[-1]["text"]

    store.clear_session(session_id)
