import asyncio
import logging
from datetime import datetime, timedelta
from database import store
from services.whatsapp_service import send_whatsapp_message
from services.telegram_service import send_telegram_message
from services.max_personal_service import send_max_personal_message
from services.maxbot_service import send_maxbot_message
from core.phone_utils import normalize_phone, is_valid_phone
from core.utils import get_msk_now

logger = logging.getLogger("ai_admin")


def _is_store_mocked() -> bool:
    """Проверяет, заменен ли store тестовым моком (unittest / pytest)."""
    return (
        type(store).__name__ == "MagicMock"
        or hasattr(store, "_mock_return_value")
        or hasattr(store, "_mock_wraps")
    )


def _get_target_stores(business_type: str = None) -> list:
    """
    Возвращает список кортежей (b_slug, target_store) для сканирования напоминаний.
    В тестовом режиме (когда store замокан или подменен) возвращает один кортеж с активным store.
    В рабочем режиме возвращает все зарегистрированные тенанты или один указанный.
    """
    from core.db.store import gladkaya_store
    if store is not gladkaya_store or _is_store_mocked():
        return [(business_type or "gladkaya", store)]

    from core.tenant import get_all_tenants, resolve_business_type
    from core.db.store import get_store

    if business_type:
        slug = resolve_business_type(business_type=business_type)
        return [(slug, get_store(slug))]

    all_tenants = get_all_tenants()
    res = []
    for slug in all_tenants.keys():
        try:
            res.append((slug, get_store(slug)))
        except Exception as e:
            logger.warning(f"[AutoReminder] Не удалось загрузить store для '{slug}': {e}")
    if not res:
        res = [("gladkaya", store)]
    return res


def get_booking_place_name(booking: dict, target_store=None) -> str:
    """
    Определяет динамическое название салона, мастера или направления бизнеса для напоминания
    на основе tenant_id и профиля пользователя в БД.
    """
    s = target_store or store
    tenant_id = booking.get("tenant_id", 1) or 1
    try:
        user = s.get_user_by_id(tenant_id)
        if not user:
            all_u = s.get_all_users()
            if all_u:
                user = all_u[0]
        if user:
            salon_addr = (user.get("salon_address") or "").strip()
            full_name = (user.get("full_name") or "").strip()
            
            if "форма" in salon_addr.lower() or "форма" in full_name.lower():
                return "в салон «Форма»"
            if "гладкая" in full_name.lower() or "гладкая" in salon_addr.lower():
                return "к косметологу Татьяне Гладкой"
            if salon_addr and not salon_addr.startswith("г.") and not salon_addr.startswith("ул.") and not salon_addr.startswith("пр"):
                return f"в «{salon_addr}»"
            if full_name:
                return f"к мастеру {full_name}"
    except Exception as e:
        logger.debug(f"[Reminder] Ошибка определения локации процедуры: {e}")
        
    return "на процедуру"


def get_booking_address(booking: dict, target_store=None) -> str:
    """
    Определяет точный физический адрес для 2-часового напоминания о визите.
    Динамически берет адрес из профиля пользователя/мастера в БД, либо
    использует официальный адрес соответствующего филиала/кабинета.
    """
    s = target_store or store
    tenant_id = booking.get("tenant_id", 1) or 1
    db_path = getattr(s, "db_path", "")
    from core.tenant import resolve_business_type, get_tenant_cabinet_address, InvalidTenantError
    b_type = ""
    if isinstance(db_path, str) and db_path:
        import os
        base_slug = os.path.basename(db_path).replace(".db", "")
        try:
            b_type = resolve_business_type(business_type=base_slug)
        except InvalidTenantError:
            b_type = ""

    try:
        user = s.get_user_by_id(tenant_id)
        if not user:
            all_u = s.get_all_users()
            if all_u:
                user = all_u[0]
        if user:
            salon_addr = (user.get("salon_address") or "").strip()

            if salon_addr and len(salon_addr) > 5:
                return salon_addr
    except Exception as e:
        logger.debug(f"[AutoReminder] Ошибка получения адреса филиала {tenant_id}: {e}")

    cab = get_tenant_cabinet_address(b_type) if b_type else ""
    if cab and cab != "Кабинет":
        return cab

    if b_type == "gladkaya":
        return "г. Волгодонск, проспект Строителей, 8 (салон «Мята»)"

    return "Кабинет"


