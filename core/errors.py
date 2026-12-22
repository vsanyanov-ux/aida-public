import logging
import uuid
from fastapi import HTTPException


def safe_internal_error(
    log: logging.Logger,
    public_message: str,
    exc: Exception,
) -> HTTPException:
    """
    Логирует детали исключения с уникальным error_id и возвращает клиенту безопасный 500 HTTPException
    без утечки traceback, путей файловой системы или внутренних деталей.
    """
    error_id = uuid.uuid4().hex[:8]
    log.error(f"[{error_id}] {public_message}: {exc}", exc_info=True)
    return HTTPException(
        status_code=500,
        detail=f"{public_message} (код ошибки: {error_id})",
    )
