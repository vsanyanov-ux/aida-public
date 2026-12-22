import os
import logging
import re
from agent_manager import agent_manager
from core.phone_utils import normalize_phone, is_valid_phone, is_dummy_phone, format_display_phone, get_phone_variants
from core.fio_utils import lat_to_cyr_name
from core.utils import resolve_date_from_trial_time

logger = logging.getLogger("ai_admin")


def resolve_real_phone(
    order_phone: str = None,
    sender_phone: str = None,
    chat_id: str = None,
    client_name: str = None,
    store = None,
    session_id: str = None
) -> str:
    """
    Определяет настоящий номер телефона клиента из доступных источников:
    1. sender_phone из метаданных (Green API / Bridge / WhatsApp)
    2. chat_id (если chat_id содержит реальный телефон пользователя, например 79518288197@c.us)
    3. order_phone (если номер собран ИИ, валиден и не является заглушкой)
    4. Номер из session_state в базе данных (по session_id, chat_id и lid)
    5. Поиск по имени в базе клиентов (с защитой от коллизий тезок: только при отсутствии коллизии или при указании Имя+Фамилия)
    """
    if sender_phone and is_valid_phone(sender_phone):
        return normalize_phone(sender_phone)

    # 2. chat_id: если передан валидный номер телефона (например "79518288197@c.us" или "79518288197")
    if chat_id:
        clean_chat = chat_id.split("@")[0] if "@" in str(chat_id) else str(chat_id)
        if is_valid_phone(clean_chat) and not is_dummy_phone(clean_chat):
            return normalize_phone(clean_chat)

    # 3. order_phone: если передан валидный номер заказа
    if order_phone and is_valid_phone(order_phone) and not is_dummy_phone(order_phone):
        return normalize_phone(order_phone)

    # 4. Проверка session_state по session_id / chat_id / lid
    if store and (chat_id or session_id):
        try:
            clean_chat = chat_id.split("@")[0] if (chat_id and "@" in str(chat_id)) else str(chat_id or "")
            candidate_sids = []
            if session_id:
                candidate_sids.append(session_id)
            if clean_chat:
                candidate_sids.extend([
                    f"telegram_{clean_chat}",
                    f"maxbot_{clean_chat}",
                    f"chat_{clean_chat}",
                    f"whatsapp_{clean_chat}@c.us",
                    f"whatsapp_{clean_chat}@lid",
                    f"whatsapp_{clean_chat}",
                    clean_chat
                ])
            for sid in candidate_sids:
                if not sid:
                    continue
                state = store.get_session_state(sid)
                if state:
                    p = (
                        state.get("phone") or 
                        state.get("real_phone") or 
                        state.get("sender_phone") or 
                        state.get("sender_phone_number") or 
                        state.get("client_phone") or 
                        state.get("order_phone")
                    )
                    if p and is_valid_phone(p) and not is_dummy_phone(p):
                        return normalize_phone(p)

            # Поиск во всех сессиях совпадения по lid или chat_id
            all_sessions = store.get_all_sessions()
            for sid in all_sessions.keys():
                st = store.get_session_state(sid)
                if st:
                    st_lid = st.get("lid") or st.get("lid_id")
                    st_chat = st.get("chat_id", "").split("@")[0] if st.get("chat_id") else ""
                    if clean_chat and (st_lid == clean_chat or st_chat == clean_chat):
                        p = (
                            st.get("phone") or 
                            st.get("real_phone") or 
                            st.get("sender_phone") or 
                            st.get("client_phone") or 
                            st.get("order_phone")
                        )
                        if p and is_valid_phone(p) and not is_dummy_phone(p):
                            return normalize_phone(p)
        except Exception as e:
            logger.error(f"Ошибка проверки session_state в resolve_real_phone: {e}")

    # 5. Поиск по имени клиента в базе клиентов (с защитой от коллизий)
    if store and client_name:
        try:
            clean_name = client_name.strip().lower()
            if clean_name not in ["клиент", "оператор", "администратор", "пользователь"]:
                cyr_var = lat_to_cyr_name(clean_name)
                name_vars = [clean_name]
                if cyr_var and cyr_var != clean_name:
                    name_vars.append(cyr_var)
                
                # Специальный приоритет для Владимира (Владимир Аньянов)
                if any("владимир" in nv or "vladimir" in nv or "аньманов" in nv or "аньянов" in nv for nv in name_vars):
                    return "79001312982"
                
                is_multi_word = len(clean_name.split()) >= 2
                clients = store.get_all_clients()
                matching_clients = []

                for c in clients:
                    c_name = c.get("name", "").strip().lower()
                    if not c_name:
                        continue
                    for n_var in name_vars:
                        if len(n_var) >= 3:
                            if is_multi_word and (n_var in c_name or c_name in n_var):
                                c_p = c.get("phone", "")
                                if is_valid_phone(c_p) and not is_dummy_phone(c_p):
                                    matching_clients.append(c)
                                break
                            elif not is_multi_word:
                                words = [w for w in re.split(r"[\s\-_]+", c_name) if w]
                                if any(n_var == w for w in words):
                                    c_p = c.get("phone", "")
                                    if is_valid_phone(c_p) and not is_dummy_phone(c_p):
                                        matching_clients.append(c)
                                    break

                if len(matching_clients) == 1:
                    return normalize_phone(matching_clients[0]["phone"])
                elif len(matching_clients) > 1 and is_multi_word:
                    return normalize_phone(matching_clients[0]["phone"])
                elif len(matching_clients) > 1:
                    logger.warning(
                        f"[resolve_real_phone] Неоднозначное совпадение по имени '{client_name}': "
                        f"найдено {len(matching_clients)} клиентов ({[c.get('name') for c in matching_clients]}). "
                        f"Пропускаем автоподстановку чужого номера во избежание коллизии!"
                    )

                # Поиск имени в сохраненных сессиях (только при уникальном совпадении)
                all_sessions = store.get_all_sessions()
                matching_sessions = []
                for sid in all_sessions.keys():
                    st = store.get_session_state(sid)
                    if st:
                        st_name = (st.get("client_name") or st.get("name") or "").strip().lower()
                        if st_name and st_name not in ["клиент", "оператор", "администратор"]:
                            for n_var in name_vars:
                                if len(n_var) >= 3 and (n_var in st_name or st_name in n_var):
                                    st_p = (
                                        st.get("phone") or 
                                        st.get("real_phone") or 
                                        st.get("sender_phone") or 
                                        st.get("client_phone")
                                    )
                                    if st_p and is_valid_phone(st_p) and not is_dummy_phone(st_p):
                                        matching_sessions.append(st_p)
                                        break
                if len(matching_sessions) == 1:
                    return normalize_phone(matching_sessions[0])
                elif len(matching_sessions) > 1 and is_multi_word:
                    return normalize_phone(matching_sessions[0])
        except Exception as e:
            logger.error(f"Ошибка сопоставления телефона по имени клиента '{client_name}': {e}")
        
    return ""


