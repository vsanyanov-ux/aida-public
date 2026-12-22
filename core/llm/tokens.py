"""Токенизация и обрезка истории диалога."""

import logging

logger = logging.getLogger(__name__)


def estimate_tokens(text: str) -> int:
    """
    Грубая оценка количества токенов для русскоязычного текста
    (в среднем 3.5 символа на токен).
    """
    if not text:
        return 0
    return len(text) // 3 + 5


def trim_history_by_tokens(history: list, max_tokens: int = 2500) -> list:
    """
    Обрезает историю сообщений с конца, чтобы суммарный размер сообщений
    в токенах не превышал max_tokens.
    """
    trimmed = []
    total_tokens = 0
    for msg in reversed(history):
        text = msg.get("text", "")
        tokens = estimate_tokens(text) + 10  # 10 токенов запас на служебную разметку
        if total_tokens + tokens > max_tokens:
            break
        trimmed.append(msg)
        total_tokens += tokens
    return list(reversed(trimmed))