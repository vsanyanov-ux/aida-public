# -*- coding: utf-8 -*-
"""
Tests for System Doctor (core/doctor.py):
- MAX Platform checks: MAX Bot, MAX Personal Bridge, MAX Notifier
- Verification that WhatsApp and Telegram checks are absent
- Health score and JSON serialization
"""

import os
import sys
from unittest.mock import MagicMock, patch

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from core.doctor import (
    CheckResult,
    DoctorReport,
    check_ai_providers,
    check_max_platform,
    diagnose_system,
)


def test_diagnose_system_excludes_whatsapp_and_telegram():
    """Проверяет, что проверки WhatsApp и Telegram полностью исключены из System Doctor."""
    report = diagnose_system(project_root=PROJECT_ROOT)
    categories = {c.category for c in report.checks}
    names = {c.name.lower() for c in report.checks}

    assert "WhatsApp" not in categories
    assert "Telegram" not in categories
    for name in names:
        assert "whatsapp" not in name
        assert "telegram" not in name

    # Проверяем наличие всех категорий MAX
    max_checks = [c for c in report.checks if "MAX" in c.category or "MAX" in c.name]
    assert len(max_checks) >= 4

    categories_present = {c.category for c in report.checks}
    assert "MAX Platform" in categories_present
    assert "MAX Bot" in categories_present
    assert "MAX Personal" in categories_present
    assert "MAX Notifier" in categories_present


def test_check_max_platform_bot_and_notifier_mock():
    """Тестирует сценарий успешного ответа MAX API (/me) для Bot и Notifier."""
    fake_me_resp = b'{"user_id": 12345, "first_name": "TestBot", "username": "test_bot"}'

    mock_resp = MagicMock()
    mock_resp.status = 200
    mock_resp.read.return_value = fake_me_resp

    with patch("socket.socket") as mock_sock_cls, \
         patch("urllib.request.urlopen") as mock_urlopen, \
         patch.dict(os.environ, {
             "MAXBOT_TOKEN": "mock_bot_token",
             "MAX_NOTIFY_BOT_TOKEN": "mock_notify_token",
             "MAX_ADMIN_CHAT_IDS": "111222,333444"
         }):

        mock_sock = MagicMock()
        mock_sock_cls.return_value = mock_sock
        mock_urlopen.return_value.__enter__.return_value = mock_resp

        results = check_max_platform(project_root=PROJECT_ROOT)

        names = {r.name: r for r in results}
        assert "MAX Cloud API Endpoint Connectivity" in names
        assert names["MAX Cloud API Endpoint Connectivity"].passed is True

        assert "MAX Bot API Token & Connectivity" in names
        assert names["MAX Bot API Token & Connectivity"].passed is True
        assert "TestBot" in names["MAX Bot API Token & Connectivity"].detail

        assert "MAX Notifier Bot Token & Connectivity" in names
        assert names["MAX Notifier Bot Token & Connectivity"].passed is True

        assert "MAX Admin Alert Recipients" in names
        assert names["MAX Admin Alert Recipients"].passed is True
        assert "111222" in names["MAX Admin Alert Recipients"].detail


def test_check_ai_providers():
    """Тестирует проверку ключа AI Provider."""
    with patch.dict(os.environ, {"AITUNNEL_API_KEY": "sk-ait-test-key-123456"}):
        results = check_ai_providers()
        assert len(results) == 1
        assert results[0].passed is True
        assert results[0].category == "AI Provider"

    with patch.dict(os.environ, {"AITUNNEL_API_KEY": "", "DEEPSEEK_API_KEY": ""}):
        results = check_ai_providers()
        assert len(results) == 1
        assert results[0].passed is False
        assert results[0].severity == "CRITICAL"


def test_doctor_report_to_dict():
    """Тестирует корректную сериализацию отчета в JSON/dict."""
    rep = DoctorReport()
    rep.checks.append(CheckResult(
        category="MAX Platform",
        name="Test Check",
        passed=True,
        severity="INFO",
        detail="OK",
    ))
    rep.total_checks = 1
    rep.passed_checks = 1

    d = rep.to_dict()
    assert d["total_checks"] == 1
    assert d["passed_checks"] == 1
    assert d["health_score"] == 100.0
    assert len(d["checks"]) == 1
    assert d["checks"][0]["name"] == "Test Check"
