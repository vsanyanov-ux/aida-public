# -*- coding: utf-8 -*-
"""Тесты кросс-провайдерного Fallback: AI-Tunnel -> RouterAI (DeepSeek V4 Flash) -> Qwen."""

from unittest.mock import patch

from core.llm.providers import call_llm
from core.llm.types import LLMResponse


def test_call_llm_falls_back_to_routerai_on_deepseek_error(monkeypatch):
    """При ошибке основного шлюза (AI-Tunnel) call_llm переключается на RouterAI (deepseek/deepseek-v4-flash)."""
    monkeypatch.setenv("LLM_PROVIDER", "deepseek")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-aitun-broken")
    monkeypatch.setenv("ROUTERAI_API_KEY", "sk-routerai-valid")
    monkeypatch.delenv("ROUTERAI_API_URL", raising=False)
    monkeypatch.delenv("ROUTERAI_MODEL", raising=False)

    captured_calls = []

    def fake_execute_model_request(api_key, base_url, model_name, payload_messages, timeout_sec=8.0, temperature=0.3):
        captured_calls.append((api_key, base_url, model_name))
        return {
            "success": True,
            "model": model_name,
            "text": "Здравствуйте! Чем могу помочь?",
            "input_tokens": 120,
            "output_tokens": 15,
            "elapsed_sec": 0.42,
            "cost_rub": 0.01,
        }

    with (
        patch("core.llm.providers.call_deepseek", return_value=LLMResponse("Ошибка DeepSeek: 401", 0, 0)),
        patch("core.llm_router.execute_model_request", side_effect=fake_execute_model_request),
        patch("core.llm.providers.construct_effective_system_prompt", return_value="System prompt"),
        patch("core.adk_callbacks.apply_response_guardrail", side_effect=lambda txt, *_a, **_kw: txt),
    ):
        res = call_llm("dummy", "dummy", [{"role": "user", "text": "Привет"}], business_type="test", session_id="s1")

    assert str(res) == "Здравствуйте! Чем могу помочь?"
    assert len(captured_calls) == 1
    assert captured_calls[0] == ("sk-routerai-valid", "https://routerai.ru/api/v1", "deepseek/deepseek-v4-flash")


def test_call_llm_falls_back_to_qwen_if_routerai_fails(monkeypatch):
    """Если RouterAI тоже недоступен, каскад продолжает попытку через AI-Tunnel Qwen."""
    monkeypatch.setenv("LLM_PROVIDER", "deepseek")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-aitun-valid")
    monkeypatch.setenv("ROUTERAI_API_KEY", "sk-routerai-broken")

    captured_calls = []

    def fake_execute_model_request(api_key, base_url, model_name, payload_messages, timeout_sec=8.0, temperature=0.3):
        captured_calls.append((api_key, base_url, model_name))
        if "routerai.ru" in base_url:
            return {"success": False, "model": model_name, "text": "", "input_tokens": 0, "output_tokens": 0, "elapsed_sec": 0.1, "cost_rub": 0.0}
        return {
            "success": True,
            "model": model_name,
            "text": "Ответ от Qwen",
            "input_tokens": 100,
            "output_tokens": 10,
            "elapsed_sec": 0.5,
            "cost_rub": 0.02,
        }

    with (
        patch("core.llm.providers.call_deepseek", side_effect=RuntimeError("network error")),
        patch("core.llm_router.execute_model_request", side_effect=fake_execute_model_request),
        patch("core.llm.providers.construct_effective_system_prompt", return_value="System prompt"),
    ):
        res = call_llm("dummy", "dummy", [{"role": "user", "text": "Привет"}], business_type="test", session_id="s2")

    assert str(res) == "Ответ от Qwen"
    assert len(captured_calls) == 2
    assert "routerai.ru" in captured_calls[0][1]
    assert "aitunnel.ru" in captured_calls[1][1]


def test_call_llm_returns_unavailable_when_all_fallbacks_fail(monkeypatch):
    """Когда недоступны и основной шлюз, и все fallback-уровни, возвращается стандартная ошибка."""
    monkeypatch.setenv("LLM_PROVIDER", "deepseek")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-aitun-broken")
    monkeypatch.setenv("ROUTERAI_API_KEY", "")

    with (
        patch("core.llm.providers.call_deepseek", return_value=LLMResponse("Ошибка DeepSeek: 401", 0, 0)),
        patch(
            "core.llm_router.execute_model_request",
            return_value={"success": False, "model": "qwen", "text": "", "input_tokens": 0, "output_tokens": 0, "elapsed_sec": 0.1, "cost_rub": 0.0},
        ),
        patch("core.llm.providers.construct_effective_system_prompt", return_value="System prompt"),
    ):
        res = call_llm("dummy", "dummy", [{"role": "user", "text": "Привет"}], business_type="test", session_id="s3")

    assert str(res) == "Ошибка: Сервис временно недоступен. Попробуйте позже."
