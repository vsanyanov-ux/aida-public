# -*- coding: utf-8 -*-
"""Гарды диалога, рефлексия слотов, защита от галлюцинаций и валидация дат."""

import logging
import re
from datetime import datetime

from agent_manager import agent_manager
from core.config import YANDEX_API_KEY, YANDEX_FOLDER_ID
from core.phone_utils import is_dummy_phone, is_valid_phone, normalize_phone
from core.tenant import get_tenant_cabinet_address, get_tenant_specialist_name
from core.utils import (
    detect_past_or_invalid_date_in_text,
    estimate_service_price,
    get_booking_horizon_info,
    get_msk_now,
    is_procedure_or_service,
    resolve_date_from_trial_time,
)
from llm import clean_response_text, extract_order_json, trim_history_by_tokens
from services.chat_service import update_session_state
from services.dialog._compat import get_call_yandex_gpt, get_check_booking_slot_availability
from services.dialog.handover import get_verbal_handover_patterns
from services.order_service import (
    extract_delivery_info_from_dialog,
    normalize_order_keys,
    resolve_real_phone,
    validate_order_data,
)

logger = logging.getLogger("ai_admin")


EXPLICIT_BOOKING_PATTERNS = [
    r"\bподтвержда(?:ю|ем|ет|ют|л|ла)\s+(вашу\s+)?запись\b",
    r"\bподтверждение\s+записи\b",
    r"\bподтверждаю\s+(бронь|визит|время|заказ)\b",
    r"\bзапись\s+(подтверждаю|подтверждена|оформлена|создана|зафиксирована)\b",
    r"\bзаписал(а)?\s+вас\b",
    r"\bзаписал(а)?\s+(вас\s+)?на\s+(?:консультаци|процедур|при[её]м|урок|заняти|стрижк|пилинг|\d{1,2}[:\.\s]\d{2})\b",
    r"\bвы\s+записаны\b",
    r"\b(зафиксировал|зафиксировала|забронировал|забронировала)\s+(вас|запись|время|визит)\b",
    r"\bоформил(а)?\s+(для\s+вас\s+)?(заказ|доставку)\b",
    r"\b(заказ|доставка)\s+(оформлен[ао]?|принят[ао]?|сохранен[ао]?|подтвержден[ао]?)\b",
    r"\bперен[её]с(ла)?\s+(вашу\s+)?запись\b",
    r"\bпереношу\s+(вашу\s+)?запись\b",
    r"\bпереписал(а)?\s+(вас|запись)\b",
    r"\bперезаписал(а)?\s+(вас|запись)\b",
    r"\bперенос\s+(вашей\s+)?записи\b",
]


def is_explicit_booking_confirmation(reply_text: str) -> bool:
    """Проверяет, содержит ли ответ модели явное прямое подтверждение записи/заказа."""
    if not reply_text:
        return False
    lower = reply_text.lower()
    clarifying_keywords = (
        "какой", "какая", "какие", "какую", "подскажите", "уточните", "выберите",
        "какой вариант", "какое средство", "какой крем", "какой бренд",
    )
    if "?" in reply_text and any(kw in lower for kw in clarifying_keywords):
        return False
    return any(re.search(p, lower) for p in EXPLICIT_BOOKING_PATTERNS)


def is_hallucinated_booking_confirmation(reply_text: str) -> bool:
    """Проверяет, содержит ли ответ модели ложные утверждения об успешной записи/заказе."""
    if not reply_text:
        return False
    lower = reply_text.lower()

    clarifying_keywords = (
        "какой", "какая", "какие", "какую", "подскажите", "уточните", "выберите",
        "какой вариант", "какое средство", "какой крем", "какой бренд",
    )
    if "?" in reply_text and any(kw in lower for kw in clarifying_keywords):
        return False

    if is_explicit_booking_confirmation(reply_text):
        return True

    softer_patterns = [
        r"\b(жд[её]м|будем\s+ждать|буду\s+ждать)\s+вас\b",
        r"\bждите\s+(яндекс\s+)?доставку\b",
        r"\b(крем|сыворотк|шампунь|бальзам|средство|заказ)\s+будет\s+у\s+вас\b",
        r"\b(отправлю|отправим|доставим)\s+(вам\s+)?(яндекс\s+)?доставк",
        r"\bдо\s+встречи\s+(в\s+кабинете|на\s+строителей|в\s+салоне|на\s+уроке)\b",
    ]
    return any(re.search(p, lower) for p in softer_patterns)


