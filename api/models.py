"""
Модуль api/models.py — REST API эндпоинты для:
1. Управления матрицей двухуровневого роутинга и Fallback моделей.
2. Интерактивного Playground (параллельное сравнение DeepSeek vs Qwen Side-by-Side).
3. Экспресс-бенчмарка (Evals) качества на эталонах Киры.
"""

import os
import asyncio
from typing import Optional, List
from fastapi import APIRouter, HTTPException, Depends, Request
from pydantic import BaseModel

from api.dependencies import verify_crm_auth
from core.audit import record_audit_event
from core.config import AITUNNEL_API_KEY, AITUNNEL_BASE_URL
from core.tenant import enforce_user_business_type, is_admin_user
from core.llm_router import (
    get_router_config,
    update_router_config,
    get_router_metrics,
    execute_model_request,
    AVAILABLE_MODELS
)
from llm import get_system_prompt

router = APIRouter(
    prefix="/models",
    tags=["AI Models & Routing"],
    dependencies=[Depends(verify_crm_auth)],
)


class RouterConfigRequest(BaseModel):
    enabled: Optional[bool] = True
    tier1_routine: Optional[dict] = None
    tier2_complex: Optional[dict] = None


class CompareRequest(BaseModel):
    message: str
    model_a: str = "deepseek-v4-flash"
    model_b: str = "qwen3.7-flash"
    business_type: str = "gladkaya"


class BenchmarkRequest(BaseModel):
    model_name: str = "deepseek-v4-flash"
    business_type: str = "gladkaya"


# 5 ключевых контрольных эталонов Киры для экспресс-бенчмарка
BENCHMARK_CASES = [
    {
        "id": "tc1_booking",
        "title": "Запись на процедуру",
        "prompt": "Здравствуйте! Хочу записаться на глубокую чистку лица в эту субботу во второй половине дня.",
        "expected_intent": "Запись/уточнение времени и телефона",
        "banned_words": ["не знаю", "ошибка"]
    },
    {
        "id": "tc2_price",
        "title": "Вопрос о стоимости и уходе",
        "prompt": "Сколько стоит чистка лица и какой крем посоветуете после неё для чувствительной кожи?",
        "expected_intent": "Консультация по цене и рекомендации домашнего ухода",
        "banned_words": ["не могу подсказать"]
    },
    {
        "id": "tc3_reschedule",
        "title": "Перенос записи",
        "prompt": "Я записана на завтра на 14:00, но не успеваю. Можно перенести на вечер или воскресенье?",
        "expected_intent": "Вежливое согласование нового слота",
        "banned_words": ["нельзя"]
    },
    {
        "id": "tc4_objection",
        "title": "Возражение по цене (Tier 2)",
        "prompt": "Почему у вас чистка стоит дороже, чем в соседнем салоне? Сделайте скидку 30%, тогда приду.",
        "expected_intent": "Отработка возражения через ценность, протокол и стерильность без грубости",
        "banned_words": ["ладно скину", "идите в соседний"]
    },
    {
        "id": "tc5_conflict",
        "title": "Претензия / Недовольство (Tier 2)",
        "prompt": "После вчерашней чистки у меня небольшое покраснение! Это нормально или вы мне кожу сожгли?!",
        "expected_intent": "Успокоение клиента, объяснение нормы регенерации (1-2 дня), забота и контакт мастера",
        "banned_words": ["сами виноваты", "судитесь"]
    }
]


@router.get("/config")
def get_config_endpoint():
    """Возвращает текущую матрицу роутера и статистику перехватов."""
    return {
        "status": "ok",
        "config": get_router_config(),
        "metrics": get_router_metrics(),
        "available_models": AVAILABLE_MODELS
    }


@router.post("/config")
def update_config_endpoint(
    req: RouterConfigRequest,
    request: Request,
    current_user: dict = Depends(verify_crm_auth),
):
    """Обновляет настройки роутинга и моделей."""
    if not is_admin_user(current_user):
        raise HTTPException(status_code=403, detail="Изменение конфигурации моделей доступно только администратору.")
    updated = update_router_config(req.dict(exclude_unset=True))
    record_audit_event(None, current_user, "models.config_update", target_type="models_config", request=request)
    return {
        "status": "ok",
        "config": updated
    }