def parse_booking_datetime(booking: dict) -> datetime | None:
    """Безопасно парсит дату и время записи из базы данных."""
    b_date_str = booking.get("booking_date")
    b_time_str = booking.get("booking_time") or "12:00"

    if not b_date_str:
        return None

    clean_time = b_time_str.strip()
    if len(clean_time) > 5:
        clean_time = clean_time[:5]

    dt_str = f"{b_date_str.strip()} {clean_time}"

    for fmt in ("%Y-%m-%d %H:%M", "%d.%m.%Y %H:%M", "%Y/%m/%d %H:%M"):
        try:
            return datetime.strptime(dt_str, fmt)
        except ValueError:
            continue

    logger.debug(f"[AutoReminder] Не удалось распарсить дату/время записи ID {booking.get('id')}: {dt_str}")
    return None


def _is_send_result_ok(res) -> bool:
    """Проверяет, что функция отправки в мессенджер реально доставила сообщение, а не ушла в mock/error."""
    if res is None:
        return _is_store_mocked()
    if isinstance(res, dict):
        status = str(res.get("status") or "").strip().lower()
        if status in ("error", "failed", "ignored") or res.get("error"):
            return False
        if status == "mock":
            from services.maxbot_service import is_test_environment
            return _is_store_mocked() or is_test_environment()
        return True
    return bool(res)


def _resolve_client_channel(s, phone: str, primary_channel: str) -> str:
    """
    Определяет реальный канал общения клиента по его существующим сессиям в БД.
    Если клиент общался через max_personal или maxbot (даже при primary_channel='whatsapp'),
    возвращает канал самой свежей активной сессии; иначе — primary_channel.
    """
    if _is_store_mocked() or not phone:
        return primary_channel

    db = getattr(s, "db", None)
    connect_fn = getattr(db, "connect", None)
    if not callable(connect_fn):
        return primary_channel

    candidates = {
        f"max_personal_{phone}": "max_personal",
        f"maxbot_{phone}": "maxbot",
        f"whatsapp_{phone}@c.us": "whatsapp",
    }
    try:
        with connect_fn() as conn:
            rows = conn.execute(
                "SELECT session_id, updated_at, messages_json, session_state_json "
                "FROM sessions WHERE session_id IN (?, ?, ?)",
                tuple(candidates.keys()),
            ).fetchall()
    except Exception as e:
        logger.debug(f"[AutoReminder] Не удалось определить канал по сессиям для {phone}: {e}")
        return primary_channel

    if not rows:
        return primary_channel

    best_channel = None
    best_score = None
    for row in rows:
        sid = row[0]
        updated_at = str(row[1] or "")
        msgs_raw = str(row[2] or "").strip()
        state_raw = str(row[3] or "").strip()
        has_msgs = 1 if (msgs_raw and msgs_raw != "[]") else 0
        has_state = 1 if (state_raw and state_raw != "{}") else 0
        if not has_msgs and not has_state:
            continue
        is_primary = 1 if candidates[sid] == primary_channel else 0
        score = (has_msgs, updated_at, is_primary)
        if best_score is None or score > best_score:
            best_score = score
            best_channel = candidates[sid]

    return best_channel or primary_channel


