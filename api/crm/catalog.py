# -*- coding: utf-8 -*-
"""Эндпоинты каталога услуг и витрины/продаж косметики."""

import io
import logging
from typing import Optional
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile

from api.crm.schemas import (
    CosmeticItemCreateRequest,
    CosmeticItemUpdateRequest,
    CosmeticSaleRequest,
    ServiceCreateRequest,
    ServiceUpdateRequest,
)
from api.dependencies import verify_crm_auth
from core.errors import safe_internal_error
from core.tenant import enforce_target_store as resolve_target_store
from core.tenant import enforce_user_business_type as resolve_business_type
from database import get_store

logger = logging.getLogger("ai_admin")
router = APIRouter()


@router.get("/services")
@router.get("/crm/services")
async def get_services_endpoint(
    category: Optional[str] = Query(None, description="Категория услуг"),
    search: Optional[str] = Query(None, description="Поиск по названию/описанию"),
    business_type: Optional[str] = Query(None),
    current_user: dict = Depends(verify_crm_auth),
):
    """Возвращает каталог услуг и процедур."""
    b_type = resolve_business_type(current_user, business_type)
    target_store = get_store(b_type)
    return target_store.services.get_services(business_type=b_type, category=category, search=search)


@router.get("/services/categories")
@router.get("/crm/services/categories")
async def get_services_categories_endpoint(
    business_type: Optional[str] = Query(None),
    current_user: dict = Depends(verify_crm_auth),
):
    """Возвращает список категорий услуг."""
    b_type = resolve_business_type(current_user, business_type)
    target_store = get_store(b_type)
    return target_store.services.get_categories(business_type=b_type)


@router.post("/services")
@router.post("/crm/services")
async def create_service_endpoint(
    req: ServiceCreateRequest,
    current_user: dict = Depends(verify_crm_auth),
):
    """Добавляет новую услугу/процедуру в каталог."""
    b_type = resolve_business_type(current_user, req.business_type)
    target_store = get_store(b_type)
    service_id = target_store.services.add_service(
        name=req.name,
        price=req.price,
        price_max=req.price_max,
        category=req.category,
        duration_min=req.duration_min,
        description=req.description,
        indications=req.indications,
        contraindications=req.contraindications,
        business_type=b_type,
        is_active=req.is_active,
    )
    return {"status": "success", "service_id": service_id}


@router.put("/services/{service_id}")
@router.patch("/services/{service_id}")
@router.put("/crm/services/{service_id}")
async def update_service_endpoint(
    service_id: int,
    req: ServiceUpdateRequest,
    business_type: Optional[str] = Query(None),
    current_user: dict = Depends(verify_crm_auth),
):
    """Обновляет параметры услуги."""
    target_store = resolve_target_store(current_user, req.business_type or business_type)
    update_data = {k: v for k, v in req.dict().items() if v is not None}
    res = target_store.services.update_service(service_id, **update_data)
    if res:
        return {"status": "success", "message": "Услуга обновлена"}
    raise HTTPException(status_code=400, detail="Ошибка при обновлении услуги")


@router.delete("/services/{service_id}")
@router.delete("/crm/services/{service_id}")
async def delete_service_endpoint(
    service_id: int,
    business_type: Optional[str] = Query(None),
    current_user: dict = Depends(verify_crm_auth),
):
    """Удаляет услугу из каталога."""
    target_store = resolve_target_store(current_user, business_type)
    res = target_store.services.delete_service(service_id)
    if res:
        return {"status": "success", "message": "Услуга удалена"}
    raise HTTPException(status_code=400, detail="Ошибка при удалении услуги")


@router.get("/cosmetics/catalog")
@router.get("/crm/cosmetics/catalog")
async def get_cosmetics_catalog_endpoint(
    brand: Optional[str] = Query(None, description="Бренд косметики"),
    product_type: Optional[str] = Query(None, description="Тип средства (cream, serum, toner, cleanser)"),
    skin_type: Optional[str] = Query(None, description="Тип кожи (розацеа, акне, антиэйдж)"),
    search: Optional[str] = Query(None, description="Поиск по названию или компонентам"),
    business_type: Optional[str] = Query(None),
    current_user: dict = Depends(verify_crm_auth),
):
    """Возвращает каталог профессиональной косметики с расширенной фильтрацией."""
    b_type = resolve_business_type(current_user, business_type)
    target_store = get_store(b_type)
    return target_store.cosmetics.get_catalog(
        business_type=b_type,
        brand=brand,
        product_type=product_type,
        skin_type=skin_type,
        search=search,
    )