def is_business_autoresponder(text: str) -> bool:
    """Определяет автоматические бизнес-приветствия/автоответчики, на которые бот не отвечает."""
    if not text or not isinstance(text, str):
        return False
    lower = text.lower()
    boilerplate_patterns = (
        r"спасибо\s+за\s+обращение",
        r"благодарим\s+за\s+обращение",
        r"благодарим\s+за\s+сообщение",
        r"постараемся\s+ответить\s+(?:вам\s+)?как\s+можно\s+(?:быстрее|скорее)",
        r"ответим\s+вам\s+в\s+ближайшее\s+время",
        r"свяжемся\s+с\s+вами\s+в\s+ближайшее\s+время",
        r"сейчас\s+(?:нерабочее|внерабочее)\s+время",
        r"бот[- ]?автоответчик",
    )
    if not any(re.search(pat, lower) for pat in boilerplate_patterns):
        return False

    has_business_links_or_channel = any(
        kw in lower
        for kw in ("http://", "https://", "t.me/", "vk.com", "vk.ru", "instagram.com", "chat.whatsapp.com", "вотсап:", "тг-канал:", "инст:", "сообщество вк")
    )
    has_wait_reply = bool(
        re.search(r"постараемся\s+ответить|ответим\s+вам\s+в\s+ближайшее\s+время|сейчас\s+(?:нерабочее|внерабочее)\s+время", lower)
    )
    return has_business_links_or_channel or has_wait_reply


def _is_yellow_peel_qualification_active(
    user_message: str = "",
    session_messages: list = None,
    session_state: dict = None,
    business_type: str = "gladkaya",
) -> bool:
    biz = (business_type or "gladkaya").lower().strip()
    if biz not in ("gladkaya", "salon", "cosmetology"):
        return False
    chunks = [user_message or ""]
    if session_messages:
        for msg in session_messages[-6:]:
            if isinstance(msg, dict):
                chunks.append(str(msg.get("text", "")))
    if session_state and session_state.get("reactivation_message"):
        chunks.append(str(session_state.get("reactivation_message", "")))
    ctx = " ".join(chunks).lower()
    if not re.search(r"(?:желт\w*|жёлт\w*|ретинол\w*|ретиноев\w*)\s*(?:\([^)]+\)\s*)?пилинг\w*", ctx):
        return False
    if any(m in ctx for m in ("татьяна уже ответила", "можно делать", "одобрил", "перенес", "отмен")):
        return False
    return True


def _normalize_and_enrich_order(order_data: dict, session_messages: list, business_type: str, session_id: str) -> dict:
    """Обогащает адрес доставки, кабинетные координаты и сумму заказа из прайса."""
    if not order_data.get("business_type"):
        order_data["business_type"] = business_type

    target_service = order_data.get("service") or order_data.get("items") or ""
    if isinstance(target_service, list):
        target_service = ", ".join(str(s) for s in target_service)

    is_proc = is_procedure_or_service(target_service, business_type=business_type)
    if is_proc:
        cab_addr = get_tenant_cabinet_address(business_type)
        try:
            from database import get_store

            t_store = get_store(business_type)
            u = t_store.get_user_by_id(1) or (t_store.get_all_users()[0] if t_store.get_all_users() else None)
            if u and (u.get("salon_address") or "").strip():
                cab_addr = u.get("salon_address").strip()
        except Exception:
            pass
        formatted_cab = f"🏢 Кабинет: {cab_addr}" if cab_addr and cab_addr != "Кабинет" else "🏢 Кабинет"
        order_data["address"] = formatted_cab
        order_data["delivery_type"] = formatted_cab
    elif not order_data.get("address"):
        found_addr = extract_delivery_info_from_dialog(session_messages, business_type=business_type)
        if found_addr:
            order_data["address"] = found_addr
            order_data["delivery_type"] = found_addr

    if not is_proc and order_data.get("address"):
        all_text = " ".join([m.get("text", "") for m in session_messages])
        cur_addr = str(order_data.get("address", "")).strip()
        if "яндекс" in all_text.lower() and "яндекс" not in cur_addr.lower() and "самовывоз" not in cur_addr.lower():
            cur_addr = f"{cur_addr} (Яндекс Доставка)"
            order_data["address"] = cur_addr
            order_data["delivery_type"] = cur_addr
        elif ("сдэк" in all_text.lower() or "cdek" in all_text.lower()) and "сдэк" not in cur_addr.lower() and "самовывоз" not in cur_addr.lower():
            cur_addr = f"{cur_addr} (СДЭК)"
            order_data["address"] = cur_addr
            order_data["delivery_type"] = cur_addr

    cur_amount = order_data.get("amount") or order_data.get("price") or 0.0
    try:
        cur_amount_val = float(cur_amount or 0.0)
    except (ValueError, TypeError):
        cur_amount_val = 0.0

    if cur_amount_val <= 0.0 and target_service:
        est_price = estimate_service_price(target_service, business_type=business_type)
        if est_price > 0:
            order_data["amount"] = est_price

    update_session_state(session_id, order_data, business_type=business_type)
    return order_data