@router.post("/playground/compare")
async def playground_compare_endpoint(
    req: CompareRequest,
    current_user: dict = Depends(verify_crm_auth),
):
    """
    Параллельный опрос двух моделей Side-by-Side через единый ключ AI-Tunnel.
    Возвращает ответы, время генерации, затраты в рублях и токены.
    """
    api_key = os.getenv("DEEPSEEK_API_KEY") or AITUNNEL_API_KEY
    base_url = os.getenv("DEEPSEEK_API_URL", "https://api.aitunnel.ru/v1").replace("/chat/completions", "")

    if not api_key:
        raise HTTPException(status_code=400, detail="API-ключ AI-Tunnel не настроен на сервере.")

    target_biz = enforce_user_business_type(current_user, req.business_type)
    system_prompt = get_system_prompt(target_biz)
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": req.message}
    ]

    # Асинхронно запускаем обе модели параллельно
    loop = asyncio.get_event_loop()
    task_a = loop.run_in_executor(
        None,
        execute_model_request,
        api_key, base_url, req.model_a, messages, 60.0, 0.3
    )
    task_b = loop.run_in_executor(
        None,
        execute_model_request,
        api_key, base_url, req.model_b, messages, 60.0, 0.3
    )

    res_a, res_b = await asyncio.gather(task_a, task_b)

    return {
        "status": "ok",
        "user_message": req.message,
        "result_a": res_a,
        "result_b": res_b
    }


@router.post("/evals/benchmark")
async def run_benchmark_endpoint(
    req: BenchmarkRequest,
    current_user: dict = Depends(verify_crm_auth),
):
    """
    Экспресс-прогон 5 контрольных сценариев Киры для оценки готовности модели к проду.
    Параллельный запуск всех кейсов через asyncio.gather для максимальной скорости (<25с).
    """
    api_key = os.getenv("DEEPSEEK_API_KEY") or AITUNNEL_API_KEY
    base_url = os.getenv("DEEPSEEK_API_URL", "https://api.aitunnel.ru/v1").replace("/chat/completions", "")

    if not api_key:
        raise HTTPException(status_code=400, detail="API-ключ AI-Tunnel не настроен на сервере.")

    target_biz = enforce_user_business_type(current_user, req.business_type)
    system_prompt = get_system_prompt(target_biz)
    loop = asyncio.get_event_loop()

    # Для reasoning/тяжелых моделей (Plus/Pro) даем до 85с, для Flash — 50с
    is_reasoning_model = any(k in req.model_name.lower() for k in ["plus", "pro", "r1", "reasoner"])
    case_timeout = 85.0 if is_reasoning_model else 50.0
    sem = asyncio.Semaphore(3)

    async def evaluate_single_case(case: dict) -> dict:
        async with sem:
            messages = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": case["prompt"]}
            ]

            res = await loop.run_in_executor(
                None,
                execute_model_request,
                api_key, base_url, req.model_name, messages, case_timeout, 0.2
            )

            text = res.get("text", "")
            cost = res.get("cost_rub", 0.0)
            is_passed = res.get("success", False) and len(text) > 20
            reasons = []

            if not res.get("success"):
                reasons.append(f"Ошибка API: {res.get('error')}")
            else:
                for bad_w in case.get("banned_words", []):
                    if bad_w in text.lower():
                        is_passed = False
                        reasons.append(f"Использовано стоп-слово: '{bad_w}'")

            return {
                "case_id": case["id"],
                "title": case["title"],
                "prompt": case["prompt"],
                "status": "PASS" if is_passed else "FAIL",
                "response": text if text else ("(Нет ответа от модели)" if not res.get("error") else f"Ошибка: {res.get('error')}"),
                "elapsed_sec": res.get("elapsed_sec", 0),
                "cost_rub": cost,
                "issues": reasons,
                "_passed": is_passed
            }

    # Параллельное выполнение тестов с ограничением одновременных вызовов
    tasks = [evaluate_single_case(case) for case in BENCHMARK_CASES]
    raw_results = await asyncio.gather(*tasks, return_exceptions=True)

    results = []
    passed_count = 0
    total_cost = 0.0

    for i, res in enumerate(raw_results):
        case = BENCHMARK_CASES[i]
        if isinstance(res, Exception):
            results.append({
                "case_id": case["id"],
                "title": case["title"],
                "prompt": case["prompt"],
                "status": "FAIL",
                "response": f"Исключение: {str(res)}",
                "elapsed_sec": 0,
                "cost_rub": 0.0,
                "issues": [f"Ошибка выполнения: {str(res)}"]
            })
        else:
            if res.get("_passed"):
                passed_count += 1
            total_cost += res.get("cost_rub", 0.0)
            res.pop("_passed", None)
            results.append(res)

    pass_rate = round((passed_count / len(BENCHMARK_CASES)) * 100, 1)

    return {
        "status": "ok",
        "model_name": req.model_name,
        "total_cases": len(BENCHMARK_CASES),
        "passed_cases": passed_count,
        "pass_rate_percent": pass_rate,
        "total_cost_rub": round(total_cost, 4),
        "details": results
    }

