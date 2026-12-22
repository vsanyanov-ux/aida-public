"""
Модуль core/llm_router.py — Умный двухуровневый роутер LLM с автоматическим Fallback-каскадом.
Архитектура "DeepSeek-First": DeepSeek V4 Flash в качестве основной интеллектуальной и быстрой модели, Qwen в качестве надежного каскадного резерва (Fallback).
"""

import os
import re
import json
import time
import logging
import httpx
from typing import List, Dict, Any, Optional, Tuple

logger = logging.getLogger("core.llm_router")

# Конфигурация доступных моделей AI-Tunnel с точными ID и тарифами (руб за 1М токенов)
AVAILABLE_MODELS = {
    "deepseek-v4-flash": {
        "name": "DeepSeek V4 Flash",
        "input_cost_per_1m_rub": 3.36,
        "output_cost_per_1m_rub": 33.6,
        "family": "deepseek",
        "description": "Легкая и умная версия V4 1M контекста — молниеносная и эмпатичная основная модель"
    },
    "qwen3.7-flash": {
        "name": "Qwen 3.7 Flash",
        "input_cost_per_1m_rub": 1.20,
        "output_cost_per_1m_rub": 26.0,
        "family": "qwen",
        "description": "Сверхдешевая (1.2 ₽ ввод) модель 1M контекста — надежный резерв Уровня 1"
    },
    "deepseek-v4-pro": {
        "name": "DeepSeek V4 Pro",
        "input_cost_per_1m_rub": 34.8,
        "output_cost_per_1m_rub": 348.0,
        "family": "deepseek",
        "description": "Флагманский открытый ризонер 1M контекста — тяжелый резерв Уровня 2"
    },
    "qwen3.7-plus": {
        "name": "Qwen 3.7 Plus",
        "input_cost_per_1m_rub": 12.8,
        "output_cost_per_1m_rub": 256.0,
        "family": "qwen",
        "description": "Флагманский агентный reasoning для сложных задач — резерв Уровня 2"
    }
}

# Дефолтная матрица роутинга "DeepSeek-First":
# Уровень 1: Primary = deepseek-v4-flash (3.36 ₽) ➡️ Fallback = qwen3.7-flash (1.2 ₽)
# Уровень 2: Primary = deepseek-v4-flash (3.36 ₽) ➡️ Fallback = qwen3.7-plus (12.8 ₽)
DEFAULT_ROUTER_CONFIG = {
    "enabled": True,
    "tier1_routine": {
        "primary": "deepseek-v4-flash",
        "fallback": "qwen3.7-flash",
        "timeout_seconds": 30.0
    },
    "tier2_complex": {
        "primary": "deepseek-v4-flash",
        "fallback": "qwen3.7-plus",
        "timeout_seconds": 45.0
    }
}

_ACTIVE_ROUTER_CONFIG = dict(DEFAULT_ROUTER_CONFIG)

ROUTER_METRICS = {
    "tier1_requests": 0,
    "tier2_requests": 0,
    "tier1_fallbacks": 0,
    "tier2_fallbacks": 0,
    "last_failover_timestamp": None,
    "last_failover_reason": None
}


def get_router_config() -> dict:
    return _ACTIVE_ROUTER_CONFIG


def update_router_config(new_config: dict) -> dict:
    global _ACTIVE_ROUTER_CONFIG
    if "enabled" in new_config:
        _ACTIVE_ROUTER_CONFIG["enabled"] = bool(new_config["enabled"])
    if "tier1_routine" in new_config:
        _ACTIVE_ROUTER_CONFIG["tier1_routine"].update(new_config["tier1_routine"])
    if "tier2_complex" in new_config:
        _ACTIVE_ROUTER_CONFIG["tier2_complex"].update(new_config["tier2_complex"])
    logger.info(f"Router config updated: {_ACTIVE_ROUTER_CONFIG}")
    return _ACTIVE_ROUTER_CONFIG


def get_router_metrics() -> dict:
    total = ROUTER_METRICS["tier1_requests"] + ROUTER_METRICS["tier2_requests"]
    t1_pct = round((ROUTER_METRICS["tier1_requests"] / total * 100), 1) if total > 0 else 0
    t2_pct = round((ROUTER_METRICS["tier2_requests"] / total * 100), 1) if total > 0 else 0
    return {
        **ROUTER_METRICS,
        "total_requests": total,
        "tier1_percentage": t1_pct,
        "tier2_percentage": t2_pct,
        "available_models": AVAILABLE_MODELS
    }


def classify_message_complexity(message_text: str, history_len: int = 0) -> str:
    if not message_text:
        return "tier1_routine"

    text = message_text.lower().strip()
    complex_triggers = [
        "претензи", "верните деньг", "жалоб", "ужасн", "плохо", "недовол",
        "дорого", "скидк", "торг", "уступ", "дешевле", "почему так",
        "осложнен", "аллерги", "ожог", "воспален", "врач", "дерматолог",
        "передумал", "отменит", "скандал", "суд", "роспотребнадзор"
    ]

    for trigger in complex_triggers:
        if trigger in text:
            return "tier2_complex"

    word_count = len(text.split())
    if word_count > 45 or (history_len > 8 and word_count > 25):
        return "tier2_complex"

    return "tier1_routine"


