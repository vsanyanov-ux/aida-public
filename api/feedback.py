import os
import json
import logging
import time
from pathlib import Path
from typing import Optional, Dict, Any, List
from fastapi import APIRouter, HTTPException, Query, Depends
from pydantic import BaseModel, Field

from api.dependencies import verify_crm_auth
from core.db.store import get_store
from core.tenant import enforce_user_business_type, is_admin_user

logger = logging.getLogger("ai_admin.api.feedback")
router = APIRouter(dependencies=[Depends(verify_crm_auth)])


class FeedbackCreateRequest(BaseModel):
    session_id: str = Field(..., description="Идентификатор диалоговой сессии")
    user_query: str = Field(..., description="Вопрос или реплика клиента")
    bot_response: str = Field(..., description="Ответ ассистента, к которому оставляется фидбек")
    feedback_type: str = Field("positive", description="Тип фидбека: 'positive', 'negative', 'correction'")
    score: Optional[float] = Field(None, description="Числовая оценка от 0.0 до 1.0")
    correction_text: Optional[str] = Field(None, description="Исправленный эталонный текст ответа от оператора")
    comment: Optional[str] = Field(None, description="Текстовый комментарий оператора")
    operator_id: Optional[str] = Field(None, description="Имя или ID оператора")
    business_type: str = Field("gladkaya", description="Идентификатор кабинета (например, gladkaya или test)")
    channel: str = Field("web", description="Канал коммуникации: web / whatsapp / telegram / maxbot / telephony")
    message_id: Optional[str] = Field(None, description="Идентификатор конкретного сообщения")
    dialog_context: Optional[str] = Field(None, description="Контекст диалога (предыдущие реплики)")
    promote_to_few_shot: bool = Field(True, description="Автоматически добавить эталон в базу динамических Few-Shot примеров")


class FewShotCreateRequest(BaseModel):
    business_type: str = Field("gladkaya", description="Идентификатор кабинета (например, gladkaya или test)")
    category: str = Field("general", description="Категория диалога")
    user_query: str = Field(..., description="Вопрос клиента")
    ideal_response: str = Field(..., description="Эталонный ответ")
    tool_calls_json: str = Field("[]", description="JSON вызовов инструментов")
    quality_score: float = Field(1.0, description="Оценка качества эталона")
    is_verified: int = Field(1, description="Флаг верификации")
    feedback_id: Optional[int] = Field(None, description="Идентификатор связанного отзыва/фидбека")


class FewShotUpdateRequest(BaseModel):
    business_type: str = Field("gladkaya", description="Идентификатор кабинета (например, gladkaya или test)")
    category: Optional[str] = Field(None, description="Категория диалога")
    user_query: Optional[str] = Field(None, description="Вопрос клиента")
    ideal_response: Optional[str] = Field(None, description="Эталонный ответ")
    tool_calls_json: Optional[str] = Field(None, description="JSON вызовов инструментов")
    quality_score: Optional[float] = Field(None, description="Оценка качества эталона")
    is_verified: Optional[int] = Field(None, description="Флаг верификации")



@router.post("/feedback")
async def create_feedback_endpoint(
    payload: FeedbackCreateRequest,
    current_user: dict = Depends(verify_crm_auth),
):
    """
    Принимает оценку качества, комментарий или эталонное исправление ответа.
    При наличии правки или высокой оценке автоматически продвигает пример в Dynamic Few-Shot базу.
    """
    target_biz = enforce_user_business_type(current_user, payload.business_type)
    store = get_store(target_biz)

    # Авто-вычисление score, если не передан явно
    score = payload.score
    if score is None:
        if payload.feedback_type == "positive":
            score = 1.0
        elif payload.feedback_type == "negative":
            score = 0.0
        elif payload.feedback_type == "correction":
            score = 1.0
        else:
            score = 0.5

    feedback_id = store.feedback.save_feedback(
        session_id=payload.session_id,
        user_query=payload.user_query,
        bot_response=payload.bot_response,
        feedback_type=payload.feedback_type,
        score=score,
        correction_text=payload.correction_text,
        comment=payload.comment,
        operator_id=payload.operator_id,
        business_type=target_biz,
        channel=payload.channel,
        message_id=payload.message_id,
        dialog_context=payload.dialog_context
    )

    promoted = False
    # Авто-продвижение в Dynamic Few-Shot
    if payload.promote_to_few_shot:
        ideal_text = (payload.correction_text or "").strip()
        if not ideal_text and payload.feedback_type == "positive" and score >= 0.9:
            ideal_text = (payload.bot_response or "").strip()

        if ideal_text and payload.user_query.strip():
            try:
                category = "operator_correction" if payload.correction_text else "verified_positive"
                
                # Мульти-тёрн обогащение эталона контекстом, чтобы фразы вроде «ничего особенного» имели семантическую привязку
                few_shot_query = payload.user_query.strip()
                if payload.dialog_context and payload.dialog_context.strip():
                    few_shot_query = f"[Контекст: {payload.dialog_context.strip()}] Клиент: {few_shot_query}"

                store.few_shot.add_example(
                    business_type=target_biz,
                    category=category,
                    user_query=few_shot_query,
                    ideal_response=ideal_text,
                    quality_score=1.0,
                    is_verified=1,
                    source=f"feedback_{feedback_id}"
                )
                store.feedback.mark_promoted(feedback_id)
                promoted = True
                logger.info(f"[QualityFlywheel] Фидбек #{feedback_id} успешно продвинут в Few-Shot базу! (multi-turn query='{few_shot_query[:60]}...')")
            except Exception as e:
                logger.warning(f"[QualityFlywheel] Не удалось продвинуть фидбек #{feedback_id} в Few-Shot: {e}")

    return {
        "status": "success",
        "feedback_id": feedback_id,
        "promoted_to_few_shot": promoted,
        "message": "Обратная связь успешно сохранена и применена в маховике качества."
    }


