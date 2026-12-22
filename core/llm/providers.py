# -*- coding: utf-8 -*-
"""Провайдеры LLM (YandexGPT, DeepSeek, Smart Fallback через AI-Tunnel) и Phoenix-трейсинг."""

import asyncio
import json
import logging
import os
import sys
import requests

from core.llm.mock import generate_mock_response
from core.llm.prompts import construct_effective_system_prompt
from core.llm.types import (
    LLMResponse,
    build_conversation_input,
    calculate_cost_usd,
    extract_text_from_llm_result,
)

logger = logging.getLogger("llm")

LLM_PROVIDER = os.getenv("LLM_PROVIDER", "yandex").strip().lower()
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "").strip()
DEEPSEEK_API_URL = os.getenv("DEEPSEEK_API_URL", "https://api.aitunnel.ru/v1/chat/completions").strip()
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-v4-flash").strip()
DEEPSEEK_USE_MESSAGES = os.getenv("DEEPSEEK_USE_MESSAGES", "true").strip().lower() in ("1", "true", "yes")


def _facade_attr(name: str, default_obj):
    llm_mod = sys.modules.get("llm")
    if llm_mod is not None and hasattr(llm_mod, name):
        return getattr(llm_mod, name)
    return default_obj


def _send_yandex_http_request(url: str, headers: dict, payload: dict) -> tuple[bool, str, int, int]:
    """Выполняет сетевой запрос к YandexGPT и парсит результат."""
    response = requests.post(url, headers=headers, json=payload, timeout=15)
    if response.status_code == 200:
        result = response.json()
        text = result["result"]["alternatives"][0]["message"]["text"]
        usage = result.get("result", {}).get("usage", {})
        input_tokens = int(usage.get("inputTextTokens", 0))
        output_tokens = int(usage.get("completionTokens", 0))
        return True, text, input_tokens, output_tokens
    logger.error(f"YandexGPT API Error: {response.status_code}, Response: {response.text}")
    return False, f"Ошибка YandexGPT API ({response.status_code}). Попробуйте позже.", 0, 0