@router.get("/cosmetics/brands")
@router.get("/crm/cosmetics/brands")
async def get_cosmetics_brands_endpoint(
    business_type: Optional[str] = Query(None),
    current_user: dict = Depends(verify_crm_auth),
):
    """Возвращает список брендов косметики."""
    b_type = resolve_business_type(current_user, business_type)
    target_store = get_store(b_type)
    return target_store.cosmetics.get_brands(business_type=b_type)


@router.post("/cosmetics/catalog")
@router.post("/crm/cosmetics/catalog")
async def create_cosmetics_item_endpoint(
    req: CosmeticItemCreateRequest,
    current_user: dict = Depends(verify_crm_auth),
):
    """Добавляет косметическое средство в каталог."""
    b_type = resolve_business_type(current_user, req.business_type)
    target_store = get_store(b_type)
    item_id = target_store.cosmetics.add_catalog_item(
        brand=req.brand,
        name=req.name,
        price=req.price,
        product_type=req.product_type,
        volume=req.volume,
        skin_types=req.skin_types,
        active_ingredients=req.active_ingredients,
        description=req.description,
        usage_protocol=req.usage_protocol,
        lifecycle_days=req.lifecycle_days,
        image_url=req.image_url or "",
        in_stock=req.in_stock,
        business_type=b_type,
    )
    return {"status": "success", "item_id": item_id}


@router.post("/cosmetics/upload-excel")
@router.post("/crm/cosmetics/upload-excel")
async def upload_cosmetics_excel_endpoint(
    file: UploadFile = File(...),
    business_type: Optional[str] = Query(None),
    current_user: dict = Depends(verify_crm_auth),
):
    """Импортирует каталог косметических средств из загруженного Excel файла (.xlsx)."""
    import openpyxl

    b_type = resolve_business_type(current_user, business_type)
    target_store = get_store(b_type)

    if not file.filename.lower().endswith((".xlsx", ".xlsm")):
        raise HTTPException(status_code=400, detail="Поддерживаются только файлы Excel (.xlsx)")

    content = await file.read()
    try:
        wb = openpyxl.load_workbook(io.BytesIO(content), data_only=True)
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
        if len(rows) < 2:
            raise HTTPException(status_code=400, detail="Таблица пуста или не содержит строк с данными")

        imported = 0
        updated = 0

        for r in rows[1:]:
            if not r or len(r) < 5:
                continue
            brand = str(r[2]).strip() if len(r) > 2 and r[2] else "Косметика"
            name = str(r[4]).strip() if len(r) > 4 and r[4] else ""
            if not name:
                continue
            p_type = str(r[6]).strip().lower() if len(r) > 6 and r[6] else "cream"
            volume = str(r[7]).strip() if len(r) > 7 and r[7] else ""
            try:
                price = float(r[8]) if len(r) > 8 and r[8] is not None else 0.0
            except (ValueError, TypeError):
                price = 0.0
            try:
                lifecycle = int(r[9]) if len(r) > 9 and r[9] is not None else 45
            except (ValueError, TypeError):
                lifecycle = 45
            actives = str(r[10]).strip() if len(r) > 10 and r[10] else ""
            skin = str(r[11]).strip() if len(r) > 11 and r[11] else ""
            desc = str(r[12]).strip() if len(r) > 12 and r[12] else ""
            usage = str(r[13]).strip() if len(r) > 13 and r[13] else ""
            img_url = str(r[14]).strip() if len(r) > 14 and r[14] else ""

            catalog = target_store.cosmetics.get_catalog(business_type=b_type, search=name)
            match = next((item for item in catalog if item.get("name") == name), None)

            if match:
                target_store.cosmetics.update_catalog_item(
                    match["id"],
                    brand=brand,
                    product_type=p_type,
                    volume=volume,
                    price=price,
                    skin_types=skin,
                    active_ingredients=actives,
                    description=desc,
                    usage_protocol=usage,
                    lifecycle_days=lifecycle,
                    image_url=img_url,
                    in_stock=1,
                )
                updated += 1
            else:
                target_store.cosmetics.add_catalog_item(
                    brand=brand,
                    name=name,
                    price=price,
                    product_type=p_type,
                    volume=volume,
                    skin_types=skin,
                    active_ingredients=actives,
                    description=desc,
                    usage_protocol=usage,
                    lifecycle_days=lifecycle,
                    image_url=img_url,
                    in_stock=1,
                    business_type=b_type,
                )
                imported += 1

        return {
            "status": "success",
            "message": f"Успешно обработано: {imported} добавлено, {updated} обновлено (всего {imported + updated} позиций)",
            "imported": imported,
            "updated": updated,
            "total": imported + updated,
        }
    except Exception as e:
        raise safe_internal_error(logger, "Ошибка обработки Excel", e)


