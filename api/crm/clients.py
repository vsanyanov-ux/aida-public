# -*- coding: utf-8 -*-
"""Эндпоинты управления базой клиентов и карточками 360°."""

import os
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request

from api.crm.schemas import ClientCreateRequest, ClientUpdateRequest
from api.dependencies import verify_crm_auth
from core.audit import record_audit_event
from core.tenant import enforce_target_store as resolve_target_store
from core.tenant import enforce_user_business_type as resolve_business_type

router = APIRouter()


@router.get("/clients")
async def get_clients_endpoint(
    request: Request,
    business_type: Optional[str] = Query(None, description="Идентификатор кабинета (например, gladkaya или test)"),
    current_user: dict = Depends(verify_crm_auth),
):
    """Возвращает список клиентов из изолированной базы данных бизнеса."""
    b_type = resolve_business_type(current_user, business_type)
    target_store = resolve_target_store(current_user, business_type)
    record_audit_event(b_type, current_user, "client.list", target_type="clients", request=request)
    return target_store.get_all_clients()


@router.post("/clients")
async def create_client_endpoint(
    req: ClientCreateRequest,
    request: Request,
    current_user: dict = Depends(verify_crm_auth),
):
    """Создает нового клиента в изолированной базе данных."""
    b_type = resolve_business_type(current_user, req.business_type)
    target_store = resolve_target_store(current_user, req.business_type)
    client_id = target_store.clients.add_client(
        name=req.name,
        phone=req.phone,
        balance=req.balance,
        source=req.source,
        skin_profile=req.skin_profile or "",
        home_care=req.home_care or "",
        birth_date=req.birth_date or "",
        notes=req.notes or "",
        photos_json=req.photos_json or "[]",
    )
    record_audit_event(b_type, current_user, "client.create", target_type="client", target_id=client_id, request=request)
    return {"status": "success", "client_id": client_id}


@router.get("/clients/search")
async def search_clients_endpoint(
    q: str = Query(..., description="Поисковый запрос (имя, телефон, тип кожи)"),
    request: Request = None,
    business_type: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    current_user: dict = Depends(verify_crm_auth),
):
    """Полнотекстовый поиск клиентов по имени, телефону или анамнезу кожи."""
    b_type = resolve_business_type(current_user, business_type)
    target_store = resolve_target_store(current_user, business_type)
    record_audit_event(b_type, current_user, "client.search", target_type="clients", request=request)
    return target_store.clients.search_clients(query_str=q, limit=limit)


@router.get("/clients/{client_id}/card")
@router.get("/clients/{client_id}")
async def get_client_card_endpoint(
    client_id: int,
    request: Request,
    business_type: Optional[str] = Query(None),
    current_user: dict = Depends(verify_crm_auth),
):
    """Возвращает полное 360° досье клиента (анамнез, историю визитов, косметику и LTV)."""
    b_type = resolve_business_type(current_user, business_type)
    target_store = resolve_target_store(current_user, business_type)
    card_data = target_store.clients.get_client_360_card(client_id)
    if not card_data:
        raise HTTPException(status_code=404, detail="Клиент не найден")
    record_audit_event(b_type, current_user, "client.view", target_type="client", target_id=client_id, request=request)
    return card_data


@router.put("/clients/{client_id}")
@router.patch("/clients/{client_id}")
@router.put("/clients/{client_id}/card")
async def update_client_endpoint(
    client_id: int,
    req: ClientUpdateRequest,
    request: Request,
    business_type: Optional[str] = Query(None),
    current_user: dict = Depends(verify_crm_auth),
):
    """Обновляет данные клиента и его 360° карточку."""
    b_type = resolve_business_type(current_user, req.business_type or business_type)
    target_store = resolve_target_store(current_user, req.business_type or business_type)
    res = target_store.clients.update_client(
        client_id=client_id,
        name=req.name,
        phone=req.phone,
        balance=req.balance,
        source=req.source,
        skin_profile=req.skin_profile,
        home_care=req.home_care,
        birth_date=req.birth_date,
        notes=req.notes,
        photos_json=req.photos_json,
    )
    if res:
        record_audit_event(b_type, current_user, "client.update", target_type="client", target_id=client_id, request=request)
        return {"status": "success", "message": "Данные клиента успешно обновлены"}
    raise HTTPException(status_code=400, detail="Ошибка при обновлении данных клиента")


@router.post("/clients/sync-kb")
async def sync_clients_from_kb_endpoint(
    business_type: Optional[str] = Query(None),
    current_user: dict = Depends(verify_crm_auth),
):
    """Принудительно синхронизирует и обогащает профили клиентов из оцифрованной базы знаний тенанта."""
    b_type = resolve_business_type(current_user, business_type)
    target_store = resolve_target_store(current_user, business_type)
    kb_file = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "knowledge_base", b_type, "05_client_cards.txt")
    )
    if os.path.exists(kb_file):
        count = target_store.clients.sync_from_knowledge_base(kb_file)
        return {"status": "success", "synced_count": count}
    raise HTTPException(status_code=404, detail="Файл базы знаний не найден")


@router.post("/clients/bulk-import")
async def bulk_import_clients_endpoint(
    items: list[dict],
    request: Request,
    business_type: Optional[str] = Query(None),
    current_user: dict = Depends(verify_crm_auth),
):
    """Массовый импорт клиентов со встроенной дедупликацией и валидацией."""
    b_type = resolve_business_type(current_user, business_type)
    target_store = resolve_target_store(current_user, business_type)
    imported = target_store.clients.bulk_import(items)
    record_audit_event(
        b_type, current_user, "client.bulk_import", target_type="clients", details=f"count={imported}", request=request
    )
    return {"status": "success", "imported_count": imported}


@router.post("/clients/{client_id}/anonymize")
async def anonymize_client_endpoint(
    client_id: int,
    request: Request,
    business_type: Optional[str] = Query(None),
    current_user: dict = Depends(verify_crm_auth),
):
    """Обезличивает персональные данные клиента по 152-ФЗ (ст. 21) и очищает историю переписки."""
    b_type = resolve_business_type(current_user, business_type)
    target_store = resolve_target_store(current_user, business_type)
    res = target_store.clients.anonymize_client(client_id)
    if not res:
        raise HTTPException(status_code=404, detail="Клиент не найден")
    old_phone = res.get("old_phone") or ""
    if old_phone:
        try:
            target_store.clear_session_by_phone(old_phone)
        except Exception:
            pass
    record_audit_event(
        b_type,
        current_user,
        "client.anonymize",
        target_type="client",
        target_id=client_id,
        request=request,
        details="152-FZ anonymization",
    )
    return {
        "status": "success",
        "client_id": client_id,
        "anonymized_label": res["anonymized_label"],
    }


@router.delete("/clients/{client_id}")
async def delete_client_endpoint(
    client_id: int,
    request: Request,
    business_type: Optional[str] = Query(None),
    current_user: dict = Depends(verify_crm_auth),
):
    """Удаляет клиента из базы данных."""
    b_type = resolve_business_type(current_user, business_type)
    target_store = resolve_target_store(current_user, business_type)
    res = target_store.delete_client(client_id)
    if res:
        record_audit_event(b_type, current_user, "client.delete", target_type="client", target_id=client_id, request=request)
        return {"status": "success", "message": "Клиент удален"}
    raise HTTPException(status_code=400, detail="Ошибка при удалении клиента")