def calculate_cost_rub(model_name: str, input_tokens: int, output_tokens: int) -> float:
    model_info = AVAILABLE_MODELS.get(model_name, AVAILABLE_MODELS["deepseek-v4-flash"])
    in_cost = (input_tokens / 1_000_000.0) * model_info["input_cost_per_1m_rub"]
    out_cost = (output_tokens / 1_000_000.0) * model_info["output_cost_per_1m_rub"]
    return round(in_cost + out_cost, 4)


def execute_model_request(
    api_key: str,
    base_url: str,
    model_name: str,
    payload_messages: list,
    timeout_sec: float = 8.0,
    temperature: float = 0.3
) -> Dict[str, Any]:
    start_t = time.perf_counter()
    url = f"{base_url.rstrip('/')}/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key.strip()}",
        "Content-Type": "application/json"
    }
    body = {
        "model": model_name,
        "messages": payload_messages,
        "temperature": temperature,
        "max_tokens": 3500
    }

    try:
        timeout_config = httpx.Timeout(timeout_sec, connect=20.0, read=timeout_sec, write=20.0)
        with httpx.Client(timeout=timeout_config) as client:
            resp = client.post(url, headers=headers, json=body, timeout=timeout_config)
            elapsed_sec = round(time.perf_counter() - start_t, 3)

            if resp.status_code == 200:
                data = resp.json()
                choice = data.get("choices", [{}])[0]
                msg = choice.get("message", {})
                content = (msg.get("content") or "").strip()
                if not content:
                    # Не отдаём внутренний reasoning клиенту — считаем ответ пустым/неуспешным для фолбэка
                    has_reasoning = bool(msg.get("reasoning") or msg.get("reasoning_content"))
                    err_msg = "Empty content (reasoning only)" if has_reasoning else "Empty content from model"
                    logger.warning(f"[LLM Router] Модель {model_name} вернула пустой content ({err_msg}).")
                    return {
                        "success": False,
                        "model": model_name,
                        "text": "",
                        "input_tokens": 0,
                        "output_tokens": 0,
                        "elapsed_sec": elapsed_sec,
                        "cost_rub": 0.0,
                        "error": err_msg
                    }

                usage = data.get("usage", {})
                in_tok = usage.get("prompt_tokens", 0)
                out_tok = usage.get("completion_tokens", 0)
                cost_rub = calculate_cost_rub(model_name, in_tok, out_tok)

                return {
                    "success": True,
                    "model": model_name,
                    "text": content,
                    "input_tokens": in_tok,
                    "output_tokens": out_tok,
                    "elapsed_sec": elapsed_sec,
                    "cost_rub": cost_rub,
                    "error": None
                }
            else:
                return {
                    "success": False,
                    "model": model_name,
                    "text": "",
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "elapsed_sec": elapsed_sec,
                    "cost_rub": 0.0,
                    "error": f"HTTP {resp.status_code}: {resp.text[:200]}"
                }
    except Exception as e:
        elapsed_sec = round(time.perf_counter() - start_t, 3)
        return {
            "success": False,
            "model": model_name,
            "text": "",
            "input_tokens": 0,
            "output_tokens": 0,
            "elapsed_sec": elapsed_sec,
            "cost_rub": 0.0,
            "error": str(e)
        }


def call_with_smart_routing(
    api_key: str,
    base_url: str,
    payload_messages: list,
    last_user_message: str = "",
    history_len: int = 0
) -> Tuple[Dict[str, Any], str, bool]:
    cfg = get_router_config()
    tier = classify_message_complexity(last_user_message, history_len)
    tier_cfg = cfg.get(tier, cfg["tier1_routine"])

    primary_model = tier_cfg["primary"]
    fallback_model = tier_cfg["fallback"]
    timeout_sec = tier_cfg.get("timeout_seconds", 8.0)

    if tier == "tier1_routine":
        ROUTER_METRICS["tier1_requests"] += 1
    else:
        ROUTER_METRICS["tier2_requests"] += 1

    logger.info(f"[SmartRouter] Level={tier}, Try Primary={primary_model}")
    res = execute_model_request(api_key, base_url, primary_model, payload_messages, timeout_sec=timeout_sec)

    if res["success"] and res["text"].strip():
        return res, tier, False

    logger.warning(
        f"[SmartRouter FAILOVER] Primary model {primary_model} failed ({res.get('error')}). "
        f"Activating Fallback={fallback_model}!"
    )
    if tier == "tier1_routine":
        ROUTER_METRICS["tier1_fallbacks"] += 1
    else:
        ROUTER_METRICS["tier2_fallbacks"] += 1

    ROUTER_METRICS["last_failover_timestamp"] = time.strftime("%Y-%m-%d %H:%M:%S")
    ROUTER_METRICS["last_failover_reason"] = f"{primary_model} error: {res.get('error')}"

    fallback_res = execute_model_request(
        api_key, base_url, fallback_model, payload_messages, timeout_sec=timeout_sec + 4.0
    )

    return fallback_res, tier, True
