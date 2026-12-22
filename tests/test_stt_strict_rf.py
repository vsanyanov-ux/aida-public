# -*- coding: utf-8 -*-
"""
tests/test_stt_strict_rf.py — Тесты строгого режима 152-ФЗ / медицинской тайны для голосовых сообщений (STT).
"""

import os
from unittest.mock import patch
from services.stt_service import is_strict_rf_stt, transcribe_audio


def test_is_strict_rf_stt_by_env():
    # 1. По умолчанию для обычного тенанта False
    with patch.dict(os.environ, {"STT_PROVIDER": "auto", "STT_FORCE_YANDEX": "false", "STT_ALLOW_FOREIGN": "true"}, clear=False):
        assert is_strict_rf_stt("gladkaya") is False

    # 2. Принудительный Yandex SpeechKit через STT_PROVIDER=yandex
    with patch.dict(os.environ, {"STT_PROVIDER": "yandex"}):
        assert is_strict_rf_stt("gladkaya") is True

    # 3. Принудительный через STT_FORCE_YANDEX=true
    with patch.dict(os.environ, {"STT_FORCE_YANDEX": "true", "STT_PROVIDER": "auto"}):
        assert is_strict_rf_stt("gladkaya") is True

    # 4. Запрет зарубежных шлюзов STT_ALLOW_FOREIGN=false
    with patch.dict(os.environ, {"STT_ALLOW_FOREIGN": "false", "STT_PROVIDER": "auto"}):
        assert is_strict_rf_stt("gladkaya") is True


def test_is_strict_rf_stt_for_medical_clinic():
    # Проверка ключевых слов медицинской организации в названии тенанта
    with patch.dict(os.environ, {"STT_PROVIDER": "auto", "STT_FORCE_YANDEX": "false", "STT_ALLOW_FOREIGN": "true"}):
        assert is_strict_rf_stt("med_clinic_rostov") is True
        assert is_strict_rf_stt("stomatology_center") is True
        assert is_strict_rf_stt("doctor_petrov") is True
        assert is_strict_rf_stt("gladkaya") is False


def test_transcribe_audio_strict_rf_routes_only_to_yandex():
    dummy_audio = b"OggS" + b"\x00" * 200

    with patch("services.stt_service.transcribe_audio_aitunnel") as mock_aitunnel, \
         patch("services.stt_service.transcribe_audio_yandex", return_value="Здравствуйте, хочу на прием") as mock_yandex:

        # Для медклиники Whisper (AI Tunnel) не должен даже вызываться
        result = transcribe_audio(dummy_audio, mime_type="audio/ogg", business_type="med_clinic_expert")

        assert result == "Здравствуйте, хочу на прием"
        mock_yandex.assert_called_once_with(dummy_audio, mime_type="audio/ogg")
        mock_aitunnel.assert_not_called()
