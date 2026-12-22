from typing import Optional
import logging
from fastapi import APIRouter, Depends, Query
from database import store
from core.tenant import enforce_target_store
from api.dependencies import verify_admin_key, verify_crm_auth

logger = logging.getLogger("ai_admin")
router = APIRouter(dependencies=[Depends(verify_crm_auth)])

@router.get("/orders", dependencies=[Depends(verify_crm_auth)])
async def get_orders(
    business_type: Optional[str] = Query(None),
    current_user: dict = Depends(verify_crm_auth),
):
    target_store = enforce_target_store(current_user, business_type)
    return target_store.get_all_orders()

@router.post("/orders/clear", dependencies=[Depends(verify_admin_key)])
async def clear_orders(
    business_type: Optional[str] = Query(None),
    current_user: dict = Depends(verify_crm_auth),
):
    target_store = enforce_target_store(current_user, business_type)
    target_store.clear_orders()
    logger.info("База заказов очищена.")
    return {"status": "success"}