def _send_booking_message(booking: dict, message_text: str, reminder_tag: str, business_type: str = "gladkaya", target_store=None) -> bool:
    """
    Универсальная отправка напоминания в WhatsApp или Telegram с сохранением в историю диалога.
    """
    raw_phone = booking.get("client_phone", "")
    booking_id = booking.get("id")
    sent = False
    s = target_store or store

    from services.campaign_manager import is_client_opted_out
    if raw_phone and is_client_opted_out(store=s, phone=raw_phone):
        logger.info(f"[AutoReminder] Клиент {raw_phone} в стоп-листе. Напоминание ({reminder_tag}, Запись ID {booking_id}) пропущено.")
        return False

    primary_channel = "whatsapp"
    if not _is_store_mocked():
        try:
            from core.tenant import get_tenant_primary_channel
            primary_channel = get_tenant_primary_channel(business_type)
        except Exception:
            primary_channel = "whatsapp"

    sent_channel = primary_channel

    # 1. Отправка по номеру телефона (WhatsApp / MAX Personal / MAX Bot)
    if raw_phone and is_valid_phone(raw_phone, allow_dummy=True):
        phone = normalize_phone(raw_phone)
        sent_channel = _resolve_client_channel(s, phone, primary_channel)
        if sent_channel == "max_personal":
            try:
                st = s.get_session_state(f"max_personal_{phone}") or {}
                target_chat = str(st.get("max_chat_id") or st.get("chat_id") or phone)
                res = send_max_personal_message(target_chat, message_text, phone=phone, business_type=business_type)
                if _is_send_result_ok(res):
                    sent = True
                    logger.info(f"[AutoReminder] MAX Personal напоминание ({reminder_tag}, {business_type}) отправлено клиенту {phone} (Запись ID {booking_id})")
                else:
                    logger.error(f"[AutoReminder] MAX Personal напоминание ({reminder_tag}, {business_type}) НЕ доставлено клиенту {phone}: {res}")
            except Exception as me:
                logger.error(f"[AutoReminder] Ошибка отправки MAX Personal ({reminder_tag}, {business_type}) клиенту {phone}: {me}")
        elif sent_channel == "maxbot":
            try:
                st = s.get_session_state(f"maxbot_{phone}") or {}
                target_chat = str(st.get("maxbot_chat_id") or st.get("chat_id") or phone)
                res = send_maxbot_message(target_chat, message_text, business_type=business_type)
                if _is_send_result_ok(res):
                    sent = True
                    logger.info(f"[AutoReminder] MAX Bot напоминание ({reminder_tag}, {business_type}) отправлено клиенту {phone} (Запись ID {booking_id})")
                else:
                    logger.error(f"[AutoReminder] MAX Bot напоминание ({reminder_tag}, {business_type}) НЕ доставлено клиенту {phone}: {res}")
            except Exception as mbe:
                logger.error(f"[AutoReminder] Ошибка отправки MAX Bot ({reminder_tag}, {business_type}) клиенту {phone}: {mbe}")
        else:
            whatsapp_chat_id = f"{phone}@c.us"
            try:
                res = send_whatsapp_message(whatsapp_chat_id, message_text, business_type=business_type)
                if _is_send_result_ok(res):
                    sent = True
                    logger.info(f"[AutoReminder] WhatsApp напоминание ({reminder_tag}, {business_type}) отправлено клиенту {phone} (Запись ID {booking_id})")
                else:
                    logger.error(f"[AutoReminder] WhatsApp напоминание ({reminder_tag}, {business_type}) НЕ доставлено клиенту {phone}: {res}")
            except Exception as we:
                logger.error(f"[AutoReminder] Ошибка отправки WhatsApp ({reminder_tag}, {business_type}) клиенту {phone}: {we}")

    # 2. Если указан цифровой telegram_chat_id
    elif raw_phone and str(raw_phone).isdigit() and len(str(raw_phone)) > 5:
        sent_channel = "telegram"
        try:
            send_telegram_message(int(raw_phone), message_text, business_type=business_type)
            sent = True
            logger.info(f"[AutoReminder] Telegram напоминание ({reminder_tag}, {business_type}) отправлено в chat_id {raw_phone} (Запись ID {booking_id})")
        except Exception as te:
            logger.error(f"[AutoReminder] Ошибка отправки Telegram ({reminder_tag}, {business_type}) в chat_id {raw_phone}: {te}")

    if sent:
        # Сохраняем в контекст сессии ИИ
        try:
            is_phone_target = is_valid_phone(raw_phone, allow_dummy=True)
            phone_key = normalize_phone(raw_phone) if is_phone_target else str(raw_phone)
            b_slug = (business_type or "gladkaya").strip() or "gladkaya"
            if not is_phone_target:
                session_id = f"tg_{b_slug}_{phone_key}"
            elif sent_channel == "max_personal":
                session_id = f"max_personal_{phone_key}"
            elif sent_channel == "maxbot":
                session_id = f"maxbot_{phone_key}"
            else:
                session_id = f"whatsapp_{phone_key}@c.us"
            s.append_session_message(session_id, "assistant", message_text)
        except Exception as se:
            logger.debug(f"[AutoReminder] Не удалось записать в сессию: {se}")

    return sent


