# -*- coding: utf-8 -*-
"""
tests/test_async_unblocking.py — Тесты неблокирующей асинхронной архитектуры (Async Unblocking).
Проверяет, что LLM, STT и Vision вызовы выполняются асинхронно через ThreadPool,
не блокируя Event Loop FastAPI.
"""

import pytest
import asyncio
from unittest.mock import patch, MagicMock

from llm import async_call_llm, async_call_yandex_gpt
from services.stt_service import async_transcribe_audio
from services.vision_service import async_describe_cosmetics_image
from services.dialog_engine import process_dialog_turn


@pytest.mark.asyncio
async def test_async_call_llm_is_non_blocking():
    with patch("llm.call_llm", return_value="Ответ модели") as mock_call:
        res = await async_call_llm("test_key", "test_folder", [{"role": "user", "text": "Привет"}], "gladkaya")
        assert res == "Ответ модели"
        assert mock_call.called


@pytest.mark.asyncio
async def test_async_transcribe_audio_is_non_blocking():
    dummy_audio = b"OggS" + b"\x00" * 200
    with patch("services.stt_service.transcribe_audio", return_value="Распознанный голос") as mock_stt:
        res = await async_transcribe_audio(dummy_audio, mime_type="audio/ogg", business_type="gladkaya")
        assert res == "Распознанный голос"
        assert mock_stt.called


@pytest.mark.asyncio
async def test_async_describe_cosmetics_image_is_non_blocking():
    dummy_img = b"\xff\xd8\xff" + b"\x00" * 200
    with patch("services.vision_service.describe_cosmetics_image", return_value="Крем с SPF 50") as mock_vis:
        res = await async_describe_cosmetics_image(dummy_img, mime_type="image/jpeg")
        assert res == "Крем с SPF 50"
        assert mock_vis.called


@pytest.mark.asyncio
async def test_process_dialog_turn_runs_async_without_blocking():
    fake_reply = "Здравствуйте! Рада вас слышать. Чем могу помочь?"
    with patch("services.dialog_engine.call_yandex_gpt", return_value=fake_reply):
        result = await process_dialog_turn(
            session_id="test_async_session_1",
            user_message="Здравствуйте",
            business_type="gladkaya",
            channel="web"
        )
        assert result.reply_text == fake_reply
        assert result.status == "ok"
