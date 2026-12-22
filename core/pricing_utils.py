# -*- coding: utf-8 -*-
"""Оценка стоимости услуг/товаров и классификация процедур."""

import re


def estimate_service_price(service_name: str, business_type: str = "gladkaya", default_price: float = 0.0) -> float:
    """Автоматически определяет базовую стоимость услуги или косметики из БД/прайса."""
    if default_price and float(default_price) > 0:
        return float(default_price)

    if not service_name:
        return 0.0

    s_lower = str(service_name).lower().strip()

    try:
        from core.db.store import get_store

        target_store = get_store(business_type)
        if target_store:
            services = []
            if hasattr(target_store, "services") and hasattr(target_store.services, "get_services"):
                services = target_store.services.get_services(business_type=business_type) or []
            elif hasattr(target_store, "get_services"):
                services = target_store.get_services() or []

            best_price = None
            best_score = 0
            s_norm = s_lower.replace("ё", "е")
            s_tokens = {t for t in re.findall(r"[a-zа-я0-9]+", s_norm) if len(t) >= 4}
            for srv in services:
                srv_price = float(srv.get("price") or 0.0)
                if srv_price <= 0:
                    continue
                srv_name = str(srv.get("name") or "").lower().strip().replace("ё", "е")
                if not srv_name:
                    continue
                if srv_name == s_norm or s_norm in srv_name or srv_name in s_norm:
                    return srv_price
                srv_tokens = {t for t in re.findall(r"[a-zа-я0-9]+", srv_name) if len(t) >= 4}
                overlap = len(s_tokens & srv_tokens)
                if overlap > best_score and overlap >= 2:
                    best_score = overlap
                    best_price = srv_price
            if best_price is not None:
                return best_price

            if hasattr(target_store, "cosmetics") and hasattr(target_store.cosmetics, "get_catalog"):
                try:
                    catalog = target_store.cosmetics.get_catalog(business_type=business_type, in_stock_only=False) or []
                    for item in catalog:
                        c_price = float(item.get("price") or 0.0)
                        if c_price <= 0:
                            continue
                        c_name = f"{item.get('brand', '')} {item.get('name', '')}".lower().strip().replace("ё", "е")
                        if s_norm in c_name or c_name in s_norm:
                            return c_price
                except Exception:
                    pass
    except Exception:
        pass

    if any(k in s_lower for k in ("консультаци", "подбор уход", "диагностик", "разбор уход", "разбор косметич", "трихоскопи")):
        return 2000.0
    if any(k in s_lower for k in ("желт", "жёлт", "ретино", "retinol")):
        return 4500.0
    if any(k in s_lower for k in ("пилинг", "карбокси", "biorepeel", "уходовые процедур")):
        return 3500.0
    if "чистк" in s_lower:
        return 3000.0
    if any(k in s_lower for k in ("кератин", "нанопластик")):
        return 20000.0
    if "ботокс" in s_lower and "волос" in s_lower:
        return 15000.0
    if any(k in s_lower for k in ("окрашиван", "сложное окрашиван", "airtouch", "шатуш", "балаяж")):
        return 5000.0
    if any(k in s_lower for k in ("стрижк", "укладк")):
        return 1800.0
    if "маникюр" in s_lower or "педикюр" in s_lower:
        return 1800.0
    if "макияж" in s_lower or "прическ" in s_lower:
        return 3000.0
    if "ресниц" in s_lower:
        return 2200.0
    if any(k in s_lower for k in ("пробный", "пробное", "открытый урок", "знакомство")):
        return 0.0
    if any(k in s_lower for k in ("scratch", "minecraft", "робототехник", "python", "веб", "web", "unity")):
        return 4500.0
    if any(k in s_lower for k in ("ute", "myrica", "virgin hair", "aiva", "celimax", "angiopharm", "sesderma", "bioderma", "крем", "сыворотк", "бальзам", "шампунь")):
        return 2500.0

    return 0.0


def is_procedure_or_service(service_name: str, business_type: str = "") -> bool:
    """Определяет, является ли позиция очной процедурой/услугой."""
    if not service_name:
        return False
    srv_lower = str(service_name).lower().strip()

    try:
        from core.db.store import get_store

        target_store = get_store(business_type)
        if target_store:
            services = []
            if hasattr(target_store, "services") and hasattr(target_store.services, "get_services"):
                services = target_store.services.get_services(business_type=business_type) or []
            elif hasattr(target_store, "get_services"):
                services = target_store.get_services() or []
            for s in services:
                s_name = str(s.get("name") or "").lower().strip()
                if s_name and (s_name == srv_lower or s_name in srv_lower or srv_lower in s_name):
                    return True
    except Exception:
        pass

    proc_keywords = (
        "чистк", "пилинг", "карбокси", "консультац", "диагностик", "урок", "стрижк", "массаж", "прием", "приём",
        "prx", "биоре", "уход", "лифтинг", "rf", "аппарат", "губ", "инъекц", "ботокс", "мезо", "контурн",
        "коллаген", "плазм", "эпиляц", "депиляц", "макияж", "брови", "ресниц", "маникюр", "педикюр",
        "полировк", "окрашиван", "срез", "мыть", "укладк", "спа", "spa", "процедур", "scratch", "minecraft",
        "робототехник", "python", "веб", "web", "unity",
    )
    return any(kw in srv_lower for kw in proc_keywords)