def call_yandex_provider(
    api_key: str,
    folder_id: str,
    history: list,
    business_type: str = "salon",
    session_id: str = None,
    trace_id: str = None,
    additional_context: str = None,
) -> str:
    """Отправляет историю переписки в YandexGPT и возвращает LLMResponse."""
    prompt = construct_effective_system_prompt(business_type, session_id, additional_context)

    tracer = None
    try:
        from metrics import get_tracer

        tracer = get_tracer()
    except Exception as e:
        logger.error(f"Ошибка получения Phoenix tracer: {e}")

    if not api_key or api_key == "your_yandex_api_key_here" or not folder_id or folder_id == "your_folder_id_here":
        last_user_message = history[-1]["text"] if history else ""
        text = generate_mock_response(last_user_message, history, business_type)
        input_tokens = sum(len(msg.get("text", "")) for msg in history) // 3
        output_tokens = len(text) // 3
        return LLMResponse(text, input_tokens, output_tokens, constructed_prompt=prompt)

    url = "https://llm.api.cloud.yandex.net/foundationModels/v1/completion"
    headers = {"Authorization": f"Api-Key {api_key}", "Content-Type": "application/json"}

    messages = [{"role": "system", "text": prompt}]
    for msg in history:
        msg_text = msg.get("text", "").strip() or "..."
        messages.append({"role": "user" if msg["role"] == "user" else "assistant", "text": msg_text})

    model_name = os.getenv("YANDEX_MODEL", "yandexgpt-5.1")
    model_uri = model_name if model_name.startswith("gpt://") else f"gpt://{folder_id}/{model_name}"

    payload = {
        "modelUri": model_uri,
        "completionOptions": {"stream": False, "temperature": 0.3, "maxTokens": "2000"},
        "messages": messages,
    }
    logger.info(f"YandexGPT Request Payload: {json.dumps(payload, ensure_ascii=False)}")

    send_fn = _facade_attr("_send_yandex_http_request", _send_yandex_http_request)

    if tracer:
        try:
            from opentelemetry.trace import SpanKind, StatusCode
            from openinference.semconv.trace import OpenInferenceMimeTypeValues, SpanAttributes

            with tracer.start_as_current_span("yandexgpt-generation", kind=SpanKind.CLIENT) as span:
                span.set_attribute(SpanAttributes.OPENINFERENCE_SPAN_KIND, "LLM")
                span.set_attribute(SpanAttributes.LLM_MODEL_NAME, model_name)
                span.set_attribute(SpanAttributes.INPUT_VALUE, str(messages))
                span.set_attribute(SpanAttributes.INPUT_MIME_TYPE, OpenInferenceMimeTypeValues.JSON.value)
                if session_id:
                    span.set_attribute(SpanAttributes.SESSION_ID, session_id)
                try:
                    ok, text, in_tok, out_tok = send_fn(url, headers, payload)
                    if ok:
                        in_cost, out_cost = calculate_cost_usd(model_name, in_tok, out_tok)
                        span.set_attribute(SpanAttributes.OUTPUT_VALUE, text)
                        span.set_attribute(SpanAttributes.OUTPUT_MIME_TYPE, OpenInferenceMimeTypeValues.TEXT.value)
                        span.set_attribute(SpanAttributes.LLM_TOKEN_COUNT_PROMPT, in_tok)
                        span.set_attribute(SpanAttributes.LLM_TOKEN_COUNT_COMPLETION, out_tok)
                        span.set_attribute(SpanAttributes.LLM_TOKEN_COUNT_TOTAL, in_tok + out_tok)
                        span.set_attribute(SpanAttributes.LLM_COST_PROMPT, in_cost)
                        span.set_attribute(SpanAttributes.LLM_COST_COMPLETION, out_cost)
                        span.set_attribute(SpanAttributes.LLM_COST_TOTAL, in_cost + out_cost)
                        span.set_status(StatusCode.OK)
                        return LLMResponse(text, in_tok, out_tok, constructed_prompt=prompt)
                    span.set_status(StatusCode.ERROR, text)
                    span.set_attribute("error", True)
                    return LLMResponse(text, 0, 0, constructed_prompt=prompt)
                except Exception as e:
                    logger.exception("Исключение при обращении к YandexGPT")
                    span.set_status(StatusCode.ERROR, str(e))
                    span.record_exception(e)
                    return LLMResponse(f"Ошибка при подключении к YandexGPT: {str(e)}", 0, 0, constructed_prompt=prompt)
        except Exception as tracer_err:
            logger.error(f"Ошибка в блоке трейсинга Phoenix (YandexGPT): {tracer_err}")

    try:
        ok, text, in_tok, out_tok = send_fn(url, headers, payload)
        return LLMResponse(text, in_tok, out_tok, constructed_prompt=prompt)
    except Exception as e:
        logger.exception("Исключение при обращении к YandexGPT")
        return LLMResponse(f"Ошибка при подключении к YandexGPT: {str(e)}", 0, 0, constructed_prompt=prompt)


def _send_deepseek_http_request(url: str, headers: dict, payload: dict) -> tuple[bool, str, int, int]:
    """Выполняет сетевой запрос к DeepSeek и парсит результат."""
    response = requests.post(url, headers=headers, json=payload, timeout=60)
    if response.status_code == 200:
        result = response.json()
        text = extract_text_from_llm_result(result, logger=logger)
        usage = result.get("usage", {}) if isinstance(result, dict) else {}
        input_tokens = int(
            usage.get("prompt_tokens", 0) or usage.get("input_tokens", 0) or usage.get("inputTokens", 0) or 0
        )
        output_tokens = int(
            usage.get("completion_tokens", 0) or usage.get("output_tokens", 0) or usage.get("completionTokens", 0) or 0
        )
        return True, text, input_tokens, output_tokens
    logger.error(f"DeepSeek API Error: {response.status_code}, Response: {response.text}")
    return False, f"Ошибка DeepSeek API ({response.status_code}). Попробуйте позже.", 0, 0