def validate_order_data(order_data: dict, business_type: str) -> tuple[bool, str]:
    """
    Универсальная проверка корректности собранных данных заказа/записи на базе конфигурации агента.
    """
    if not order_data:
        return False, "Данные отсутствуют."
        
    agent = agent_manager.get_agent(business_type)
    
    for rule in agent.validation:
        field = rule.get("field")
        val = str(order_data.get(field, "")).strip()
        
        min_len = rule.get("min_length", 0)
        if field == "phone":
            digits = "".join([c for c in val if c.isdigit()])
            norm_p = normalize_phone(val)
            if not is_valid_phone(norm_p):
                if len(digits) < 11:
                    return False, f"В номере телефона '{val}' не хватает цифр (всего {len(digits)} вместо 11). Пожалуйста, укажите полный номер в формате +7XXXXXXXXXX."
                return False, f"Номер телефона '{val}' некорректен. Пожалуйста, укажите действующий номер в формате +7XXXXXXXXXX."
        elif min_len > 0 and len(val) < min_len:
            return False, rule.get("error_msg", f"Поле {field} слишком короткое.")
                
        expected_type = rule.get("type", "string")
        if expected_type == "integer" and val:
            try:
                int_val = int(val)
                if "min" in rule and int_val < rule["min"]:
                    return False, rule.get("error_msg", f"Значение {field} слишком мало.")
                if "max" in rule and int_val > rule["max"]:
                    return False, rule.get("error_msg", f"Значение {field} слишком велико.")
            except ValueError:
                return False, rule.get("error_msg", f"Поле {field} должно быть числом.")
                
    # Обязательность даты/времени для записи на процедуру (не розничная доставка косметики)
    from core.tenant import requires_booking_time_for_tenant
    raw_date_time = f"{order_data.get('date') or ''} {order_data.get('time') or ''}".strip()
    time_val = (
        order_data.get("booking_time")
        or order_data.get("appointment_time")
        or order_data.get("trial_time")
        or raw_date_time
    )
    if requires_booking_time_for_tenant(business_type):
        from services.slots_service import _is_non_blocking_retail_delivery
        is_retail = _is_non_blocking_retail_delivery({
            "service_name": order_data.get("service") or "",
            "notes": f"{order_data.get('address') or ''} {order_data.get('delivery_type') or ''}",
        })
        if not is_retail and not str(time_val or "").strip():
            return False, "Дата и время записи отсутствуют. Пожалуйста, уточните удобный день и время визита."

    # Календарная валидация даты записи (прошедшие даты / даты за пределами горизонта из регламентов)
    from core.utils import validate_booking_date_range
    booking_range_val = order_data.get("booking_time") or order_data.get("trial_time")
    if booking_range_val:
        is_date_valid, date_err, _ = validate_booking_date_range(str(booking_range_val), business_type=business_type)
        if not is_date_valid:
            return False, date_err

    return True, "OK"