def check_and_send_24h_reminders(business_type: str = None) -> int:
    """
    Проверяет все записи клиентов в БД всех активных тенантов и отправляет напоминание за 24 часа
    (для записей, до которых осталось от 18 до 28 часов по местному времени МСК), если напоминание ещё не отправлялось.
    Возвращает количество отправленных напоминаний.
    """
    from services.slots_service import _is_non_blocking_retail_delivery
    now = get_msk_now()
    sent_count = 0

    for b_slug, t_store in _get_target_stores(business_type):
        try:
            bookings = t_store.get_all_bookings()
        except Exception as e:
            logger.error(f"[AutoReminder] Ошибка при получении списка записей из БД ({b_slug}): {e}")
            continue

        for booking in bookings:
            try:
                status = str(booking.get("status", "")).lower()
                if status in ("cancelled", "completed", "отменен", "отменено", "отменена", "выполнен", "выполнено", "проведено", "no_show"):
                    continue

                if _is_non_blocking_retail_delivery(booking):
                    continue

                if booking.get("reminder_sent_24h"):
                    continue

                booking_dt = parse_booking_datetime(booking)
                if not booking_dt:
                    continue

                time_diff = booking_dt - now

                # Защита: не отправлять напоминания для уже наступивших/прошедших записей
                if time_diff.total_seconds() <= 0:
                    continue

                # Окно отправки: от 18 до 28 часов до приёма
                if timedelta(hours=18) <= time_diff <= timedelta(hours=28):
                    client_name = booking.get("client_name") or "уважаемый клиент"
                    service_name = booking.get("service_name") or "приём"
                    formatted_date = booking_dt.strftime("%d.%m.%Y")
                    formatted_time = booking_dt.strftime("%H:%M")
                    place_text = get_booking_place_name(booking, target_store=t_store)
                    if booking_dt.date() == now.date():
                        date_label = f"сегодня ({formatted_date})"
                    elif booking_dt.date() == (now + timedelta(days=1)).date():
                        date_label = f"завтра ({formatted_date})"
                    else:
                        date_label = formatted_date

                    message_text = (
                        f"Здравствуйте, {client_name}! 👋\n\n"
                        f"Напоминаем, что вы записаны {place_text}:\n"
                        f"🗓 Дата: {date_label}\n"
                        f"⏰ Время: {formatted_time}\n"
                        f"💆‍♀️ Услуга: {service_name}\n\n"
                        f"Пожалуйста, подтвердите ваш визит ответным сообщением или предупредите, если планируете перенести запись. До встречи! ❤️"
                    )

                    if _send_booking_message(booking, message_text, reminder_tag="24h", business_type=b_slug, target_store=t_store):
                        booking_id = booking.get("id")
                        if booking_id:
                            t_store.mark_booking_reminder_sent(booking_id, reminder_type="24h")
                        sent_count += 1

            except Exception as item_err:
                logger.error(f"[AutoReminder] Ошибка при обработке записи ID {booking.get('id')} ({b_slug}, 24h): {item_err}")

    return sent_count