@router.put("/cosmetics/catalog/{item_id}")
@router.patch("/cosmetics/catalog/{item_id}")
@router.put("/crm/cosmetics/catalog/{item_id}")
async def update_cosmetics_item_endpoint(
    item_id: int,
    req: CosmeticItemUpdateRequest,
    business_type: Optional[str] = Query(None),
    current_user: dict = Depends(verify_crm_auth),
):
    """Обновляет параметры товара в каталоге косметики."""
    target_store = resolve_target_store(current_user, req.business_type or business_type)
    update_data = {k: v for k, v in req.dict().items() if v is not None}
    res = target_store.cosmetics.update_catalog_item(item_id, **update_data)
    if res:
        return {"status": "success", "message": "Товар обновлен"}
    raise HTTPException(status_code=400, detail="Ошибка при обновлении товара")


@router.delete("/cosmetics/catalog/{item_id}")
@router.delete("/crm/cosmetics/catalog/{item_id}")
async def delete_cosmetics_item_endpoint(
    item_id: int,
    business_type: Optional[str] = Query(None),
    current_user: dict = Depends(verify_crm_auth),
):
    """Удаляет товар из каталога косметики."""
    target_store = resolve_target_store(current_user, business_type)
    res = target_store.cosmetics.delete_catalog_item(item_id)
    if res:
        return {"status": "success", "message": "Товар удален из каталога"}
    raise HTTPException(status_code=400, detail="Ошибка при удалении товара")


@router.get("/cosmetics/purchases")
@router.get("/crm/cosmetics/purchases")
async def get_cosmetics_purchases_endpoint(
    client_phone: Optional[str] = Query(None),
    client_id: Optional[int] = Query(None),
    business_type: Optional[str] = Query(None),
    current_user: dict = Depends(verify_crm_auth),
):
    """Возвращает историю покупок косметики и статус расхода средств."""
    target_store = resolve_target_store(current_user, business_type)
    return target_store.cosmetics.get_all_cosmetic_purchases(client_phone=client_phone, client_id=client_id)


@router.post("/cosmetics/sell")
@router.post("/crm/cosmetics/sell")
@router.post("/clients/{client_id}/cosmetics")
async def record_cosmetics_sale_endpoint(
    req: CosmeticSaleRequest,
    current_user: dict = Depends(verify_crm_auth),
):
    """Оформляет продажу косметики клиенту и запускает трекинг расхода."""
    target_store = resolve_target_store(current_user, req.business_type)
    purchase_id = target_store.cosmetics.add_cosmetic_purchase(
        client_id=req.client_id,
        client_name=req.client_name,
        client_phone=req.client_phone,
        product_name=req.product_name,
        product_type=req.product_type,
        price=req.price,
        purchase_date=req.purchase_date,
        lifecycle_days=req.lifecycle_days,
        notes=req.notes,
    )
    return {"status": "success", "purchase_id": purchase_id, "message": "Продажа оформлена, трекер пополнения активирован"}


@router.delete("/cosmetics/purchases/{purchase_id}")
@router.delete("/crm/cosmetics/purchases/{purchase_id}")
async def delete_cosmetics_purchase_endpoint(
    purchase_id: int,
    business_type: Optional[str] = Query(None),
    current_user: dict = Depends(verify_crm_auth),
):
    """Удаляет запись о покупке косметики."""
    target_store = resolve_target_store(current_user, business_type)
    res = target_store.cosmetics.delete_cosmetic_purchase(purchase_id)
    if res:
        return {"status": "success", "message": "Запись о покупке удалена"}
    raise HTTPException(status_code=400, detail="Ошибка при удалении записи о покупке")