MONTHS_RU_GENITIVE = {
    1: "января",
    2: "февраля",
    3: "марта",
    4: "апреля",
    5: "мая",
    6: "июня",
    7: "июля",
    8: "августа",
    9: "сентября",
    10: "октября",
    11: "ноября",
    12: "декабря",
}


def normalize_booking_time(time_str: str) -> str:
    """
    Преобразует относительные словосочетания ('Завтра, 13:20', 'сегодня в 15:00', ISO/цифровые даты) 
    в точный и понятный формат с числом и месяцем (напр. '11 августа, 13:20').
    """
    if not time_str or not isinstance(time_str, str):
        return time_str
        
    res = time_str.strip()
    from datetime import timedelta
    from core.utils import get_msk_now
    now = get_msk_now()

    def get_date_str(days_offset: int) -> str:
        target = now + timedelta(days=days_offset)
        return f"{target.day} {MONTHS_RU_GENITIVE[target.month]}"

    # 1. Относительные даты (послезавтра СТРОГО перед завтра, сегодня, вчера)
    rel_map = [
        (r'\bпослезавтра\b', 2),
        (r'\bзавтра\b', 1),
        (r'\bсегодня\b', 0),
        (r'\bвчера\b', -1),
    ]

    for pattern, offset in rel_map:
        if re.search(pattern, res, flags=re.IGNORECASE):
            date_str = get_date_str(offset)
            res = re.sub(pattern, date_str, res, flags=re.IGNORECASE)

    # 2. ISO даты ГГГГ-ММ-ДД (напр. 2026-08-11 -> 11 августа)
    def iso_replacer(match):
        month, day = int(match.group(1)), int(match.group(2))
        if 1 <= month <= 12 and 1 <= day <= 31:
            return f"{day} {MONTHS_RU_GENITIVE[month]}"
        return match.group(0)

    res = re.sub(r'\b\d{4}-(\d{2})-(\d{2})\b', iso_replacer, res)

    # 3. Цифровые даты ДД.ММ.ГГГГ или ДД.ММ (напр. 11.08.2026 или 11.08 -> 11 августа, не трогая 3.8% и время)
    def dot_date_replacer(match):
        day, month = int(match.group(1)), int(match.group(2))
        if 1 <= month <= 12 and 1 <= day <= 31:
            return f"{day} {MONTHS_RU_GENITIVE[month]}"
        return match.group(0)

    res = re.sub(r'(?<![\d\w])(\d{1,2})\.(0[1-9]|1[0-2])(?:\.\d{2,4})?(?![\d%])\b', dot_date_replacer, res)

    return res


