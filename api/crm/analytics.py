# -*- coding: utf-8 -*-
"""Эндпоинты сквозной аналитики, юнит-экономики ROI и Customer Journey."""

from typing import Optional
from fastapi import APIRouter, Depends, Query

from api.dependencies import verify_crm_auth
from core.tenant import enforce_target_store as resolve_target_store

router = APIRouter()


@router.get("/analytics/roi")
async def get_roi_analytics_endpoint(
    month: Optional[str] = Query(None, description="Месяц в формате YYYY-MM (по умолчанию текущий)"),
    token_cost: float = Query(500.0, description="Затраты на токены LLM (руб)"),
    server_cost: float = Query(500.0, description="Затраты на сервер/VPS (руб)"),
    messenger_cost: float = Query(2500.0, description="Затраты на мессенджеры/WhatsApp (руб)"),
    margin_percent: float = Query(100.0, ge=0.0, le=100.0, description="Маржинальность бизнеса (%)"),
    business_type: Optional[str] = Query(None),
    current_user: dict = Depends(verify_crm_auth),
):
    """Рассчитывает сквозную финансовую аналитику, окупаемость (ROI) и юнит-экономику."""
    target_store = resolve_target_store(current_user, business_type)
    raw_data = target_store.get_roi_analytics(month=month)
    journey_data = (
        target_store.get_journey_analytics(month=month, business_type=business_type)
        if hasattr(target_store, "get_journey_analytics")
        else {}
    )

    total_expenses = float(token_cost + server_cost + messenger_cost)
    gross_revenue = float(raw_data.get("gross_revenue", 0.0))
    gross_margin_profit = round(gross_revenue * (float(margin_percent) / 100.0), 2)
    net_profit = round(gross_margin_profit - total_expenses, 2)

    roi_percent = round((net_profit / total_expenses * 100.0), 1) if total_expenses > 0 else 0.0
    completed_count = raw_data.get("completed_bookings_count", 0)
    cac = round(total_expenses / completed_count, 2) if completed_count > 0 else 0.0

    total_sessions = raw_data.get("total_sessions", 0)
    total_bookings = raw_data.get("total_bookings", 0)
    saved_minutes = (total_sessions * 20) + (total_bookings * 15)
    saved_hours = round(saved_minutes / 60.0, 1)

    return {
        "status": "success",
        "month": raw_data.get("month"),
        "funnel": {
            "total_dialogs": total_sessions,
            "total_new_clients": raw_data.get("total_clients", 0),
            "total_bookings": total_bookings,
            "completed_clients": completed_count,
            "conversion_dialog_to_booking": round((total_bookings / total_sessions * 100.0), 1) if total_sessions > 0 else 0.0,
            "conversion_booking_to_paid": round((completed_count / total_bookings * 100.0), 1) if total_bookings > 0 else 0.0,
        },
        "journey": journey_data,
        "financials": {
            "gross_revenue": gross_revenue,
            "margin_percent": float(margin_percent),
            "gross_margin_profit": gross_margin_profit,
            "revenue_split": journey_data.get("revenue_split", {"services": gross_revenue, "cosmetics": 0.0, "total": gross_revenue}),
            "expenses": {
                "token_cost": token_cost,
                "server_cost": server_cost,
                "messenger_cost": messenger_cost,
                "total_expenses": total_expenses,
            },
            "net_profit": net_profit,
            "roi_percent": roi_percent,
            "average_order_value": raw_data.get("average_order_value", 0.0),
            "cac": cac,
            "saved_labor_hours": saved_hours,
        },
        "attributed_bookings": raw_data.get("bookings", []),
        "new_clients": raw_data.get("new_clients", []),
    }


@router.get("/analytics/journey")
async def get_journey_analytics_endpoint(
    month: Optional[str] = Query(None, description="Месяц в формате YYYY-MM (по умолчанию текущий)"),
    business_type: Optional[str] = Query(None),
    current_user: dict = Depends(verify_crm_auth),
):
    """Возвращает детальную карту пути клиента (Customer Journey Map)."""
    target_store = resolve_target_store(current_user, business_type)
    if hasattr(target_store, "get_journey_analytics"):
        data = target_store.get_journey_analytics(month=month, business_type=business_type)
        return {"status": "success", "journey": data}
    return {"status": "success", "journey": {}}