def _check_slot_with_reflection(
    session_id: str,
    ai_raw_reply: str,
    order_data: dict,
    business_type: str,
    agent,
    session_messages: list,
    active_store,
    trace_id: str,
    additional_context: str,
) -> tuple[str, dict]:
    """Проверяет занятость слота и выполняет рефлексию при конфликте расписания."""
    if not (order_data and "check_slot" in agent.features):
        return ai_raw_reply, order_data

    check_slot_fn = get_check_booking_slot_availability()
    is_free, system_feedback = check_slot_fn(session_id, order_data, business_type)
    if not is_free:
        logger.warning(f"[DialogEngine] Сессия {session_id}. Занятый слот. Повторный запрос к LLM.")
        cleaned_raw = (
            re.sub(
                r"\\*\[\\*ORDER\\*[-_]\\*JSON\\*\].*?\\*\[\\*\/\\*ORDER\\*[-_]\\*JSON\\*\]",
                "",
                ai_raw_reply,
                flags=re.DOTALL | re.IGNORECASE,
            ).strip()
            or "Минутку, сейчас проверю расписание..."
        )

        reflection_messages = [
            m
            for m in session_messages[:-1]
            if not (isinstance(m, dict) and str(m.get("text", "")).strip().startswith("<system_feedback>"))
        ]
        reflection_messages.append({"role": "assistant", "text": cleaned_raw})
        reflection_messages.append({"role": "user", "text": system_feedback})

        history = trim_history_by_tokens(reflection_messages)
        call_llm_fn = get_call_yandex_gpt()
        ai_raw_reply = call_llm_fn(
            YANDEX_API_KEY,
            YANDEX_FOLDER_ID,
            history,
            business_type,
            session_id=session_id,
            trace_id=trace_id,
            additional_context=additional_context,
        )
        if session_messages and isinstance(session_messages[-1], dict) and session_messages[-1].get("role") == "assistant":
            session_messages[-1] = {"role": "assistant", "text": ai_raw_reply}
        else:
            session_messages.append({"role": "assistant", "text": ai_raw_reply})
        active_store.save_session_messages(session_id, session_messages)
        order_data = extract_order_json(ai_raw_reply)
        order_data = normalize_order_keys(order_data, business_type)
        if order_data:
            update_session_state(session_id, order_data, business_type=business_type)
    return ai_raw_reply, order_data