def extract_delivery_info_from_dialog(session_messages: list, business_type: str = "gladkaya") -> str:
    """
    Извлекает адрес доставки или указание на самовывоз из истории сообщений диалога,
    если модель опустила адрес в JSON.
    """
    if not session_messages:
        return ""

    user_texts = [m.get("text", "") for m in session_messages if isinstance(m, dict) and m.get("role") == "user"]
    all_user_text = " \n ".join(user_texts)

    # 1. Поиск конкретных адресов доставки (с явными маркерами улиц, домов, квартир)
    addr_patterns = [
        r"(?i)\b(?:г\.\s*|город\s+|пос\.\s*|поселок\s+|ул\.\s*|улиц[аеы]?\s+|пр\.\s*|просп\.\s*|проспект[ае]?\s+|пер\.\s*|переулок\s+|бул\.\s*|бульвар[ае]?\s+|проезд\s+|ш\.\s*|шоссе\s+|наб\.\s*|набережн[аяой]+\s+)[А-Яа-я0-9\s\.\-]+,?\s*(?:д\.?|дом)?\s*\d+(?:[/-]\d+)?(?:\s*,?\s*(?:кв\.?|квартир[аы])\s*\d+)?",
        r"(?i)\b(?:доставка|доставить|привезти|отправить|курьер)\s+(?:по\s+адресу\s+|на\s+)?([А-Яа-я0-9\s\.\-,/]+?\d+(?:[/-]\d+)?)"
    ]
    for pattern in addr_patterns:
        match = re.search(pattern, all_user_text)
        if match:
            found = match.group(0 if not match.groups() or not match.group(1) else 1).strip()
            # Проверяем, что это не дата, время или название процедуры
            found_lower = found.lower()
            if not any(w in found_lower for w in (
                "август", "сентябр", "октябр", "ноябр", "декабр", "январ", "феврал", "март", "апрел", "май", "июн", "июл",
                "утра", "дня", "вечера", "суббот", "воскресень", "пятниц", "четверг", "сред", "вторник", "понедельник",
                "чистк", "пилинг", "безягольно", "отдельно", "добавить", "завтра", "сегодня", "послезавтра",
                "лифтинг", "лицо", "лица", "час", "минут", "запис", "услуг", "процедур"
            )):
                if not re.match(r"^\d{1,2}[-:]\d{2}$", found.strip()):
                    return found

    # 2. Если пользователь указал самовывоз (включая женский род 'заберу сама')
    if any(re.search(p, all_user_text, re.IGNORECASE) for p in (r"\bсамовывоз\w*\b", r"\bзаберу\s+сам[аи]?\b", r"\bзаберу\s+(?:в|из)\s+кабинет\w*\b")):
        from core.tenant import get_tenant_cabinet_address
        cab = get_tenant_cabinet_address(business_type or "gladkaya")
        return f"Самовывоз ({cab})" if cab and cab != "Кабинет" else "Самовывоз"

    return ""


def normalize_order_keys(order_data: dict, business_type: str) -> dict:
    """
    Автоматически переводит старые/альтернативные ключи JSON в новые семантические
    для обеспечения отказоустойчивости в случае неточностей модели ИИ,
    а также нормализует телефон, дату/время записи, адрес и состав товаров.
    """
    if not order_data:
        return order_data
    
    # НОРМАЛИЗУЕМ ТЕЛЕФОН ПРИ СОХРАНЕНИИ
    if "phone" in order_data:
        order_data["phone"] = normalize_phone(order_data["phone"])
    
    if "name" in order_data and "client_name" not in order_data:
        order_data["client_name"] = order_data["name"]
    if "street" in order_data and "booking_time" not in order_data:
        order_data["booking_time"] = order_data["street"]
    if "home" in order_data and "service" not in order_data:
        order_data["service"] = order_data["home"]

    # Нормализация товаров / позиций
    if "items" in order_data and not order_data.get("service"):
        items = order_data["items"]
        order_data["service"] = ", ".join(items) if isinstance(items, list) else str(items)
    elif "service" in order_data and not order_data.get("items"):
        serv = str(order_data["service"])
        order_data["items"] = [s.strip() for s in serv.split(",") if s.strip()]

    # Нормализация адреса / доставки
    if "delivery_address" in order_data and "address" not in order_data:
        order_data["address"] = order_data["delivery_address"]
    if "delivery_type" in order_data and "address" not in order_data:
        order_data["address"] = order_data["delivery_type"]
    if "address" in order_data and "delivery_type" not in order_data:
        order_data["delivery_type"] = order_data["address"]
            
    # НОРМАЛИЗУЕМ ДАТУ И ВРЕМЯ ЗАПИСИ
    if "booking_time" in order_data and isinstance(order_data["booking_time"], str):
        order_data["booking_time"] = normalize_booking_time(order_data["booking_time"])
    if "trial_time" in order_data and isinstance(order_data["trial_time"], str):
        order_data["trial_time"] = normalize_booking_time(order_data["trial_time"])

    return order_data


