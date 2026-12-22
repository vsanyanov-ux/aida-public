# -*- coding: utf-8 -*-
"""Хелпер совместимости для переадресации mock/patch на фасад services.dialog_engine."""

import sys


def get_call_yandex_gpt():
    de = sys.modules.get("services.dialog_engine")
    if de is not None and hasattr(de, "call_yandex_gpt"):
        return de.call_yandex_gpt
    from llm import call_yandex_gpt

    return call_yandex_gpt


def get_notify_admins_telegram():
    de = sys.modules.get("services.dialog_engine")
    if de is not None and hasattr(de, "notify_admins_telegram"):
        return de.notify_admins_telegram
    from services.telegram_service import notify_admins_telegram

    return notify_admins_telegram


def get_check_booking_slot_availability():
    de = sys.modules.get("services.dialog_engine")
    if de is not None and hasattr(de, "check_booking_slot_availability"):
        return de.check_booking_slot_availability
    from services.chat_service import check_booking_slot_availability

    return check_booking_slot_availability


def get_store_fn():
    de = sys.modules.get("services.dialog_engine")
    if de is not None and hasattr(de, "get_store"):
        return de.get_store
    from database import get_store

    return get_store