def _reflect_llm_correction(
    session_messages: list,
    feedback_text: str,
    cleaned_reply: str,
    business_type: str,
    session_id: str,
    trace_id: str,
    additional_context: str,
    active_store,
) -> tuple[str, dict, str]:
    """Выполняет цикл рефлексии: добавляет feedback, делает повторный вызов LLM и обновляет стейт."""
    reflection_messages = [
        m
        for m in session_messages[:-1]
        if not (isinstance(m, dict) and str(m.get("text", "")).strip().startswith("<system_feedback>"))
    ]
    reflection_messages.append({"role": "assistant", "text": cleaned_reply if cleaned_reply.strip() else "..."})
    reflection_messages.append({"role": "user", "text": feedback_text})
    history = trim_history_by_tokens(reflection_messages)
    call_llm_fn = get_call_yandex_gpt()
    ai_raw_reply = call_llm_fn(
        YANDEX_API_KEY,
        YANDEX_FOLDER_ID,
        history,
        business_type,
        session_id=session_id,
        trace_id=trace_id,
        additional_context=additional_context,
    )
    if session_messages and isinstance(session_messages[-1], dict) and session_messages[-1].get("role") == "assistant":
        session_messages[-1] = {"role": "assistant", "text": ai_raw_reply}
    else:
        session_messages.append({"role": "assistant", "text": ai_raw_reply})
    active_store.save_session_messages(session_id, session_messages)
    order_data = extract_order_json(ai_raw_reply)
    order_data = normalize_order_keys(order_data, business_type)
    if order_data:
        update_session_state(session_id, order_data, business_type=business_type)
    cleaned_reply = clean_response_text(ai_raw_reply)
    return ai_raw_reply, order_data, cleaned_reply


def _guard_hallucinated_booking(
    session_id: str,
    ai_raw_reply: str,
    order_data: dict,
    cleaned_reply: str,
    business_type: str,
    sender_phone: str,
    chat_id: str,
    client_name: str,
    session_messages: list,
    active_store,
    trace_id: str,
    additional_context: str,
) -> tuple[str, dict, str]:
    """Проверяет и предотвращает галлюцинации подтверждения записи без реального [ORDER_JSON]."""
    sess_phone = resolve_real_phone(
        sender_phone=sender_phone,
        chat_id=chat_id,
        client_name=client_name,
        store=active_store,
        session_id=session_id,
    )
    if not sess_phone or not is_valid_phone(sess_phone):
        logger.warning(
            f"[DialogEngine] Сессия {session_id}. Обнаружено преждевременное подтверждение без телефона: '{cleaned_reply[:70]}...'. Рефлексия LLM."
        )
        fb_text = (
            "<system_feedback>Внимание: Вы сообщили клиенту о записи/оформлении заказа ('записал вас'/'ждем вас'/'ждите доставку'), "
            "но контактный номер телефона клиента не получен и блок [ORDER_JSON] не сформирован! Запись НЕ создана. "
            "Пожалуйста, НЕ подтверждайте запись, а вежливо уточните у клиента его контактный номер телефона для завершения оформления.</system_feedback>"
        )
    else:
        logger.warning(
            f"[DialogEngine] Сессия {session_id}. Обнаружено подтверждение заказа/доставки без блока [ORDER_JSON] при известном телефоне '{sess_phone}'. Рефлексия LLM."
        )
        fb_text = (
            f"<system_feedback>Внимание: Вы подтвердили клиенту запись или доставку заказа ('{cleaned_reply[:60]}...'), "
            f"но забыли прикрепить блок [ORDER_JSON] в конце ответа! Телефон клиента: {sess_phone}. Заказ/запись НЕ создана в CRM. "
            f"Пожалуйста, подтвердите заказ клиенту и ОБЯЗАТЕЛЬНО прикрепите в конце блок [ORDER_JSON] с полями: "
            f"client_name, phone (укажите {sess_phone}), service (наименование товара/услуги), booking_time (согласованная дата и время), address (адрес доставки или самовывоз).</system_feedback>"
        )

    return _reflect_llm_correction(
        session_messages=session_messages,
        feedback_text=fb_text,
        cleaned_reply=cleaned_reply,
        business_type=business_type,
        session_id=session_id,
        trace_id=trace_id,
        additional_context=additional_context,
        active_store=active_store,
    )