def call_deepseek(
    api_key: str,
    history: list,
    business_type: str = "salon",
    session_id: str = None,
    trace_id: str = None,
    additional_context: str = None,
) -> str:
    prompt = construct_effective_system_prompt(business_type, session_id, additional_context)

    tracer = None
    try:
        from metrics import get_tracer

        tracer = get_tracer()
    except Exception as e:
        logger.error(f"Ошибка получения Phoenix tracer: {e}")

    if not api_key or api_key == "your_deepseek_api_key_here":
        last_user_message = history[-1]["text"] if history else ""
        text = generate_mock_response(last_user_message, history, business_type)
        input_tokens = sum(len(msg.get("text", "")) for msg in history) // 3
        output_tokens = len(text) // 3
        return LLMResponse(text, input_tokens, output_tokens, constructed_prompt=prompt)

    url = os.getenv("DEEPSEEK_API_URL", DEEPSEEK_API_URL)
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}

    from core.pii_guard import PIIMaskingContext, _PHONE_MASKING_GUIDANCE, redact_pii

    pii_ctx = PIIMaskingContext.from_session(business_type=business_type, session_id=session_id, provider="deepseek")

    model_name = os.getenv("DEEPSEEK_MODEL", DEEPSEEK_MODEL)
    if DEEPSEEK_USE_MESSAGES:
        messages = [{"role": "system", "content": prompt}]
        for msg in history:
            role = msg["role"]
            content = msg.get("text", "").strip() or "..."
            if messages and messages[-1]["role"] == role and role != "system":
                messages[-1]["content"] += "\n\n" + content
            else:
                messages.append({"role": role, "content": content})
        payload = {
            "model": model_name,
            "messages": pii_ctx.append_phone_masking_guidance(pii_ctx.mask_messages(messages)),
            "temperature": 0.3,
            "max_tokens": 4000,
        }
    else:
        masked_input = pii_ctx.mask_text(build_conversation_input(prompt, history))
        if pii_ctx.enabled and "[PHONE_" in masked_input:
            masked_input += _PHONE_MASKING_GUIDANCE
        payload = {"model": model_name, "input": masked_input, "temperature": 0.3, "max_tokens": 4000}

    logger.info(f"DeepSeek Request Payload: {json.dumps(payload, ensure_ascii=False)}")

    send_fn = _facade_attr("_send_deepseek_http_request", _send_deepseek_http_request)

    if tracer:
        try:
            from opentelemetry.trace import SpanKind, StatusCode
            from openinference.semconv.trace import OpenInferenceMimeTypeValues, SpanAttributes

            with tracer.start_as_current_span("deepseek-generation", kind=SpanKind.CLIENT) as span:
                span.set_attribute(SpanAttributes.OPENINFERENCE_SPAN_KIND, "LLM")
                span.set_attribute(SpanAttributes.LLM_MODEL_NAME, model_name)
                span.set_attribute(
                    SpanAttributes.INPUT_VALUE,
                    redact_pii(str(payload.get("messages") or payload.get("input", ""))),
                )
                span.set_attribute(SpanAttributes.INPUT_MIME_TYPE, OpenInferenceMimeTypeValues.JSON.value)
                if session_id:
                    span.set_attribute(SpanAttributes.SESSION_ID, session_id)
                try:
                    ok, text, in_tok, out_tok = send_fn(url, headers, payload)
                    if ok:
                        in_cost, out_cost = calculate_cost_usd(model_name, in_tok, out_tok)
                        span.set_attribute(SpanAttributes.OUTPUT_VALUE, redact_pii(text))
                        span.set_attribute(SpanAttributes.OUTPUT_MIME_TYPE, OpenInferenceMimeTypeValues.TEXT.value)
                        span.set_attribute(SpanAttributes.LLM_TOKEN_COUNT_PROMPT, in_tok)
                        span.set_attribute(SpanAttributes.LLM_TOKEN_COUNT_COMPLETION, out_tok)
                        span.set_attribute(SpanAttributes.LLM_TOKEN_COUNT_TOTAL, in_tok + out_tok)
                        span.set_attribute(SpanAttributes.LLM_COST_PROMPT, in_cost)
                        span.set_attribute(SpanAttributes.LLM_COST_COMPLETION, out_cost)
                        span.set_attribute(SpanAttributes.LLM_COST_TOTAL, in_cost + out_cost)
                        span.set_status(StatusCode.OK)
                        return LLMResponse(pii_ctx.unmask_text(text), in_tok, out_tok, constructed_prompt=prompt)
                    span.set_status(StatusCode.ERROR, text)
                    span.set_attribute("error", True)
                    return LLMResponse(text, 0, 0, constructed_prompt=prompt)
                except Exception as e:
                    logger.exception("Исключение при обращении к DeepSeek")
                    span.set_status(StatusCode.ERROR, str(e))
                    span.record_exception(e)
                    return LLMResponse(f"Ошибка при подключении к DeepSeek: {str(e)}", 0, 0, constructed_prompt=prompt)
        except Exception as tracer_err:
            logger.error(f"Ошибка в блоке трейсинга Phoenix (DeepSeek): {tracer_err}")

    try:
        ok, text, in_tok, out_tok = send_fn(url, headers, payload)
        return LLMResponse(pii_ctx.unmask_text(text) if ok else text, in_tok, out_tok, constructed_prompt=prompt)
    except Exception as e:
        logger.exception("Исключение при обращении к DeepSeek")
        return LLMResponse(f"Ошибка при подключении к DeepSeek: {str(e)}", 0, 0, constructed_prompt=prompt)