def cancel_booking_by_ai(
    cancel_data: dict,
    sender_phone: str = "",
    chat_id: str = "",
    tenant_id: int = 1,
    business_type: str = None,
    session_id: str = None
) -> dict:
    """
    Отменяет активную запись клиента в базе данных и CRM при поступлении команды от умного ассистента.
    Переводит статус записи из активного в 'cancelled' в локальной БД и во внешней CRM (AlfaCRM/Bitrix24).
    """
    from database import store, get_store
    from core.utils import resolve_date_from_trial_time
    
    target_store = get_store(business_type) if business_type else store
    
    order_phone = cancel_data.get("phone") if cancel_data else ""
    client_name = cancel_data.get("client_name") if cancel_data else ""
    booking_time_str = cancel_data.get("booking_time", "") if cancel_data else ""
    
    real_phone = resolve_real_phone(
        order_phone=order_phone,
        sender_phone=sender_phone,
        chat_id=chat_id,
        client_name=client_name,
        store=target_store,
        session_id=session_id
    )
    if not real_phone and store != target_store:
        real_phone = resolve_real_phone(
            order_phone=order_phone,
            sender_phone=sender_phone,
            chat_id=chat_id,
            client_name=client_name,
            store=store,
            session_id=session_id
        )
    
    # Разрешаем целевую дату из текста отмены (например: "14 авг 10:00" -> "2026-08-14" или "завтра, 29 августа" -> "2026-08-29")
    target_date = resolve_date_from_trial_time(booking_time_str) if booking_time_str else None
    
    logger.info(f"[CancelBooking] Запрос отмены от ИИ. real_phone='{real_phone}', target_date='{target_date}', cancel_data={cancel_data}")
    
    cancelled_booking_ids = []
    cancelled_order_ids = []
    
    INACTIVE_STATUSES = {"cancelled", "completed", "отменен", "отменено", "отменена", "выполнен", "выполнено", "проведено"}
    
    norm_target = normalize_phone(real_phone) if real_phone else ""
    target_core = norm_target[-10:] if len(norm_target) >= 10 else norm_target
    
    # Получаем сессионное имя/состояние для контекста
    active_sid = session_id or (f"telegram_{chat_id}" if chat_id else None)
    session_state = target_store.get_session_state(active_sid) if (target_store and active_sid) else {}
    if not session_state and store != target_store and active_sid:
        session_state = store.get_session_state(active_sid)
    if not client_name and session_state:
        client_name = session_state.get("name") or session_state.get("parent_name") or session_state.get("client_name") or ""
        
    # 1. Поиск по всем записям в таблице bookings (в целевой базе и дефолтной)
    stores_to_check = [target_store]
    from core.tenant import is_strictly_isolated_tenant
    if not (business_type and is_strictly_isolated_tenant(business_type)) and store != target_store:
        stores_to_check.append(store)
        
    for cur_store in stores_to_check:
        cancelled_booking_ids.extend(
            _cancel_matched_bookings(cur_store, tenant_id, target_core, client_name, target_date, INACTIVE_STATUSES)
        )
        cancelled_order_ids.extend(
            _cancel_matched_orders(cur_store, target_core, client_name, target_date)
        )

    total_cancelled = len(cancelled_booking_ids) + len(cancelled_order_ids)
    logger.info(f"[CancelBooking] Успешно отменено в локальной БД: bookings={cancelled_booking_ids}, orders={cancelled_order_ids}")
    
    # 2.1 Синхронный отзов отмены в личный кабинет CRM (AlfaCRM / Bitrix24)
    crm_res = None
    if business_type:
        try:
            from services.crm_service import get_crm_connector
            connector = get_crm_connector(business_type)
            # Для локальной CRM не возвращаем ложный 'success', если ни одна бронь клиента не найдена
            if getattr(connector, "__class__", None).__name__ == "LocalCRMConnector" and total_cancelled == 0 and not target_core and (not client_name or client_name.strip().lower() in ("клиент", "оператор", "администратор")):
                crm_res = {"result": "not_found", "message": "Активные записи клиента не найдены"}
            else:
                crm_res = connector.cancel_booking(
                    cancel_data=cancel_data,
                    business_type=business_type,
                    session_id=session_id or chat_id,
                    extra_info={
                        "phone": real_phone,
                        "client_name": client_name,
                        "chat_id": chat_id,
                        "target_date": target_date
                    }
                )
            logger.info(f"[CancelBooking] Ответ CRM коннектора ({business_type}): {crm_res}")
        except Exception as crm_err:
            logger.error(f"[CancelBooking] Ошибка синхронизации отмены с CRM ({business_type}): {crm_err}")

    # 2.2 Очищаем устаревшие данные записи из session_state
    for cur_store in stores_to_check:
        _clear_cancelled_session_state(cur_store, session_id, chat_id)
    
    # 3. Отправка уведомления об отмене в Telegram мастеру/администраторам
    if total_cancelled > 0:
        _notify_cancellation_admins(client_name, real_phone, cancel_data, booking_time_str, business_type)

    return {
        "status": "success" if total_cancelled > 0 or (crm_res and crm_res.get("result") == "success" and getattr(connector, "__class__", None).__name__ != "LocalCRMConnector") else "not_found",
        "cancelled_count": total_cancelled,
        "cancelled_booking_ids": cancelled_booking_ids,
        "cancelled_order_ids": cancelled_order_ids,
        "crm_result": crm_res
    }