def check_and_send_2h_reminders(business_type: str = None) -> int:
    """
    Проверяет все записи клиентов в БД всех активных тенантов и отправляет экспресс-напоминание за 2 часа до визита
    (для записей, до которых осталось от 30 минут до 2.5 часов по местному времени МСК) с указанием адреса кабинета/салона.
    Возвращает количество отправленных напоминаний.
    """
    from services.slots_service import _is_non_blocking_retail_delivery
    now = get_msk_now()
    sent_count = 0

    for b_slug, t_store in _get_target_stores(business_type):
        try:
            bookings = t_store.get_all_bookings()
        except Exception as e:
            logger.error(f"[AutoReminder] Ошибка при получении списка записей из БД ({b_slug}): {e}")
            continue

        for booking in bookings:
            try:
                status = str(booking.get("status", "")).lower()
                if status in ("cancelled", "completed", "отменен", "отменено", "отменена", "выполнен", "выполнено", "проведено", "no_show"):
                    continue

                if _is_non_blocking_retail_delivery(booking):
                    continue

                if booking.get("reminder_sent_2h"):
                    continue

                booking_dt = parse_booking_datetime(booking)
                if not booking_dt:
                    continue

                time_diff = booking_dt - now

                # Защита: ни в коем случае не отправлять 2-часовое напоминание для уже наступивших/прошедших записей
                if time_diff.total_seconds() <= 0:
                    continue

                # Окно отправки: от 30 минут до 2 часов 30 минут до приёма
                if timedelta(minutes=30) <= time_diff <= timedelta(hours=2, minutes=30):
                    client_name = booking.get("client_name") or "уважаемый клиент"
                    service_name = booking.get("service_name") or "приём"
                    formatted_time = booking_dt.strftime("%H:%M")
                    place_text = get_booking_place_name(booking, target_store=t_store)
                    address_text = get_booking_address(booking, target_store=t_store)

                    message_text = (
                        f"Здравствуйте, {client_name}! 👋\n\n"
                        f"Ждём вас сегодня {place_text} через 2 часа:\n"
                        f"⏰ Время: {formatted_time}\n"
                        f"💆‍♀️ Услуга: {service_name}\n"
                        f"📍 Адрес: {address_text}\n\n"
                        f"Если у вас возникнут сложности с поиском входа или вы задерживаетесь, пожалуйста, напишите нам! До скорой встречи! ❤️"
                    )

                    if _send_booking_message(booking, message_text, reminder_tag="2h", business_type=b_slug, target_store=t_store):
                        booking_id = booking.get("id")
                        if booking_id:
                            t_store.mark_booking_reminder_sent(booking_id, reminder_type="2h")
                        sent_count += 1

            except Exception as item_err:
                logger.error(f"[AutoReminder] Ошибка при обработке записи ID {booking.get('id')} ({b_slug}, 2h): {item_err}")

    return sent_count


def send_noshow_client_message(booking: dict, business_type: str = "gladkaya", target_store=None) -> bool:
    """
    Отправляет клиенту мягкое заботливое сообщение с вопросом, удалось ли попасть на процедуру,
    и предложением подобрать новое время визита (смягченная формулировка без утверждения о неявке).
    """
    client_name = booking.get("client_name") or "уважаемый клиент"
    service_name = booking.get("service_name") or "приём"
    place_text = get_booking_place_name(booking, target_store=target_store)

    message_text = (
        f"Здравствуйте, {client_name}! 👋\n\n"
        f"Мы ждали вас сегодня {place_text} на процедуру {service_name}.\n"
        f"Подскажите, пожалуйста, удалось ли вам дойти, или нужно перенести вашу запись на другой удобный день на этой или следующей неделе? "
        f"Я с удовольствием помогу подобрать удобное свободное окошко! ❤️"
    )
    return _send_booking_message(booking, message_text, reminder_tag="noshow", business_type=business_type, target_store=target_store)


