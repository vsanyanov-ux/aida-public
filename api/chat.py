import uuid
import logging
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from opentelemetry import trace as otel_trace

from metrics import observe, propagate_attributes
from core.schemas import ChatRequest, ResetRequest
from core.security import (
    check_and_record_rate_limit,
    create_web_chat_token,
    verify_web_chat_token,
)
from core.db.store import get_store
from core.tenant import resolve_business_type
from agent_manager import agent_manager
from services.dialog_engine import process_dialog_turn

logger = logging.getLogger("ai_admin")
router = APIRouter()

WEB_CHAT_RATE_LIMIT = 20
WEB_CHAT_RATE_WINDOW_SEC = 60


def _enforce_web_rate_limit(raw_request: Request, bucket: str) -> None:
    client_ip = raw_request.client.host if raw_request.client else "unknown"
    if not check_and_record_rate_limit(
        bucket=bucket,
        key=client_ip,
        max_requests=WEB_CHAT_RATE_LIMIT,
        window_seconds=WEB_CHAT_RATE_WINDOW_SEC,
    ):
        raise HTTPException(
            status_code=429,
            detail="Слишком много запросов к веб-чату. Пожалуйста, подождите минуту.",
        )


@router.post("/chat")
@observe(name="chat-endpoint")
async def chat_endpoint(
    request: ChatRequest,
    raw_request: Request,
    background_tasks: BackgroundTasks,
):
    _enforce_web_rate_limit(raw_request, "web_chat")

    business_type = resolve_business_type(None, request.business_type)
    tenant_store = get_store(business_type)

    if request.session_id:
        token_data = verify_web_chat_token(request.session_id)
        if not token_data:
            raise HTTPException(
                status_code=403,
                detail="Недействительный или неподписанный идентификатор веб-сессии.",
            )
        if token_data["business_type"] != business_type:
            raise HTTPException(
                status_code=403,
                detail="Идентификатор веб-сессии не соответствует выбранному кабинету.",
            )
        session_id = token_data["session_id"]
        signed_session_token = request.session_id
    else:
        session_id = f"web_{uuid.uuid4().hex}"
        signed_session_token = create_web_chat_token(session_id, business_type)

    trace_id = uuid.uuid4().hex

    with propagate_attributes(session_id=session_id, metadata={"business_type": business_type}):
        agent = agent_manager.get_agent(business_type)
        session_messages = tenant_store.get_session_messages(session_id)

        # Обработка корзины при инициализации
        if not session_messages or request.message == "Инициализация чата с корзиной":
            if request.cart:
                cart_items_desc = ", ".join([
                    f"{item.get('name')} (SKU: {item.get('sku')}) — {item.get('kol')} шт."
                    for item in request.cart
                ])
                prompt_init = agent.prompt_init_cart.format(cart_items_desc=cart_items_desc)
                session_messages = [{"role": "user", "text": prompt_init}]
                tenant_store.save_session_messages(session_id, session_messages)

        # Вызов Unified Dialog Engine
        dialog_res = await process_dialog_turn(
            session_id=session_id,
            user_message=request.message,
            business_type=business_type,
            channel="web",
            trace_id=trace_id
        )

        result = {
            "session_id": signed_session_token,
            "reply": dialog_res.reply_text,
            "order_created": dialog_res.order_created,
            "order_details": dialog_res.order_data,
            "crm_result": None,
            "kb_chunks": []
        }

        # Tracing attributes & online evaluations for Arize Phoenix
        try:
            from openinference.semconv.trace import SpanAttributes, OpenInferenceMimeTypeValues
            root_span = otel_trace.get_current_span()
            if root_span and root_span.is_recording():
                from core.pii_guard import redact_pii
                root_span.set_attribute(SpanAttributes.INPUT_VALUE, redact_pii(request.message or ""))
                root_span.set_attribute(SpanAttributes.INPUT_MIME_TYPE, OpenInferenceMimeTypeValues.TEXT.value)
                root_span.set_attribute(SpanAttributes.OUTPUT_VALUE, redact_pii(dialog_res.reply_text or ""))
                root_span.set_attribute(SpanAttributes.OUTPUT_MIME_TYPE, OpenInferenceMimeTypeValues.TEXT.value)
                
                if root_span.get_span_context().is_valid and request.message:
                    span_id_hex = format(root_span.get_span_context().span_id, "016x")
                    from services.eval_service import run_online_evals_sync
                    background_tasks.add_task(
                        run_online_evals_sync,
                        span_id=span_id_hex,
                        query=request.message or "",
                        response=dialog_res.reply_text or "",
                        context=None,
                        dialog_history=session_messages
                    )
        except Exception as _span_err:
            logger.warning(f"[Chat] Tracing / Evals error on root span: {_span_err}", exc_info=True)

        return result


@router.post("/reset")
async def reset_endpoint(request: ResetRequest, raw_request: Request):
    _enforce_web_rate_limit(raw_request, "web_reset")

    token_data = verify_web_chat_token(request.session_id)
    if not token_data:
        raise HTTPException(
            status_code=403,
            detail="Недействительный или неподписанный идентификатор веб-сессии.",
        )

    session_id = token_data["session_id"]
    business_type = token_data["business_type"]
    tenant_store = get_store(business_type)
    tenant_store.clear_session(session_id)
    logger.info(f"[Chat] История веб-сессии {session_id} ({business_type}) очищена.")
    return {"status": "success", "message": "Сессия очищена"}