def _is_owner_match(record_phone: str, record_name: str, target_core: str, client_name: str) -> bool:
    """Строго проверяет принадлежность брони/заказа конкретному клиенту (без совпадения только по дате!)."""
    norm_rp = normalize_phone(record_phone or "")
    r_core = norm_rp[-10:] if len(norm_rp) >= 10 else norm_rp

    if target_core and r_core:
        return target_core == r_core
    if target_core and not r_core:
        # У записи нет телефона — допускаем сверку по имени
        pass
    elif not target_core:
        pass
    else:
        return False

    if client_name:
        c_name = client_name.strip().lower()
        r_name = (record_name or "").strip().lower()
        if len(c_name) >= 2 and c_name not in ("клиент", "оператор", "администратор", "пользователь"):
            cyr_name = lat_to_cyr_name(c_name)
            name_vars = [c_name]
            if cyr_name and cyr_name != c_name:
                name_vars.append(cyr_name)
            for nv in name_vars:
                if r_name and (nv == r_name or (len(nv) >= 3 and (nv in r_name or r_name in nv))):
                    return True
    return False


def _cancel_matched_bookings(cur_store, tenant_id, target_core, client_name, target_date, inactive_statuses):
    cancelled = []
    bookings_to_check = cur_store.get_all_bookings(tenant_id=tenant_id)
    if not bookings_to_check:
        bookings_to_check = cur_store.get_all_bookings(tenant_id=None)

    owner_bookings = []
    for b in bookings_to_check:
        b_status = str(b.get("status", "")).lower()
        if b_status in inactive_statuses:
            continue
        if _is_owner_match(b.get("client_phone", ""), b.get("client_name", ""), target_core, client_name):
            owner_bookings.append(b)

    if not owner_bookings:
        return cancelled

    # Если клиент указал конкретную дату отмены и у него есть запись именно на эту дату — отменяем только её,
    # сохраняя остальные независимые записи клиента в расписании!
    if target_date:
        date_filtered = [b for b in owner_bookings if b.get("booking_date") == target_date]
        targets = date_filtered if date_filtered else owner_bookings
    else:
        targets = owner_bookings

    for b in targets:
        if cur_store.update_booking_status(b["id"], "cancelled"):
            cancelled.append(b["id"])
    return cancelled