def _call_fallback_provider(
    api_key: str,
    base_url: str,
    model_name: str,
    provider_label: str,
    history: list,
    business_type: str,
    session_id: str,
    additional_context: str,
    apply_guardrail: bool = True,
    timeout_sec: float = 12.0,
):
    """Универсальный вызов OpenAI-совместимого fallback-шлюза с PII-маскированием и guardrail."""
    from core.llm_router import execute_model_request
    from core.pii_guard import PIIMaskingContext

    fb_pii_ctx = PIIMaskingContext.from_session(
        business_type=business_type,
        session_id=session_id,
        provider=provider_label,
    )
    prompt = construct_effective_system_prompt(business_type, session_id, additional_context)

    messages = [{"role": "system", "content": prompt}]
    for msg in history:
        messages.append({"role": msg["role"], "content": msg.get("text", "").strip() or "..."})

    fb_res = execute_model_request(
        api_key,
        base_url.rstrip("/"),
        model_name,
        fb_pii_ctx.append_phone_masking_guidance(fb_pii_ctx.mask_messages(messages)),
        timeout_sec=timeout_sec,
    )
    if fb_res.get("success") and fb_res.get("text"):
        fb_unmasked = fb_pii_ctx.unmask_text(fb_res["text"])
        if apply_guardrail:
            logger.info(
                f"✅ Успешный перехват Fallback ({provider_label})! Модель: {model_name}, "
                f"Latency: {fb_res['elapsed_sec']}s, Cost: {fb_res['cost_rub']} RUB"
            )
            from core.adk_callbacks import apply_response_guardrail

            fb_unmasked = apply_response_guardrail(fb_unmasked, history, business_type)
        return LLMResponse(fb_unmasked, fb_res["input_tokens"], fb_res["output_tokens"], constructed_prompt=prompt)
    return None


def _fallback_via_routerai(
    history: list,
    business_type: str,
    session_id: str,
    additional_context: str,
    apply_guardrail: bool = True,
):
    """Резервный вызов DeepSeek V4 Flash через шлюз RouterAI."""
    routerai_key = os.getenv("ROUTERAI_API_KEY", "").strip()
    if not routerai_key:
        return None
    routerai_url = os.getenv("ROUTERAI_API_URL", "https://routerai.ru/api/v1").strip().replace("/chat/completions", "")
    routerai_model = os.getenv("ROUTERAI_MODEL", "deepseek/deepseek-v4-flash").strip()
    return _call_fallback_provider(
        api_key=routerai_key,
        base_url=routerai_url,
        model_name=routerai_model,
        provider_label="routerai",
        history=history,
        business_type=business_type,
        session_id=session_id,
        additional_context=additional_context,
        apply_guardrail=apply_guardrail,
    )


def _fallback_via_qwen(
    effective_key: str,
    history: list,
    business_type: str,
    session_id: str,
    additional_context: str,
    apply_guardrail: bool = True,
):
    from core.llm_router import classify_message_complexity, get_router_config

    fallback_model = "qwen-2.5-32b-instruct"
    if apply_guardrail:
        last_user_msg = next((m.get("text", "") for m in reversed(history) if m.get("role") == "user"), "")
        tier = classify_message_complexity(last_user_msg, len(history))
        fallback_model = get_router_config().get(tier, {}).get("fallback", "qwen-2.5-32b-instruct")

    base_url = os.getenv("DEEPSEEK_API_URL", "https://api.aitunnel.ru/v1").replace("/chat/completions", "")
    return _call_fallback_provider(
        api_key=effective_key,
        base_url=base_url,
        model_name=fallback_model,
        provider_label="qwen",
        history=history,
        business_type=business_type,
        session_id=session_id,
        additional_context=additional_context,
        apply_guardrail=apply_guardrail,
    )