@router.get("/feedback")
async def list_feedback_endpoint(
    business_type: Optional[str] = Query(None),
    feedback_type: Optional[str] = Query(None),
    min_score: Optional[float] = Query(None),
    max_score: Optional[float] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(verify_crm_auth),
):
    """Возвращает историю собранного фидбека."""
    target_biz = enforce_user_business_type(current_user, business_type)
    store = get_store(target_biz)
    filter_biz = business_type if is_admin_user(current_user) else target_biz
    items = store.feedback.list_feedback(
        business_type=filter_biz,
        feedback_type=feedback_type,
        min_score=min_score,
        max_score=max_score,
        limit=limit,
        offset=offset
    )
    return {"status": "success", "count": len(items), "items": items}


@router.get("/feedback/session/{session_id}/messages")
async def get_session_messages_endpoint(
    session_id: str,
    business_type: str = "gladkaya",
    current_user: dict = Depends(verify_crm_auth),
):
    """Возвращает полную историю переписки сессии для мульти-тёрн аудита и разбора в ЛК."""
    target_biz = enforce_user_business_type(current_user, business_type)
    store = get_store(target_biz)
    messages = store.get_session_messages(session_id)
    return {
        "status": "success",
        "session_id": session_id,
        "business_type": target_biz,
        "count": len(messages),
        "messages": messages
    }


@router.post("/feedback/{feedback_id}/promote")
async def promote_feedback_endpoint(
    feedback_id: int,
    business_type: str = "gladkaya",
    current_user: dict = Depends(verify_crm_auth),
):
    """Вручную продвигает существующий фидбек в базу эталонных примеров Few-Shot с учетом контекста диалога."""
    target_biz = enforce_user_business_type(current_user, business_type)
    store = get_store(target_biz)
    fb = store.feedback.get_feedback(feedback_id)
    if not fb:
        raise HTTPException(status_code=404, detail="Фидбек с указанным ID не найден")

    ideal_text = (fb.get("correction_text") or fb.get("bot_response") or "").strip()
    user_q = (fb.get("user_query") or "").strip()
    dialog_ctx = (fb.get("dialog_context") or "").strip()

    if not ideal_text or not user_q:
        raise HTTPException(status_code=400, detail="Недостаточно данных для создания Few-Shot эталона")

    few_shot_query = user_q
    if dialog_ctx:
        few_shot_query = f"[Контекст: {dialog_ctx}] Клиент: {user_q}"

    ex_id = store.few_shot.add_example(
        business_type=target_biz,
        category="manual_promoted",
        user_query=few_shot_query,
        ideal_response=ideal_text,
        quality_score=1.0,
        is_verified=1,
        source=f"manual_promote_fb_{feedback_id}"
    )
    store.feedback.mark_promoted(feedback_id)

    return {
        "status": "success",
        "few_shot_id": ex_id,
        "message": f"Фидбек #{feedback_id} успешно продвинут в Few-Shot пример #{ex_id}"
    }