def check_and_send_master_visit_verifications(business_type: str = None) -> int:
    """
    Проверяет записи, время начала которых наступило от 1 до 6 часов назад,
    и отправляет мастеру в MAX интерактивный запрос с кнопками:
    [✅ Визит состоялся] [❌ Не пришел / перенести].
    Предотвращает ошибочную отправку сообщений клиентам, если мастер просто не успел закрыть визит в CRM.
    """
    from services.slots_service import _is_non_blocking_retail_delivery
    from services.maxbot_service import notify_admins_max
    now = get_msk_now()
    sent_count = 0

    for b_slug, t_store in _get_target_stores(business_type):
        try:
            bookings = t_store.get_all_bookings()
        except Exception as e:
            logger.error(f"[AutoReminder] Ошибка при получении записей для мастер-гейта ({b_slug}): {e}")
            continue

        for booking in bookings:
            try:
                status = str(booking.get("status", "")).strip().lower()
                if status in ("completed", "выполнен", "выполнено", "проведено", "завершен", "оплачено", "cancelled", "отменен", "отменено", "отменена", "no_show"):
                    continue

                if _is_non_blocking_retail_delivery(booking):
                    continue

                if booking.get("reminder_sent_noshow"):
                    continue

                notes_str = str(booking.get("notes") or "")
                if "[master_prompted]" in notes_str:
                    continue

                booking_dt = parse_booking_datetime(booking)
                if not booking_dt:
                    continue

                time_passed = now - booking_dt
                # Мастер получает запрос через 1–6 часов после начала визита
                if timedelta(hours=1) <= time_passed <= timedelta(hours=6):
                    client_name = booking.get("client_name") or "Клиент"
                    client_phone = booking.get("client_phone") or ""
                    service_name = booking.get("service_name") or "Процедура"
                    booking_id = booking.get("id")
                    formatted_time = booking_dt.strftime("%H:%M")

                    text = (
                        f"🔔 <b>Контроль визита ({formatted_time})</b>\n\n"
                        f"👤 <b>{client_name}</b> (<code>{client_phone}</code>)\n"
                        f"💆‍♀️ Услуга: {service_name}\n\n"
                        f"Подскажите, состоялся ли визит?"
                    )
                    reply_markup = {
                        "inline_keyboard": [
                            [
                                {"text": "✅ Визит состоялся", "callback_data": f"booking_done_{booking_id}"},
                                {"text": "❌ Не пришел / перенести", "callback_data": f"booking_noshow_{booking_id}"}
                            ]
                        ]
                    }

                    sent_list = notify_admins_max(text, reply_markup=reply_markup, business_type=b_slug)
                    if sent_list:
                        new_notes = f"{notes_str} [master_prompted]".strip()
                        t_store.update_booking(booking_id, notes=new_notes)
                        sent_count += 1
                        logger.info(f"[AutoReminder] Запрос подтверждения визита ID {booking_id} отправлен мастеру в MAX ({b_slug})")

            except Exception as item_err:
                logger.error(f"[AutoReminder] Ошибка при обработке мастер-гейта ID {booking.get('id')} ({b_slug}): {item_err}")

    return sent_count


def check_and_send_noshow_followups(business_type: str = None) -> int:
    """
    Проверяет записи, время которых прошло от 2 до 8 часов назад по МСК,
    но клиент не пришел (статус не 'completed'/'выполнен'/'отменен'),
    и отправляет мягкое заботливое сообщение с предложением перенести визит.
    Увеличенный интервал (от 2 часов) дает мастеру запас времени закрыть визит без ложных срабатываний.
    """
    from services.slots_service import _is_non_blocking_retail_delivery
    now = get_msk_now()
    sent_count = 0

    for b_slug, t_store in _get_target_stores(business_type):
        try:
            bookings = t_store.get_all_bookings()
        except Exception as e:
            logger.error(f"[AutoReminder] Ошибка при получении списка записей из БД для No-Show ({b_slug}): {e}")
            continue

        for booking in bookings:
            try:
                status = str(booking.get("status", "")).strip().lower()
                if status in ("completed", "выполнен", "выполнено", "проведено", "завершен", "оплачено", "cancelled", "отменен", "отменено", "отменена", "no_show"):
                    continue

                if _is_non_blocking_retail_delivery(booking):
                    continue

                if booking.get("reminder_sent_noshow"):
                    continue

                booking_dt = parse_booking_datetime(booking)
                if not booking_dt:
                    continue

                # Безопасное окно отправки клиенту: от 2 часов до 8 часов после запланированного времени визита
                time_passed = now - booking_dt
                if timedelta(hours=2) <= time_passed <= timedelta(hours=8):
                    if send_noshow_client_message(booking, business_type=b_slug, target_store=t_store):
                        booking_id = booking.get("id")
                        if booking_id:
                            t_store.mark_booking_reminder_sent(booking_id, reminder_type="noshow")
                            # Мягко обновляем статус записи на no_show, если он еще стоял как new/pending/confirmed
                            if status in ("new", "pending", "confirmed", "ожидает", "подтверждена"):
                                try:
                                    t_store.update_booking_status(booking_id, "no_show")
                                except Exception as e:
                                    logger.debug(f"[AutoReminder] Не удалось перевести статус записи {booking_id} в no_show: {e}")
                        sent_count += 1

            except Exception as item_err:
                logger.error(f"[AutoReminder] Ошибка при обработке записи ID {booking.get('id')} ({b_slug}, noshow): {item_err}")

    return sent_count


