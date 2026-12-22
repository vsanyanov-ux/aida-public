# -*- coding: utf-8 -*-
"""Базовые типы, подсчёт токенов/стоимости и извлечение текста из ответов LLM."""

import json
import os


class LLMResponse(str):
    """
    Подкласс str для передачи количества токенов вместе с текстом ответа.
    """

    def __new__(
        cls,
        content: str,
        input_tokens: int = 0,
        output_tokens: int = 0,
        constructed_prompt: str = None,
    ):
        obj = super().__new__(cls, content)
        obj.input_tokens = input_tokens
        obj.output_tokens = output_tokens
        obj.constructed_prompt = constructed_prompt
        return obj


def estimate_tokens(text: str) -> int:
    """Грубая оценка количества токенов для русскоязычного текста (~3.5 символа на токен)."""
    return len(text) // 3 + 5


def trim_history_by_tokens(history: list, max_tokens: int = 2500) -> list:
    """
    Обрезает историю сообщений с конца, чтобы суммарный размер сообщений в токенах
    не превышал max_tokens.
    """
    trimmed = []
    total_tokens = 0
    for msg in reversed(history):
        text = msg.get("text", "")
        tokens = estimate_tokens(text) + 10
        if total_tokens + tokens > max_tokens:
            break
        trimmed.append(msg)
        total_tokens += tokens
    return list(reversed(trimmed))


def build_conversation_input(prompt: str, history: list) -> str:
    conversation = [f"### Системное сообщение:\n{prompt.strip()}"]
    for msg in history:
        role = "Пользователь" if msg.get("role") == "user" else "Ассистент"
        text = msg.get("text", "").strip() or "..."
        conversation.append(f"\n### {role}:\n{text}")
    return "\n".join(conversation)


def extract_text_from_llm_result(result: dict, logger=None) -> str:
    if isinstance(result, str):
        return result
    if not isinstance(result, dict):
        return str(result)

    if "text" in result and isinstance(result["text"], str):
        return result["text"]
    if "output" in result and isinstance(result["output"], str):
        return result["output"]
    if "message" in result:
        message = result["message"]
        if isinstance(message, dict):
            for key in ("text", "content", "output"):
                if key in message and isinstance(message[key], str):
                    return message[key]
        if isinstance(message, str):
            return message
    if "choices" in result and isinstance(result["choices"], list) and result["choices"]:
        choice = result["choices"][0]
        if isinstance(choice, dict):
            for key in ("text", "message", "content", "output"):
                if key in choice and isinstance(choice[key], str):
                    return choice[key]
            if "message" in choice and isinstance(choice["message"], dict):
                for key in ("text", "content"):
                    if key in choice["message"] and isinstance(choice["message"][key], str) and choice["message"][key]:
                        return choice["message"][key]
                if (choice["message"].get("reasoning") or choice["message"].get("reasoning_content")) and logger:
                    logger.warning("LLM вернула пустой content (только reasoning). Отбрасываем размышления, чтобы не допустить утечки клиенту.")
                return ""
    if "result" in result:
        return extract_text_from_llm_result(result["result"], logger=logger)
    return json.dumps(result, ensure_ascii=False)


def calculate_cost_usd(model_name: str, input_tokens: int, output_tokens: int) -> tuple[float, float]:
    """Calculate LLM cost directly in USD using model-specific pricing."""
    from metrics import calculate_cost_rub

    usd_rate = float(os.getenv("USD_TO_RUB_RATE", 74.77))
    input_cost_rub, output_cost_rub = calculate_cost_rub(model_name, input_tokens, output_tokens)
    return input_cost_rub / usd_rate, output_cost_rub / usd_rate