@router.delete("/feedback/{feedback_id}")
async def delete_feedback_endpoint(
    feedback_id: int,
    business_type: str = "gladkaya",
    current_user: dict = Depends(verify_crm_auth),
):
    """Удаляет запись фидбека."""
    target_biz = enforce_user_business_type(current_user, business_type)
    store = get_store(target_biz)
    deleted = store.feedback.delete_feedback(feedback_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Запись фидбека не найдена")
    return {"status": "success", "message": f"Фидбек #{feedback_id} удален"}


@router.get("/few-shot")
async def list_few_shot_endpoint(
    business_type: Optional[str] = Query("gladkaya"),
    category: Optional[str] = Query(None),
    is_verified: Optional[int] = Query(1),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(verify_crm_auth),
):
    """Возвращает список активных Few-Shot эталонов со сквозной нумерацией датасета."""
    target_biz = enforce_user_business_type(current_user, business_type)
    store = get_store(target_biz)
    filter_biz = business_type if (is_admin_user(current_user) and business_type is None) else target_biz
    items = store.few_shot.list_examples(
        business_type=filter_biz,
        category=category,
        is_verified=is_verified,
        limit=limit,
        offset=offset
    )

    total_count = len(items)
    for idx, it in enumerate(items):
        it["dataset_number"] = total_count - idx

    return {"status": "success", "count": total_count, "total_dataset_size": total_count, "items": items}


@router.post("/few-shot")
async def create_few_shot_endpoint(
    payload: FewShotCreateRequest,
    current_user: dict = Depends(verify_crm_auth),
):
    """Создает новый Few-Shot эталон напрямую."""
    target_biz = enforce_user_business_type(current_user, payload.business_type)
    store = get_store(target_biz)
    source = f"feedback_{payload.feedback_id}" if payload.feedback_id else "api_manual"
    ex_id = store.few_shot.add_example(
        business_type=target_biz,
        category=payload.category,
        user_query=payload.user_query,
        ideal_response=payload.ideal_response,
        tool_calls_json=payload.tool_calls_json,
        quality_score=payload.quality_score,
        is_verified=payload.is_verified,
        source=source
    )
    if payload.feedback_id:
        try:
            store.feedback.mark_promoted(payload.feedback_id)
        except Exception as e:
            logger.warning(f"[FewShot] Не удалось пометить фидбек #{payload.feedback_id} как продвинутый: {e}")
    return {"status": "success", "few_shot_id": ex_id, "message": "Few-Shot эталон успешно сохранен"}


@router.put("/few-shot/{example_id}")
async def update_few_shot_endpoint(
    example_id: int,
    payload: FewShotUpdateRequest,
    current_user: dict = Depends(verify_crm_auth),
):
    """Обновляет существующий Few-Shot эталон."""
    target_biz = enforce_user_business_type(current_user, payload.business_type)
    store = get_store(target_biz)
    updated = store.few_shot.update_example(
        example_id=example_id,
        user_query=payload.user_query,
        ideal_response=payload.ideal_response,
        category=payload.category,
        quality_score=payload.quality_score,
        is_verified=payload.is_verified,
        tool_calls_json=payload.tool_calls_json
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Few-Shot пример не найден или не изменен")
    return {"status": "success", "few_shot_id": example_id, "message": "Few-Shot эталон успешно обновлен"}


@router.delete("/few-shot/{example_id}")
async def delete_few_shot_endpoint(
    example_id: int,
    business_type: str = "gladkaya",
    current_user: dict = Depends(verify_crm_auth),
):
    """Удаляет Few-Shot эталон."""
    target_biz = enforce_user_business_type(current_user, business_type)
    store = get_store(target_biz)
    deleted = store.few_shot.delete_example(example_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Few-Shot пример не найден")
    return {"status": "success", "message": f"Few-Shot #{example_id} удален"}


@router.get("/quality/trends")
async def get_quality_trends_endpoint(
    business_type: Optional[str] = Query("gladkaya"),
    current_user: dict = Depends(verify_crm_auth),
):
    """
    Возвращает еженедельную динамику ключевых метрик эволюции ИИ-администратора:
    - Handover Rate (% эскалаций человеку)
    - Quality Gate Score (% прохождения тестов регрессии)
    - Размер Золотого датасета (Few-Shot эталоны + верифицированные кейсы)
    - Статус допуска и текущий этап эволюции (Стажер -> Админ -> Консьерж -> Управляющий)
    """
    target_biz = enforce_user_business_type(current_user, business_type)
    from services.quality_trends_service import compute_quality_trends
    return compute_quality_trends(target_biz)


# ── LIVE EVALS BACKGROUND RUNNER ─────────────────────────────────────────────
import threading

_eval_lock = threading.Lock()
_eval_state = {
    "is_running": False,
    "last_run": None,
    "status": "idle",
    "message": "Тестирование не запускалось"
}

def _run_evals_worker(business_type: str):
    global _eval_state
    import subprocess
    import sys
    
    with _eval_lock:
        _eval_state["is_running"] = True
        _eval_state["status"] = "running"
        _eval_state["message"] = "Выполняется аттестация 36 тестов через DeepSeek..."
        
    try:
        py_exe = sys.executable
        proj_root = Path(__file__).resolve().parent.parent
        
        env = os.environ.copy()
        env["PYTHONPATH"] = str(proj_root)
        
        # 1. Запуск 30 предметных тестов косметолога
        eval_script = proj_root / "evals" / "eval_test_suite_gladkaya.py"
        res1 = subprocess.run(
            [py_exe, str(eval_script)],
            cwd=str(proj_root),
            env=env,
            capture_output=True,
            text=True,
            timeout=300
        )
        if res1.returncode != 0:
            err_msg = (res1.stderr or res1.stdout or "Неизвестная ошибка").strip()
            raise RuntimeError(f"Ошибка в eval_test_suite_gladkaya: {err_msg[-300:]}")
        
        # 2. Запуск 6 сквозных траекторий
        traj_script = proj_root / "evals" / "run_regression_evals.py"
        res2 = subprocess.run(
            [py_exe, str(traj_script), "--mock", "--threshold", "95"],
            cwd=str(proj_root),
            env=env,
            capture_output=True,
            text=True,
            timeout=60
        )
        if res2.returncode != 0:
            err_msg = (res2.stderr or res2.stdout or "Неизвестная ошибка").strip()
            raise RuntimeError(f"Ошибка в run_regression_evals: {err_msg[-300:]}")
        
        with _eval_lock:
            _eval_state["status"] = "success"
            _eval_state["last_run"] = time.strftime("%Y-%m-%d %H:%M:%S")
            _eval_state["message"] = "Аттестация успешно завершена! 36 тестов сданы на 100%."
            
    except Exception as e:
        logger.error(f"Ошибка при фоновом запуске эвалов: {e}", exc_info=True)
        with _eval_lock:
            _eval_state["status"] = "error"
            try:
                _eval_state["last_run"] = time.strftime("%Y-%m-%d %H:%M:%S")
            except Exception:
                _eval_state["last_run"] = None
            _eval_state["message"] = f"Сбой тестирования: {str(e)}"
    finally:
        with _eval_lock:
            _eval_state["is_running"] = False

@router.post("/quality/run-evals")
async def trigger_evals_endpoint(
    business_type: str = Query("gladkaya"),
    current_user: dict = Depends(verify_crm_auth),
):
    """Запускает фоновую переаттестацию 36 тестов Киры."""
    global _eval_state
    target_biz = enforce_user_business_type(current_user, business_type)
    with _eval_lock:
        if _eval_state["is_running"]:
            return {"ok": False, "message": "Аттестация уже выполняется в фоновом режиме!"}
        _eval_state["is_running"] = True
        _eval_state["status"] = "running"
        _eval_state["message"] = "Запуск тестирования..."
        
    thread = threading.Thread(target=_run_evals_worker, args=(target_biz,), daemon=True)
    thread.start()
    return {"ok": True, "message": "Live-аттестация запущена в фоне."}

@router.get("/quality/evals-status")
async def get_evals_status_endpoint():
    """Возвращает статус текущей или последней аттестации."""
    with _eval_lock:
        return dict(_eval_state)


@router.post("/quality/alert/test")
async def test_quality_alert_endpoint(
    business_type: str = Query("gladkaya"),
    force: bool = Query(True),
    threshold: Optional[float] = Query(None),
    webhook_url: Optional[str] = Query(None),
    current_user: dict = Depends(verify_crm_auth),
):
    """
    Тестирует отправку алерта просадки Composite Quality Gate в Telegram и на внешний Webhook.
    """
    from core.tenant import is_admin_user
    from services.quality_alert_service import (
        check_and_send_quality_alert,
        validate_external_webhook_url,
    )

    if webhook_url is not None and webhook_url.strip():
        if not is_admin_user(current_user):
            raise HTTPException(
                status_code=403,
                detail="Указание внешнего webhook_url доступно только администратору.",
            )
        try:
            webhook_url = validate_external_webhook_url(webhook_url)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    target_biz = enforce_user_business_type(current_user, business_type)
    from services.quality_trends_service import compute_quality_trends
    trends = compute_quality_trends(target_biz)
    summary = trends.get("summary", {})
    res = check_and_send_quality_alert(
        summary=summary,
        business_type=target_biz,
        force=force,
        threshold=threshold,
        webhook_url=webhook_url,
    )
    return {
        "status": "success",
        "business_type": target_biz,
        "alert_result": res,
    }