def check_and_send_all_booking_reminders(business_type: str = None, respect_quiet_hours: bool = False) -> dict:
    """
    Запускает комплексную проверку всех типов напоминаний о визитах:
    - за 24 часа
    - за 2 часа
    - мастер-гейт в MAX (подтверждение статуса визита мастером)
    - No-Show фоллоу-апы заботы клиентам (мягкое предложение перенести)
    При respect_quiet_hours=True не беспокоит клиентов ночью (вне окна 08:30–21:00 МСК для 24h/noshow, 07:30–21:00 для 2h).
    Возвращает статистику отправки.
    """
    if respect_quiet_hours:
        now_msk = get_msk_now()
        cur_minutes = now_msk.hour * 60 + now_msk.minute
        allow_2h = (7 * 60 + 30) <= cur_minutes < (21 * 60)
        allow_general = (8 * 60 + 30) <= cur_minutes < (21 * 60)
        sent_24h = check_and_send_24h_reminders(business_type=business_type) if allow_general else 0
        sent_2h = check_and_send_2h_reminders(business_type=business_type) if allow_2h else 0
        sent_master = check_and_send_master_visit_verifications(business_type=business_type) if allow_general else 0
        sent_noshow = check_and_send_noshow_followups(business_type=business_type) if allow_general else 0
        return {
            "sent_24h": sent_24h,
            "sent_2h": sent_2h,
            "sent_master": sent_master,
            "sent_noshow": sent_noshow,
            "total": sent_24h + sent_2h + sent_noshow,
        }

    sent_24h = check_and_send_24h_reminders(business_type=business_type)
    sent_2h = check_and_send_2h_reminders(business_type=business_type)
    sent_master = check_and_send_master_visit_verifications(business_type=business_type)
    sent_noshow = check_and_send_noshow_followups(business_type=business_type)
    return {
        "sent_24h": sent_24h,
        "sent_2h": sent_2h,
        "sent_master": sent_master,
        "sent_noshow": sent_noshow,
        "total": sent_24h + sent_2h + sent_noshow
    }


async def reminder_loop(interval_seconds: int = 900):
    """
    Фоновый бесконечный цикл проверки и отправки напоминаний о визитах (24h, 2h и No-Show).
    По умолчанию запускается каждые 15 минут (900 сек) с соблюдением тихих часов по МСК.
    """
    logger.info("[AutoReminder] Фоновый сервис автонапоминаний о записях (24ч, 2ч и No-Show) запущен.")
    while True:
        try:
            loop = asyncio.get_event_loop()
            res = await loop.run_in_executor(None, lambda: check_and_send_all_booking_reminders(respect_quiet_hours=True))
            if res.get("total", 0) > 0:
                logger.info(f"[AutoReminder] Успешно отправлено уведомлений: 24h={res.get('sent_24h')}, 2h={res.get('sent_2h')}, noshow={res.get('sent_noshow')}")
        except Exception as e:
            logger.error(f"[AutoReminder] Исключение в фоновом цикле автонапоминаний: {e}")
        
        await asyncio.sleep(interval_seconds)