def _guard_booking_horizon_and_past(
    session_id: str,
    user_message: str,
    ai_raw_reply: str,
    order_data: dict,
    cleaned_reply: str,
    business_type: str,
    session_messages: list,
    active_store,
    trace_id: str,
    additional_context: str,
) -> tuple[str, dict, str]:
    """Проверяет прошедшие даты и горизонт бронирования."""
    max_horizon_days, horizon_desc = get_booking_horizon_info(business_type)
    is_invalid_date, date_reason, matched_date_phrase = detect_past_or_invalid_date_in_text(
        user_message, max_days_ahead=max_horizon_days, business_type=business_type
    )
    if not (is_invalid_date and matched_date_phrase):
        return ai_raw_reply, order_data, cleaned_reply

    reply_lower = cleaned_reply.lower()
    if any(kw in reply_lower for kw in ("прошл", "уже", "сегодня", "на год вперед", "ближайш", "горизонт", "не ведет")):
        return ai_raw_reply, order_data, cleaned_reply

    logger.warning(
        f"[DialogEngine] Сессия {session_id}. Клиент запросил невалидную дату '{matched_date_phrase}' ({date_reason}), а ИИ согласился. Рефлексия LLM."
    )
    today_dt = get_msk_now().date()
    months_ru = {
        1: "января", 2: "февраля", 3: "марта", 4: "апреля", 5: "мая", 6: "июня",
        7: "июля", 8: "августа", 9: "сентября", 10: "октября", 11: "ноября", 12: "декабря",
    }
    today_str = f"{today_dt.day} {months_ru.get(today_dt.month, '')}"
    if date_reason == "past":
        fb_text = (
            f"<system_feedback>Внимание: Клиент попросил записать его на дату, которая уже прошла ({matched_date_phrase}, сегодня {today_str}). "
            f"Запись на прошедшие даты и на год вперед не ведется! Категорически запрещено соглашаться на эту дату или подтверждать запись. "
            f"Пожалуйста, вежливо объясните клиенту, что {matched_date_phrase} уже прошло, и предложите записаться на актуальные ближайшие свободные дни и время.</system_feedback>"
        )
    else:
        fb_text = (
            f"<system_feedback>Внимание: Клиент попросил записать его на дату слишком далеко в будущем ({matched_date_phrase}). "
            f"Запись на год вперед не ведется (горизонт записи — до {horizon_desc}). Пожалуйста, вежливо объясните это клиенту и предложите выбрать дату в пределах допустимого горизонта.</system_feedback>"
        )

    return _reflect_llm_correction(
        session_messages=session_messages,
        feedback_text=fb_text,
        cleaned_reply=cleaned_reply,
        business_type=business_type,
        session_id=session_id,
        trace_id=trace_id,
        additional_context=additional_context,
        active_store=active_store,
    )


