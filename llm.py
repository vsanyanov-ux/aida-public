# -*- coding: utf-8 -*-
"""
Фасад модуля LLM (обратная совместимость).
Реализация разделена на пакет `core.llm` (`types`, `prompts`, `mock`, `providers`, `parsing`).
"""

import logging

from core.llm.mock import generate_mock_response
from core.llm.parsing import (
    clean_response_text,
    extract_cancel_json,
    extract_order_json,
    extract_verbal_order_json,
)
from core.llm.prompts import (
    PROMPT_CACHE_TTL_SECONDS,
    PROMPTS_DIR,
    SYSTEM_PROMPTS,
    DynamicSystemPrompts,
    _prompt_cache,
    _prompt_cache_time,
    clear_prompt_cache,
    construct_effective_system_prompt,
    format_regulations_block,
    get_system_prompt,
    load_prompt_from_file,
)
from core.llm.providers import (
    DEEPSEEK_API_KEY,
    DEEPSEEK_API_URL,
    DEEPSEEK_MODEL,
    DEEPSEEK_USE_MESSAGES,
    LLM_PROVIDER,
    _send_deepseek_http_request,
    _send_yandex_http_request,
    async_call_llm,
    async_call_yandex_gpt,
    call_deepseek,
    call_llm,
    call_yandex_gpt,
    call_yandex_provider,
)
from core.llm.types import (
    LLMResponse,
    build_conversation_input,
    calculate_cost_usd,
    estimate_tokens,
    extract_text_from_llm_result,
    trim_history_by_tokens,
)

logger = logging.getLogger(__name__)

__all__ = [
    "PROMPTS_DIR",
    "_prompt_cache",
    "_prompt_cache_time",
    "PROMPT_CACHE_TTL_SECONDS",
    "load_prompt_from_file",
    "format_regulations_block",
    "get_system_prompt",
    "DynamicSystemPrompts",
    "SYSTEM_PROMPTS",
    "clear_prompt_cache",
    "LLM_PROVIDER",
    "DEEPSEEK_API_KEY",
    "DEEPSEEK_API_URL",
    "DEEPSEEK_MODEL",
    "DEEPSEEK_USE_MESSAGES",
    "build_conversation_input",
    "extract_text_from_llm_result",
    "calculate_cost_usd",
    "generate_mock_response",
    "LLMResponse",
    "estimate_tokens",
    "trim_history_by_tokens",
    "construct_effective_system_prompt",
    "_send_yandex_http_request",
    "call_yandex_provider",
    "_send_deepseek_http_request",
    "call_deepseek",
    "call_llm",
    "call_yandex_gpt",
    "async_call_llm",
    "async_call_yandex_gpt",
    "extract_order_json",
    "extract_cancel_json",
    "clean_response_text",
]
