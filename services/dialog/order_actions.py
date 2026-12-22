# -*- coding: utf-8 -*-
"""Выполнение инструментов CRM (отмена и создание записей/заказов), памятки и 152-ФЗ."""

import logging
import re

from core.phone_utils import is_valid_phone, normalize_phone
from llm import clean_response_text, extract_cancel_json
from services.order_service import resolve_real_phone, validate_order_data

logger = logging.getLogger("ai_admin")

WEB_CHAT_MAX_BOOKINGS_PER_SESSION = 2


def _apply_order_and_cancel_tools(
    session_id: str,
    ai_raw_reply: str,
    order_data: dict,
    cleaned_reply: str,
    business_type: str,
    sender_phone: str,
    chat_id: str,
    client_name: str,
    session_state: dict,
    active_store,
    channel: str = "",
) -> tuple[bool, str]:
    """Выполняет отмену записи или создание лида/заказа в CRM через ADK Tool Dispatcher."""
    is_web_channel = (str(channel or "").strip().lower() == "web") or str(session_id or "").startswith("web_")

    cancel_data = extract_cancel_json(ai_raw_reply)
    if cancel_data:
        logger.info(f"[DialogEngine] Сессия {session_id}. Отмена записи от ИИ: {cancel_data}")
        if is_web_channel:
            logger.warning(
                f"[Security] Blocked unauthenticated web-chat cancellation attempt in session {session_id} ({business_type})"
            )
            cleaned_reply = (
                "В целях безопасности отменить или перенести запись через анонимный веб-чат нельзя. "
                "Пожалуйста, напишите нам в мессенджер с номера, на который оформлена запись, или свяжитесь с администратором."
            )
            if order_data and isinstance(order_data, dict):
                act_low = str(order_data.get("action", "")).lower()
                st_low = str(order_data.get("status", "")).lower()
                if act_low in ("cancel", "cancelled", "отмена", "отменить") or st_low in ("cancelled", "отменен", "отменено"):
                    order_data = {}
        else:
            verified_raw_phone = (
                sender_phone
                or session_state.get("real_phone")
                or session_state.get("phone")
                or resolve_real_phone(
                    order_phone=None,
                    sender_phone=sender_phone,
                    chat_id=chat_id,
                    client_name=client_name,
                    store=active_store,
                    session_id=session_id,
                )
            )
            verified_phone = normalize_phone(verified_raw_phone) if verified_raw_phone else ""
            raw_requested_phone = cancel_data.get("phone") or ""
            requested_phone = normalize_phone(raw_requested_phone) if raw_requested_phone else ""

            cancel_blocked = False
            if verified_phone and is_valid_phone(verified_phone):
                if requested_phone and is_valid_phone(requested_phone) and requested_phone[-10:] != verified_phone[-10:]:
                    logger.warning(
                        f"[Security] Blocked cross-client cancellation in session {session_id}: "
                        f"verified sender tried to cancel another phone"
                    )
                    cleaned_reply = (
                        "В целях безопасности я могу отменить только вашу собственную запись, оформленную на этот номер телефона. "
                        "Для отмены другой записи напишите с того же номера или обратитесь к администратору."
                    )
                    cancel_blocked = True
                resolved_cancel_phone = verified_phone
            elif requested_phone and is_valid_phone(requested_phone):
                logger.warning(
                    f"[Security] Blocked cancellation by unverified phone in session {session_id} (no verified sender_phone)"
                )
                cleaned_reply = (
                    "В целях безопасности я не могу отменить запись по произвольному номеру без подтверждения владельца. "
                    "Пожалуйста, напишите с номера, на который оформлена запись, или обратитесь к администратору."
                )
                cancel_blocked = True
                resolved_cancel_phone = ""
            else:
                resolved_cancel_phone = ""

            if not cancel_blocked:
                resolved_client_name = (
                    cancel_data.get("client_name")
                    or client_name
                    or session_state.get("client_name")
                    or session_state.get("name")
                    or "Клиент"
                )
                from core.tools import execute_tool_call

                execute_tool_call(
                    "cancel_appointment",
                    {
                        "phone": resolved_cancel_phone,
                        "client_name": resolved_client_name,
                        "booking_time": cancel_data.get("booking_time", ""),
                        "business_type": business_type,
                        "reason": cancel_data.get("reason", "Отмена по запросу клиента"),
                        "confirmed": True,
                    },
                    session_id=session_id,
                    business_type=business_type,
                )
            if order_data and isinstance(order_data, dict):
                act_low = str(order_data.get("action", "")).lower()
                st_low = str(order_data.get("status", "")).lower()
                if act_low in ("cancel", "cancelled", "отмена", "отменить") or st_low in ("cancelled", "отменен", "отменено"):
                    order_data = {}

    order_created = False
    if order_data:
        is_valid, _ = validate_order_data(order_data, business_type)
        if is_valid:
            web_bookings_count = int(session_state.get("web_bookings_count") or 0) if is_web_channel else 0
            if is_web_channel:
                if order_data.get("is_reschedule"):
                    logger.warning(
                        f"[Security] Stripped is_reschedule=True in anonymous web-chat session {session_id}"
                    )
                    order_data["is_reschedule"] = False
                if web_bookings_count >= WEB_CHAT_MAX_BOOKINGS_PER_SESSION:
                    logger.warning(
                        f"[Security] Web-chat booking limit ({WEB_CHAT_MAX_BOOKINGS_PER_SESSION}) reached for session {session_id}"
                    )
                    cleaned_reply = (
                        "Вы достигли лимита онлайн-записей в одной веб-сессии. "
                        "Для оформления дополнительной записи или изменения времени обратитесь, пожалуйста, к администратору."
                    )
                    return False, cleaned_reply

            logger.info(f"[DialogEngine] Сессия {session_id}. Валидный заказ: {order_data}. Отправка в CRM через ADK...")
            from core.tools import execute_tool_call

            srv_name_lower = str(order_data.get("service", "")).lower()
            is_proc = any(
                kw in srv_name_lower
                for kw in ("чистк", "пилинг", "карбокси", "консультац", "диагностик", "разбор", "урок", "стрижк", "массаж", "прием")
            )
            cosm_kw = (
                "крем", "сыворотк", "бальзам", "шампунь", "маск", "тоник", "лосьон", "флюид",
                "ute", "myrica", "virgin", "aiva", "celimax", "sesderma", "angio", "bioderma", "доставка", "покупк", "товар",
            )
            is_cosmetic = (
                not is_proc
                and any(kw in srv_name_lower for kw in cosm_kw)
            )
            tool_name = "create_cosmetic_order" if is_cosmetic else "book_cabinet_appointment"
            crm_result = execute_tool_call(tool_name, order_data, session_id=session_id, business_type=business_type)

            if crm_result.get("result") == "success" or crm_result.get("status") == "success":
                order_created = True
                if is_web_channel:
                    session_state["web_bookings_count"] = web_bookings_count + 1
                    active_store.save_session_state(session_id, session_state)
                logger.info(f"[DialogEngine] Сессия {session_id}. Запись успешно создана в CRM через ADK Tool '{tool_name}'!")
                if session_state.pop("checked_date", None) is not None or session_state.pop("checked_time", None) is not None:
                    active_store.save_session_state(session_id, session_state)

                from core.tenant import get_tenant_cabinet_address, resolve_business_type

                biz_slug = resolve_business_type(business_type=business_type)
                if not is_cosmetic:
                    srv_str = str(order_data.get("service", "")).lower()
                    rep_low = cleaned_reply.lower()

                    cabinet_address = get_tenant_cabinet_address(biz_slug)
                    try:
                        u = active_store.get_user_by_id(1)
                        if not u:
                            all_u = active_store.get_all_users()
                            if all_u:
                                u = all_u[0]
                        if u and (u.get("salon_address") or "").strip():
                            cabinet_address = u.get("salon_address").strip()
                    except Exception as e:
                        logger.debug(f"[DialogEngine] Ошибка получения salon_address: {e}")

                    addr_keyword = cabinet_address.lower().split(",")[0].strip() if cabinet_address and cabinet_address != "Кабинет" else ""
                    keywords_to_check = ["памятк", "рекомендац", "макияж", "скраб", "кислот"]
                    if addr_keyword and len(addr_keyword) > 3:
                        keywords_to_check.append(addr_keyword)

                    if not any(kw in rep_low for kw in keywords_to_check):
                        if any(kw in srv_str for kw in ("чистк", "комбинированн")):
                            cleaned_reply += f"\n\n💡 Памятка перед визитом: в день процедуры не наносите плотный макияж, за 2–3 дня воздержитесь от скрабов и кислот. Ждём вас в кабинете: {cabinet_address}! ✨"
                        elif any(kw in srv_str for kw in ("желт", "жёлт", "ретино")):
                            cleaned_reply += f"\n\n💡 Памятка перед визитом: за 4–5 дней до процедуры отмените средства с ретинолом и кислотами. После пилинга обязательна защита SPF 50. Ждём вас в кабинете: {cabinet_address}! ✨"
                        elif any(kw in srv_str for kw in ("пилинг", "карбокси", "biorepeel", "prx")):
                            cleaned_reply += f"\n\n💡 Памятка перед визитом: за 2–3 дня исключите кислоты, скрабы и активы. После процедуры потребуется SPF-защита. Ждём вас в кабинете: {cabinet_address}! ✨"
                        elif any(kw in srv_str for kw in ("консультац", "диагностик", "разбор")):
                            cleaned_reply += f"\n\n💡 Памятка: можете взять с собой фото баночек вашего текущего домашнего ухода. Ждём вас в кабинете: {cabinet_address}! ✨"
                        else:
                            cleaned_reply += f"\n\nЖдём вас по адресу: {cabinet_address}! ✨"

                legal_url = f"https://aidaplatform.ru/legal/{biz_slug}" if biz_slug and biz_slug != "gladkaya" else "https://aidaplatform.ru/legal"
                rep_low = cleaned_reply.lower()
                has_pdn_notice = any(kw in rep_low for kw in ("согласие на обработку", "обработку персональных данных", "персональных данных", "152-фз"))
                if not has_pdn_notice:
                    if "условия записи:" in rep_low:
                        cleaned_reply = re.sub(
                            r"📄?\s*Условия записи:\s*https?://\S+",
                            f"📄 Записываясь, вы даёте согласие на обработку персональных данных: {legal_url}",
                            cleaned_reply,
                            flags=re.IGNORECASE,
                        )
                    else:
                        consent_action = "Оформляя заказ" if is_cosmetic else "Записываясь"
                        cleaned_reply += f"\n\n📄 {consent_action}, вы даёте согласие на обработку персональных данных: {legal_url}"
            else:
                from services.dialog.guardrails import is_hallucinated_booking_confirmation

                err_detail = clean_response_text(str(crm_result.get("message") or ""))
                logger.warning(f"[DialogEngine] Сессия {session_id}. Запись отклонена ADK Tool '{tool_name}': {err_detail}")
                if is_hallucinated_booking_confirmation(cleaned_reply):
                    cleaned_reply = (
                        err_detail
                        if err_detail and "system_feedback" not in err_detail.lower()
                        else "К сожалению, выбранное время только что оказалось занято или требует уточнения контактных данных. Подскажите, какое другое время вам подойдёт?"
                    )

    return order_created, cleaned_reply
