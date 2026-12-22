from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from database import store
from api.dependencies import verify_admin_key, verify_crm_auth
from services.monitoring_service import get_system_health_stats, test_telegram_connectivity

router = APIRouter(dependencies=[Depends(verify_crm_auth)])

@router.get("/debug/sessions", dependencies=[Depends(verify_admin_key)])
async def debug_sessions():
    """Возвращает сырые сессии из БД для дебага."""
    return store.get_all_sessions()

@router.get("/test-telegram")
def test_telegram_endpoint(business_type: str = "gladkaya"):
    """Проверяет подключение к интернету, Telegram Bot API и БД сессий."""
    return test_telegram_connectivity(business_type=business_type)

@router.get("/system-health")
async def system_health_endpoint(
    disk_threshold: float = 90.0,
    ram_threshold: float = 95.0,
    cpu_threshold: float = 95.0
):
    """
    Эндпоинт мониторинга системных ресурсов VPS (место на диске, ОЗУ и CPU) для Uptime Kuma.
    Возвращает HTTP 200 если ресурсы в норме, и HTTP 500 если превышены лимиты.
    """
    status_code, response_payload = get_system_health_stats(
        disk_threshold=disk_threshold,
        ram_threshold=ram_threshold,
        cpu_threshold=cpu_threshold
    )
    return JSONResponse(status_code=status_code, content=response_payload)
