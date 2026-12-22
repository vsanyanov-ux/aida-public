# -*- coding: utf-8 -*-
"""
Модульный пакет `api.crm` (фасад обратной совместимости).
Объединяет суб-роутеры: `clients`, `catalog`, `bookings`, `analytics` и Pydantic-схемы `schemas`.
"""

import logging
from fastapi import APIRouter, Depends

from api.crm.analytics import get_journey_analytics_endpoint, get_roi_analytics_endpoint, router as analytics_router
from api.crm.cockpit import router as cockpit_router
from api.crm.bookings import (
    check_booking_reminders_endpoint,
    create_booking_endpoint,
    delete_booking_endpoint,
    get_bookings_endpoint,
    router as bookings_router,
    update_booking_amount_endpoint,
    update_booking_endpoint,
    update_booking_status_endpoint,
)
from api.crm.catalog import (
    create_cosmetics_item_endpoint,
    create_service_endpoint,
    delete_cosmetics_item_endpoint,
    delete_cosmetics_purchase_endpoint,
    delete_service_endpoint,
    get_cosmetics_brands_endpoint,
    get_cosmetics_catalog_endpoint,
    get_cosmetics_purchases_endpoint,
    get_services_categories_endpoint,
    get_services_endpoint,
    record_cosmetics_sale_endpoint,
    router as catalog_router,
    update_cosmetics_item_endpoint,
    update_service_endpoint,
    upload_cosmetics_excel_endpoint,
)
from api.crm.clients import (
    anonymize_client_endpoint,
    bulk_import_clients_endpoint,
    create_client_endpoint,
    delete_client_endpoint,
    get_client_card_endpoint,
    get_clients_endpoint,
    router as clients_router,
    search_clients_endpoint,
    sync_clients_from_kb_endpoint,
    update_client_endpoint,
)
from api.crm.schemas import (
    BookingAmountUpdateRequest,
    BookingCreateRequest,
    BookingStatusRequest,
    BookingUpdateRequest,
    ClientCreateRequest,
    ClientUpdateRequest,
    CosmeticItemCreateRequest,
    CosmeticItemUpdateRequest,
    CosmeticSaleRequest,
    ServiceCreateRequest,
    ServiceUpdateRequest,
)
from api.dependencies import verify_crm_auth
from core.tenant import enforce_target_store as resolve_target_store
from core.tenant import enforce_user_business_type as resolve_business_type
from database import get_store, store

logger = logging.getLogger("ai_admin")
router = APIRouter(dependencies=[Depends(verify_crm_auth)])
router.include_router(clients_router)
router.include_router(catalog_router)
router.include_router(bookings_router)
router.include_router(analytics_router)
router.include_router(cockpit_router)

__all__ = [
    "router",
    "cockpit_router",
    "store",
    "get_store",
    "resolve_business_type",
    "resolve_target_store",
    "BookingCreateRequest",
    "BookingStatusRequest",
    "BookingAmountUpdateRequest",
    "BookingUpdateRequest",
    "ClientCreateRequest",
    "ClientUpdateRequest",
    "ServiceCreateRequest",
    "ServiceUpdateRequest",
    "CosmeticItemCreateRequest",
    "CosmeticItemUpdateRequest",
    "CosmeticSaleRequest",
    "get_clients_endpoint",
    "create_client_endpoint",
    "get_client_card_endpoint",
    "update_client_endpoint",
    "search_clients_endpoint",
    "sync_clients_from_kb_endpoint",
    "bulk_import_clients_endpoint",
    "anonymize_client_endpoint",
    "delete_client_endpoint",
    "get_services_endpoint",
    "get_services_categories_endpoint",
    "create_service_endpoint",
    "update_service_endpoint",
    "delete_service_endpoint",
    "get_cosmetics_catalog_endpoint",
    "get_cosmetics_brands_endpoint",
    "create_cosmetics_item_endpoint",
    "upload_cosmetics_excel_endpoint",
    "update_cosmetics_item_endpoint",
    "delete_cosmetics_item_endpoint",
    "get_cosmetics_purchases_endpoint",
    "record_cosmetics_sale_endpoint",
    "delete_cosmetics_purchase_endpoint",
    "get_bookings_endpoint",
    "create_booking_endpoint",
    "update_booking_status_endpoint",
    "update_booking_amount_endpoint",
    "update_booking_endpoint",
    "delete_booking_endpoint",
    "check_booking_reminders_endpoint",
    "get_roi_analytics_endpoint",
    "get_journey_analytics_endpoint",
]
