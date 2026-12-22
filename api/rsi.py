"""
FastAPI Endpoints for Recursive Self-Improvement (RSI) Engine
=============================================================
Provides REST endpoints for:
- Triggering autonomous RSI optimization cycles
- Inspecting RSI iterations history and metrics
- 1-Click Rollback to prior stable prompt checkpoints
- Dynamic Few-Shot auto-curation & hygiene
"""

import logging
from typing import Optional, Dict, Any, List
from fastapi import APIRouter, HTTPException, Query, Body, Depends
from pydantic import BaseModel, Field

from api.dependencies import verify_crm_auth
from core.rsi_optimizer import RSIOptimizer
from services.few_shot_curator import curate_few_shot_database
from core.db.store import get_store
from core.errors import safe_internal_error
from core.tenant import enforce_user_business_type, is_admin_user

logger = logging.getLogger("ai_admin.api.rsi")

router = APIRouter(
    prefix="/rsi",
    tags=["Recursive Self-Improvement"],
    dependencies=[Depends(verify_crm_auth)],
)


class RSITriggerRequest(BaseModel):
    business_type: str = Field("gladkaya", description="Идентификатор кабинета (например, gladkaya или test)")
    auto_apply: bool = Field(True, description="Автоматически обновить промпт при прохождении Quality Gate")
    dry_run: bool = Field(False, description="Тестовый прогон без внесения изменений")
    threshold: float = Field(0.95, description="Минимальный порог Quality Gate (от 0.0 до 1.0)")


class RSIRollbackRequest(BaseModel):
    business_type: str = Field("gladkaya", description="Тип бизнеса")


class FewShotCurateRequest(BaseModel):
    business_type: str = Field("gladkaya", description="Тип бизнеса")
    auto_prune: bool = Field(True, description="Автоматически деактивировать дубликаты и конфликты")


@router.post("/trigger-cycle")
async def trigger_rsi_cycle_endpoint(
    payload: RSITriggerRequest,
    current_user: dict = Depends(verify_crm_auth),
):
    """
    Запускает полный цикл автономного самосовершенствования:
    Харвест сбоев -> Диагностика -> Мутация промпта -> Регрессионный Quality Gate -> Авто-применение.
    """
    target_biz = enforce_user_business_type(current_user, payload.business_type)
    try:
        optimizer = RSIOptimizer(business_type=target_biz, threshold=payload.threshold)
        result = optimizer.run_cycle(auto_apply=payload.auto_apply, dry_run=payload.dry_run)
        
        return {
            "status": "success",
            "rsi_status": result.status,
            "iteration_id": result.iteration_id,
            "business_type": result.business_type,
            "baseline_score": result.baseline_score,
            "candidate_score": result.candidate_score,
            "regressions_count": result.regressions_count,
            "hypothesis": result.hypothesis,
            "mutation_summary": result.mutation_summary,
            "diff": result.diff,
            "message": result.message
        }
    except Exception as e:
        raise safe_internal_error(logger, "Ошибка запуска цикла RSI", e)


@router.get("/status")
async def get_rsi_status_endpoint(
    business_type: str = Query("gladkaya"),
    current_user: dict = Depends(verify_crm_auth),
):
    """Возвращает текущий статус RSI, последнюю итерацию и метрики."""
    target_biz = enforce_user_business_type(current_user, business_type)
    store = get_store(target_biz)
    latest_iter = store.rsi.get_latest_iteration(target_biz)
    active_few_shots = len(store.few_shot.list_examples(business_type=target_biz, is_verified=1, limit=1000))

    return {
        "status": "success",
        "business_type": target_biz,
        "latest_iteration": latest_iter,
        "active_few_shots_count": active_few_shots,
        "mode": "autonomous_quality_flywheel"
    }


@router.get("/history")
async def list_rsi_history_endpoint(
    business_type: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(verify_crm_auth),
):
    """Возвращает историю итераций и мутаций RSI."""
    target_biz = enforce_user_business_type(current_user, business_type)
    store = get_store(target_biz)
    filter_biz = business_type if is_admin_user(current_user) else target_biz
    items = store.rsi.list_iterations(business_type=filter_biz, status=status, limit=limit, offset=offset)
    return {
        "status": "success",
        "count": len(items),
        "iterations": items
    }


@router.post("/rollback/{iteration_id}")
async def rollback_rsi_endpoint(
    iteration_id: int,
    payload: RSIRollbackRequest,
    current_user: dict = Depends(verify_crm_auth),
):
    """Откатывает системный промпт к версии до указанной итерации (1-Click Rollback)."""
    target_biz = enforce_user_business_type(current_user, payload.business_type)
    optimizer = RSIOptimizer(business_type=target_biz)
    success = optimizer.rollback_iteration(iteration_id)
    if not success:
        raise HTTPException(status_code=400, detail="Не удалось выполнить откат. Проверьте ID и наличие бэкапа.")

    return {
        "status": "success",
        "iteration_id": iteration_id,
        "message": f"Промпт для {target_biz} успешно возвращен к предыдущей версии."
    }


@router.post("/curate-few-shot")
async def curate_few_shot_endpoint(
    payload: FewShotCurateRequest,
    current_user: dict = Depends(verify_crm_auth),
):
    """Запускает алгоритмическую курацию и очистку базы динамических Few-Shot примеров."""
    target_biz = enforce_user_business_type(current_user, payload.business_type)
    try:
        report = curate_few_shot_database(business_type=target_biz, auto_prune=payload.auto_prune)
        return report
    except Exception as e:
        raise safe_internal_error(logger, "Ошибка курации Few-Shot", e)