def _apply_dialog_guardrails(
    session_id: str,
    user_message: str,
    ai_raw_reply: str,
    order_data: dict,
    cleaned_reply: str,
    business_type: str,
    sender_phone: str,
    chat_id: str,
    client_name: str,
    session_messages: list,
    active_store,
    trace_id: str,
    additional_context: str,
    is_unpause_trigger: bool = False,
) -> tuple[str, dict, str]:
    """Применяет гарды: валидацию заказа, защиту от галлюцинаций брони и контроль дат."""
    if order_data:
        raw_order_phone = order_data.get("phone", "")
        if not is_valid_phone(raw_order_phone) or is_dummy_phone(raw_order_phone):
            found_phone = resolve_real_phone(
                order_phone=raw_order_phone,
                sender_phone=sender_phone,
                chat_id=chat_id,
                client_name=client_name or order_data.get("client_name"),
                store=active_store,
                session_id=session_id,
            )
            if not (found_phone and is_valid_phone(found_phone)):
                for msg in reversed(session_messages):
                    if isinstance(msg, dict) and msg.get("role") == "user":
                        msg_txt = str(msg.get("text") or "")
                        for cand in re.findall(r"(?:\+7|8|7)[\s\-\(\)]*(?:\d[\s\-\(\)]*){10}", msg_txt):
                            norm_cand = normalize_phone(cand)
                            if is_valid_phone(norm_cand):
                                found_phone = norm_cand
                                break
                        if found_phone and is_valid_phone(found_phone):
                            break
            order_data["phone"] = found_phone if (found_phone and is_valid_phone(found_phone)) else ""
            update_session_state(session_id, order_data, business_type=business_type)

    if order_data and not is_unpause_trigger and (business_type or "gladkaya").lower().strip() in ("gladkaya", "salon", "cosmetology"):
        from services.slots_service import _is_non_blocking_retail_delivery

        is_retail = _is_non_blocking_retail_delivery(
            {
                "service_name": order_data.get("service") or "",
                "notes": f"{order_data.get('address') or ''} {order_data.get('delivery_type') or ''}",
            }
        )
        if not is_retail:
            cur_st = (active_store.get_session_state(session_id) or {}) if active_store else {}
            has_op_approval = bool(cur_st.get("last_operator_message_time"))
            b_time_str = str(order_data.get("booking_time") or order_data.get("appointment_time") or "")
            res_sunday = resolve_date_from_trial_time(b_time_str)
            if res_sunday and not has_op_approval:
                try:
                    if datetime.strptime(res_sunday, "%Y-%m-%d").weekday() == 6:
                        spec_name = get_tenant_specialist_name(business_type) or "мастером"
                        logger.warning(
                            f"[DialogEngine] Сессия {session_id}. Попытка автономной записи на воскресенье ({res_sunday}) без согласования с мастером."
                        )
                        ai_raw_reply, order_data, cleaned_reply = _reflect_llm_correction(
                            session_messages=session_messages,
                            feedback_text=(
                                "<system_feedback>ВНИМАНИЕ! Выбранная дата приходится на ВОСКРЕСЕНЬЕ. "
                                f"Воскресенье НЕ выходной, но запись ведётся строго по индивидуальному согласованию со специалистом ({spec_name})! "
                                "КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО самостоятельно выводить тег [ORDER_JSON] на воскресенье! "
                                "Вежливо сообщите клиенту, что уточните возможность приёма в воскресенье, и добавьте [TRANSFER_TO_HUMAN].</system_feedback>"
                            ),
                            cleaned_reply=cleaned_reply,
                            business_type=business_type,
                            session_id=session_id,
                            trace_id=trace_id,
                            additional_context=additional_context,
                            active_store=active_store,
                        )
                except Exception:
                    pass

    if order_data:
        is_valid, err_msg = validate_order_data(order_data, business_type)
        if not is_valid:
            logger.warning(f"[DialogEngine] Сессия {session_id}. Валидация провалена: {err_msg}. Рефлексия LLM.")
            ai_raw_reply, order_data, cleaned_reply = _reflect_llm_correction(
                session_messages=session_messages,
                feedback_text=(
                    f"<system_feedback>Запись/Заказ НЕ оформлен. Обнаружена ошибка валидации: {err_msg}. "
                    "Не выводите тег [ORDER_JSON] и не пишите 'записал вас'! Пожалуйста, вежливо переспросите у клиента недостающие данные.</system_feedback>"
                ),
                cleaned_reply=cleaned_reply,
                business_type=business_type,
                session_id=session_id,
                trace_id=trace_id,
                additional_context=additional_context,
                active_store=active_store,
            )

    reply_lower = cleaned_reply.lower()
    user_lower = (user_message or "").lower()
    patterns = get_verbal_handover_patterns(business_type)
    is_verbal_handover = (not order_data) and any(re.search(p, reply_lower) for p in patterns)
    is_llm_handover = bool(
        re.search(r"\\*\[\\*TRANSFER\\*[-_]\\*TO\\*[-_]\\*(?:HUMAN|OPERATOR|ADMIN)\\*\]", ai_raw_reply, re.IGNORECASE)
    )
    should_handover = is_llm_handover or is_verbal_handover

    has_active_crm_booking = False
    if active_store and hasattr(active_store, "get_client_bookings_summary"):
        try:
            summary = active_store.get_client_bookings_summary(phone=sender_phone, name=client_name)
            has_active_crm_booking = bool(summary.get("active"))
        except Exception as e:
            logger.debug(f"[DialogEngine] Ошибка проверки активных броней: {e}")

    recent_user_text = " ".join(
        str(m.get("text", "")) for m in session_messages[-3:] if isinstance(m, dict) and m.get("role") == "user"
    ).lower()
    is_reschedule_or_new_request = (
        any(kw in reply_lower for kw in ("перенес", "перенёс", "переношу", "переписал", "перезаписал"))
        or any(
            kw in user_lower
            for kw in ("запиш", "записат", "перенес", "перезапи", "поменя", "другое время", "оформ", "достав", "заказат", "купит")
        )
        or any(
            kw in recent_user_text
            for kw in ("запиш", "записат", "перенес", "перезапи", "поменя", "другое время", "оформ", "достав", "заказат", "купит")
        )
    )

    is_explicit = is_explicit_booking_confirmation(cleaned_reply)
    is_hallucinated = is_hallucinated_booking_confirmation(cleaned_reply)

    # Триггерим гард если:
    # 1. Ответ содержит ЯВНОЕ прямое подтверждение записи/заказа (is_explicit), но блока order_data нет — ВСЕГДА!
    # 2. Или ответ содержит мягкие фразы («ждём вас»), но у клиента НЕТ активной брони в CRM (или он в процессе новой записи)
    should_guard_booking = (not order_data) and not should_handover and (
        is_explicit
        or (is_hallucinated and (not has_active_crm_booking or is_reschedule_or_new_request))
    )

    if should_guard_booking:
        ai_raw_reply, order_data, cleaned_reply = _guard_hallucinated_booking(
            session_id,
            ai_raw_reply,
            order_data,
            cleaned_reply,
            business_type,
            sender_phone,
            chat_id,
            client_name,
            session_messages,
            active_store,
            trace_id,
            additional_context,
        )
        if not order_data and is_explicit:
            from core.llm.parsing import extract_verbal_order_json
            sess_phone = resolve_real_phone(
                sender_phone=sender_phone,
                chat_id=chat_id,
                client_name=client_name,
                store=active_store,
                session_id=session_id,
            )
            v_order = extract_verbal_order_json(
                cleaned_reply,
                phone=sess_phone or sender_phone or "",
                client_name=client_name or "",
                business_type=business_type,
            )
            if v_order:
                logger.info(f"[DialogEngine] Сессия {session_id}. Активирован verbal order fallback: {v_order}")
                order_data = v_order

        if order_data:
            order_data = _normalize_and_enrich_order(order_data, session_messages, business_type, session_id)
            agent_obj = agent_manager.get_agent(business_type)
            ai_raw_reply, order_data = _check_slot_with_reflection(
                session_id,
                ai_raw_reply,
                order_data,
                business_type,
                agent_obj,
                session_messages,
                active_store,
                trace_id,
                additional_context,
            )
            cleaned_reply = clean_response_text(ai_raw_reply)

    if order_data and (
        any(kw in user_lower for kw in ("перенес", "перенос", "перезапи", "поменять время", "сместить запись"))
        or any(kw in reply_lower for kw in ("перенес", "перенёс", "переношу", "переписал", "перезаписал"))
    ):
        order_data["is_reschedule"] = True

    ai_raw_reply, order_data, cleaned_reply = _guard_booking_horizon_and_past(
        session_id,
        user_message,
        ai_raw_reply,
        order_data,
        cleaned_reply,
        business_type,
        session_messages,
        active_store,
        trace_id,
        additional_context,
    )

    if not is_unpause_trigger and not str(user_message).startswith("<system_feedback>"):
        from core.adk_callbacks import evaluate_cosmetology_safety

        passed, _, critique, safe_override = evaluate_cosmetology_safety(
            response_text=ai_raw_reply,
            history=session_messages,
            user_query=user_message,
            business_type=business_type,
        )
        if not passed and safe_override:
            logger.warning(f"[DialogEngine] Сессия {session_id}. Финальный гард перехватил ответ ({critique}).")
            ai_raw_reply = safe_override
            order_data = {}
            cleaned_reply = clean_response_text(safe_override)
            if session_messages and isinstance(session_messages[-1], dict) and session_messages[-1].get("role") == "assistant":
                session_messages[-1]["text"] = cleaned_reply
                active_store.save_session_messages(session_id, session_messages)

    return ai_raw_reply, order_data, cleaned_reply