def _run_deepseek_fallback_chain(
    effective_key: str,
    history: list,
    business_type: str,
    session_id: str,
    additional_context: str,
    apply_guardrail: bool = True,
):
    """Последовательно пробует RouterAI (DeepSeek V4 Flash), затем Qwen через AI-Tunnel."""
    for label, fn in (
        ("RouterAI", lambda: _fallback_via_routerai(history, business_type, session_id, additional_context, apply_guardrail)),
        ("AI-Tunnel Qwen", lambda: _fallback_via_qwen(effective_key, history, business_type, session_id, additional_context, apply_guardrail)),
    ):
        try:
            fb = fn()
            if fb is not None:
                return fb
        except Exception as fb_err:
            logger.error(f"Ошибка каскадного Fallback ({label}): {fb_err}", exc_info=not apply_guardrail)
    return None


def call_llm(
    api_key: str,
    folder_id: str,
    history: list,
    business_type: str = "salon",
    session_id: str = None,
    trace_id: str = None,
    additional_context: str = None,
) -> str:
    provider = os.getenv("LLM_PROVIDER", LLM_PROVIDER).strip().lower()
    if provider == "deepseek":
        effective_key = os.getenv("DEEPSEEK_API_KEY", DEEPSEEK_API_KEY) or api_key
        try:
            raw_res = call_deepseek(
                effective_key,
                history,
                business_type,
                session_id=session_id,
                trace_id=trace_id,
                additional_context=additional_context,
            )
            from core.utils import is_llm_error_response

            if raw_res and not is_llm_error_response(str(raw_res)):
                from core.adk_callbacks import apply_response_guardrail

                guarded = apply_response_guardrail(str(raw_res), history, business_type)
                if isinstance(raw_res, LLMResponse):
                    return LLMResponse(
                        guarded,
                        raw_res.input_tokens,
                        raw_res.output_tokens,
                        constructed_prompt=raw_res.constructed_prompt,
                    )
                return guarded

            logger.warning(
                f"Основная модель DeepSeek вернула ошибку или пустой ответ: '{raw_res}'. Активируем Smart Fallback (RouterAI -> AI-Tunnel)..."
            )
            fb = _run_deepseek_fallback_chain(
                effective_key, history, business_type, session_id, additional_context, apply_guardrail=True
            )
            if fb is not None:
                return fb

            logger.warning("Все уровни Fallback исчерпаны. Сервис временно недоступен.")
            return LLMResponse("Ошибка: Сервис временно недоступен. Попробуйте позже.", 0, 0)
        except Exception as ds_err:
            logger.error(f"Исключение при вызове DeepSeek: {ds_err}. Пробуем экстренный Fallback...")
            fb = _run_deepseek_fallback_chain(
                effective_key, history, business_type, session_id, additional_context, apply_guardrail=False
            )
            if fb is not None:
                return fb
            return LLMResponse("Ошибка: Сервис временно недоступен. Попробуйте позже.", 0, 0)

    raw_res = call_yandex_provider(
        api_key,
        folder_id,
        history,
        business_type,
        session_id=session_id,
        trace_id=trace_id,
        additional_context=additional_context,
    )
    try:
        from core.adk_callbacks import apply_response_guardrail

        guarded = apply_response_guardrail(str(raw_res), history, business_type)
        if isinstance(raw_res, LLMResponse):
            return LLMResponse(
                guarded,
                raw_res.input_tokens,
                raw_res.output_tokens,
                constructed_prompt=raw_res.constructed_prompt,
            )
        return guarded
    except Exception as g_err:
        logger.error(f"Ошибка в post-generation guardrail: {g_err}")
        return raw_res


call_yandex_gpt = call_llm


async def async_call_llm(*args, **kwargs) -> str:
    """Асинхронная неблокирующая обертка вызова LLM в системном пуле потоков."""
    fn = _facade_attr("call_llm", call_llm)
    return await asyncio.to_thread(fn, *args, **kwargs)


async_call_yandex_gpt = async_call_llm