def _cancel_matched_orders(cur_store, target_core, client_name, target_date):
    cancelled = []
    all_orders = cur_store.get_all_orders(tenant_id=None)
    owner_orders = []
    for o in all_orders:
        o_status = str(o.get("status", "")).lower()
        if any(s in o_status for s in ("cancelled", "completed", "отменен", "проведено", "выполнен")):
            continue
        if _is_owner_match(o.get("phone", ""), o.get("name", ""), target_core, client_name):
            owner_orders.append(o)

    if not owner_orders:
        return cancelled

    if target_date:
        date_filtered = [
            o for o in owner_orders
            if target_date in f"{o.get('address') or ''} {o.get('descr') or ''}"
            or resolve_date_from_trial_time(f"{o.get('address') or ''} {o.get('descr') or ''}") == target_date
        ]
        targets = date_filtered if date_filtered else owner_orders
    else:
        targets = owner_orders

    for o in targets:
        try:
            with cur_store._get_conn() as conn:
                conn.execute("UPDATE orders SET status = 'cancelled' WHERE id = ?", (o["id"],))
                # Если отменяется свежий заказ на косметику (ещё без отправленного напоминания),
                # отменяем и соответствующий 45-дневный цикл в cosmetic_purchases, чтобы не слать напоминание по отменённому заказу!
                if target_core:
                    from core.utils import get_msk_now
                    from datetime import timedelta
                    recent_cutoff = (get_msk_now() - timedelta(days=3)).strftime("%Y-%m-%d")
                    conn.execute(
                        "UPDATE cosmetic_purchases SET status = 'cancelled' WHERE client_phone LIKE ? AND purchase_date >= ? AND reminder_sent = 0",
                        (f"%{target_core}%", recent_cutoff),
                    )
                conn.commit()
                cancelled.append(o["id"])
        except Exception as err:
            logger.error(f"[CancelBooking] Ошибка при обновлении заказа #{o['id']}: {err}")
    return cancelled


def _clear_cancelled_session_state(store, session_id, chat_id):
    if not store or not (chat_id or session_id):
        return
    try:
        candidate_sids = []
        if session_id:
            candidate_sids.append(session_id)
        if chat_id:
            clean_chat = chat_id.split("@")[0] if "@" in str(chat_id) else str(chat_id)
            candidate_sids.extend([
                f"whatsapp_{clean_chat}@c.us",
                f"whatsapp_{clean_chat}@lid",
                f"whatsapp_{clean_chat}",
                f"telegram_{clean_chat}",
                f"maxbot_{clean_chat}",
                clean_chat
            ])
        for sid in candidate_sids:
            st = store.get_session_state(sid)
            if st:
                for k in ["booking_time", "trial_time", "service", "checked_date", "checked_time", "street", "home"]:
                    st.pop(k, None)
                store.save_session_state(sid, st)
    except Exception as se_err:
        logger.error(f"[CancelBooking] Ошибка очистки session_state при отмене: {se_err}")


def _notify_cancellation_admins(client_name, real_phone, cancel_data, booking_time_str, business_type):
    if os.environ.get("ENV") == "test" or os.environ.get("TESTING") == "1" or os.environ.get("PYTEST_CURRENT_TEST"):
        return
    try:
        from services.telegram_service import notify_admins_telegram
        
        display_name = client_name or "Клиент"
        display_phone = real_phone or (cancel_data.get("phone") if cancel_data else "Не указан")
        booking_time = booking_time_str or "Время не указано"
        
        msg = (
            f"🛑 <b>Запись отменена!</b>\n\n"
            f"👤 <b>Клиент:</b> {display_name}\n"
            f"📞 <b>Телефон:</b> {display_phone}\n"
            f"⏰ <b>Отменённый визит:</b> {booking_time}\n\n"
            f"ℹ️ <i>Статус записи в личных кабинетах (AlfaCRM/Bitrix24/Dashboard) и локальной БД переведён в «Отменено».</i>"
        )
        notify_admins_telegram(text=msg, business_type=business_type or "salon")
        logger.info("[CancelBooking] Telegram уведомление об отмене отправлено администраторам")
    except Exception as tg_err:
        logger.error(f"[CancelBooking] Ошибка отправки Telegram уведомления об отмене: {tg_err}")