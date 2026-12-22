import os
import logging
from metrics import get_tracer

import functools

def observe_crm_sync(func):
    @functools.wraps(func)
    def wrapper(self, *args, **kwargs):
        tracer = get_tracer()
        if tracer:
            from opentelemetry.trace import SpanKind, StatusCode
            from openinference.semconv.trace import SpanAttributes
            with tracer.start_as_current_span("CRM-Sync", kind=SpanKind.INTERNAL) as span:
                span.set_attribute(SpanAttributes.OPENINFERENCE_SPAN_KIND, "CHAIN")
                data_arg = kwargs.get("order_data") or kwargs.get("cancel_data") or (args[0] if args else {})
                session_id = kwargs.get("session_id") or (args[2] if len(args) > 2 else None)
                span.set_attribute(SpanAttributes.INPUT_VALUE, str(data_arg))
                if session_id:
                    span.set_attribute(SpanAttributes.SESSION_ID, str(session_id))
                try:
                    res = func(self, *args, **kwargs)
                    span.set_attribute(SpanAttributes.OUTPUT_VALUE, str(res))
                    span.set_status(StatusCode.OK)
                    return res
                except Exception as exc:
                    span.set_status(StatusCode.ERROR, str(exc))
                    span.record_exception(exc)
                    raise
        return func(self, *args, **kwargs)
    return wrapper

import re
from abc import ABC, abstractmethod

from alfacrm_api import send_to_alfacrm, create_lesson, cancel_in_alfacrm
from agent_manager import agent_manager
from database import store, get_store

from core.utils import resolve_date_from_trial_time
from core.config import (
    ALFACRM_HOSTNAME, ALFACRM_EMAIL,
    ALFACRM_API_KEY, ALFACRM_BRANCH_ID, ALFACRM_LEAD_SOURCE_ID,
    ALFACRM_LEAD_SOURCE_ID_MAXBOT, BITRIX24_WEBHOOK_URL
)

logger = logging.getLogger("ai_admin")

class BaseCRMConnector(ABC):
    @abstractmethod
    def send_lead(self, order_data: dict, business_type: str, session_id: str, extra_info: dict = None) -> dict:
        """Отправляет лид/заказ в CRM и возвращает результат."""
        pass

    @abstractmethod
    def cancel_booking(self, cancel_data: dict, business_type: str, session_id: str, extra_info: dict = None) -> dict:
        """Отменяет запись/урок в CRM."""
        pass




class AlfaCRMConnector(BaseCRMConnector):
    @observe_crm_sync
    def send_lead(self, order_data: dict, business_type: str, session_id: str, extra_info: dict = None) -> dict:
        parent_name = order_data.get("parent_name", "")
        if not parent_name:
            parent_name = extra_info.get("first_name", "Родитель") if extra_info else "Родитель"
            
        phone = order_data.get("phone", "")
        child_name = order_data.get("child_name", "")
        child_age = order_data.get("child_age", "")
        trial_time = order_data.get("trial_time", "")
        descr = order_data.get("descr", "")
        
        # Подготовка примечания лида и выбор источника
        is_telegram = extra_info and extra_info.get("telegram")
        
        if is_telegram:
            note_prefix = "Запись через Telegram-бот."
            source_id = ALFACRM_LEAD_SOURCE_ID
        elif extra_info and "telegram" in extra_info and not extra_info["telegram"]:
            # Это MaxBot (VK Teams)
            note_prefix = "MAX"
            source_id = ALFACRM_LEAD_SOURCE_ID_MAXBOT
        else:
            note_prefix = "Запись через сайт."
            source_id = ALFACRM_LEAD_SOURCE_ID
            
        note = f"{note_prefix}\nРодитель: {parent_name}\nРебенок: {child_name} ({child_age} лет)\nВремя пробного: {trial_time}"
        if descr:
            note += f"\nПримечания: {descr}"
            
        logger.info(f"Сессия {session_id}. Отправка в AlfaCRM...")
        try:
            crm_result = send_to_alfacrm(
                hostname=ALFACRM_HOSTNAME,
                email=ALFACRM_EMAIL,
                api_key=ALFACRM_API_KEY,
                branch_id=ALFACRM_BRANCH_ID,
                lead_source_id=source_id,
                phone=phone,
                name=parent_name,
                note=note
            )
            logger.info(f"Сессия {session_id}. Результат AlfaCRM: {crm_result}")
            
            # Попробуем создать урок (запись в календаре), если лид успешно создан
            if crm_result.get("result") == "success":
                customer_id = None
                if crm_result.get("mock"):
                    customer_id = crm_result.get("customer_id")
                elif crm_result.get("data") and isinstance(crm_result["data"], dict):
                    customer_id = crm_result["data"].get("model", {}).get("id")
                    
                if customer_id:
                    # Определяем ID предмета
                    subject_id = 149  # Дефолт (Робототехника)
                    SUBJECT_MAP = {
                        101: 5,   # Scratch
                        102: 60,  # Minecraft
                        103: 1,   # Робототехника
                        104: 56,  # Python
                        105: 11,  # Создание сайтов
                        106: 4,   # Unity
                    }
                    products = order_data.get("products", [])
                    if products and isinstance(products, list):
                        sku = products[0].get("sku")
                        if sku in SUBJECT_MAP:
                            subject_id = SUBJECT_MAP[sku]
                            
                    # Парсим дату и время
                    match_time = re.search(r"(\d{1,2}:\d{2})", trial_time)
                    
                    req_date = None
                    req_time = match_time.group(1) if match_time else None
                    
                    state = store.get_session_state(session_id)
                    raw_checked_date = state.get("checked_date")
                    if not req_time:
                        req_time = state.get("checked_time")
                    
                    # Валидируем/пересчитываем дату с учётом дня недели из trial_time
                    req_date = resolve_date_from_trial_time(trial_time, raw_checked_date)
                    
                    logger.info(
                        f"Сессия {session_id}. trial_time='{trial_time}', "
                        f"raw_checked_date='{raw_checked_date}', resolved req_date='{req_date}', req_time='{req_time}'"
                    )
                        
                    if req_date and req_time:
                        logger.info(f"Сессия {session_id}. Создание урока в календаре для клиента {customer_id}, предмет {subject_id}...")
                        lesson_res = create_lesson(
                            hostname=ALFACRM_HOSTNAME,
                            email=ALFACRM_EMAIL,
                            api_key=ALFACRM_API_KEY,
                            branch_id=ALFACRM_BRANCH_ID,
                            date_str=req_date,
                            time_str=req_time,
                            customer_id=customer_id,
                            subject_id=subject_id,
                            lesson_type_id=3  # Пробный
                        )
                        logger.info(f"Сессия {session_id}. Результат создания урока: {lesson_res}")
                        if lesson_res.get("result") == "success":
                            crm_result["lesson_created"] = True
            return crm_result
        except Exception as e:
            logger.error(f"Ошибка при вызове AlfaCRM API: {e}")
            return {"result": "error", "message": str(e)}

    @observe_crm_sync
    def cancel_booking(self, cancel_data: dict, business_type: str, session_id: str, extra_info: dict = None) -> dict:
        client_name = cancel_data.get("client_name") or (extra_info.get("client_name") if extra_info else "") or "Клиент"
        phone = cancel_data.get("phone") or (extra_info.get("phone") if extra_info else "")
        booking_time = cancel_data.get("booking_time", "")
        note = f"Запрос отмены через ИИ-администратора ({business_type}). Сессия: {session_id}"
        
        logger.info(f"Сессия {session_id}. Отправка отмены в AlfaCRM (phone={phone}, booking_time={booking_time})...")
        try:
            res = cancel_in_alfacrm(
                hostname=ALFACRM_HOSTNAME,
                email=ALFACRM_EMAIL,
                api_key=ALFACRM_API_KEY,
                branch_id=ALFACRM_BRANCH_ID,
                phone=phone,
                name=client_name,
                booking_time=booking_time,
                note=note
            )
            return res
        except Exception as e:
            logger.error(f"Ошибка при отмене в AlfaCRM: {e}")
            return {"result": "error", "message": str(e)}


class Bitrix24CRMConnector(BaseCRMConnector):
    @observe_crm_sync
    def send_lead(self, order_data: dict, business_type: str, session_id: str, extra_info: dict = None) -> dict:
        import requests
        
        client_name = order_data.get("client_name", "Клиент")
        phone = order_data.get("phone", "")
        descr = order_data.get("descr", "")
        
        logger.info(f"Сессия {session_id}. Отправка лида в Bitrix24...")
        
        service = order_data.get("service", "Не выбрана")
        booking_time = order_data.get("booking_time", "Не указано")
        master = order_data.get("master", "Любой")
        
        title = f"Запись в салон: {client_name}"
        comments = f"<b>Услуга:</b> {service}<br>"
        comments += f"<b>Время записи:</b> {booking_time}<br>"
        comments += f"<b>Мастер:</b> {master}<br>"
        if descr:
            comments += f"<b>Дополнительно:</b> {descr}"
            
        tags = "салон-красоты"
        mock_data = {
            "client_name": client_name,
            "phone": phone,
            "service": service,
            "booking_time": booking_time,
            "master": master,
            "descr": descr
        }
        
        # Если вебхук пустой или содержит плейсхолдер — переходим в режим MOCK
        if not BITRIX24_WEBHOOK_URL or "your_webhook_token_here" in BITRIX24_WEBHOOK_URL or BITRIX24_WEBHOOK_URL.strip() == "":
            logger.info("BITRIX24_WEBHOOK_URL отсутствует или является плейсхолдером. Включена эмуляция (MOCK режим).")
            return {
                "result": "success",
                "mock": True,
                "message": "Лид успешно сэмулирован для Bitrix24 (режим MOCK)",
                "data": mock_data
            }
            
        url = BITRIX24_WEBHOOK_URL.strip()
        if not url.endswith("/"):
            url += "/"
        url += "crm.lead.add.json"
        
        payload = {
            "fields": {
                "TITLE": title,
                "NAME": client_name,
                "PHONE": [{"VALUE": phone, "VALUE_TYPE": "WORK"}],
                "COMMENTS": comments,
                "STATUS_ID": "NEW",
                "OPENED": "Y",
                "TAGS": tags
            },
            "params": {"REGISTER_SONET_EVENT": "Y"}
        }
        
        try:
            response = requests.post(url, json=payload, timeout=15)
            if response.status_code == 200:
                res_json = response.json()
                if "result" in res_json:
                    logger.info(f"Лид успешно создан в Bitrix24, ID: {res_json['result']}")
                    return {"result": "success", "lead_id": res_json["result"]}
                else:
                    error_msg = res_json.get("error_description", "Неизвестная ошибка API")
                    logger.error(f"Ошибка при создании лида в Bitrix24: {error_msg}")
                    return {"result": "error", "message": error_msg}
            else:
                logger.error(f"Ошибка Bitrix24 API: Код {response.status_code}, Ответ: {response.text}")
                return {"result": "error", "message": f"HTTP {response.status_code}: {response.text}"}
        except Exception as e:
            logger.exception("Исключение при отправке лида в Bitrix24")
            return {"result": "error", "message": str(e)}

    @observe_crm_sync
    def cancel_booking(self, cancel_data: dict, business_type: str, session_id: str, extra_info: dict = None) -> dict:
        import requests
        client_name = cancel_data.get("client_name") or (extra_info.get("client_name") if extra_info else "") or "Клиент"
        phone = cancel_data.get("phone") or (extra_info.get("phone") if extra_info else "")
        booking_time = cancel_data.get("booking_time", "")
        
        logger.info(f"Сессия {session_id}. Обработка отмены в Bitrix24 (client={client_name}, phone={phone}, booking_time={booking_time})...")
        
        if not BITRIX24_WEBHOOK_URL or "your_webhook_token_here" in BITRIX24_WEBHOOK_URL or BITRIX24_WEBHOOK_URL.strip() == "":
            return {
                "result": "success",
                "mock": True,
                "message": "Отмена записи успешно сэмулирована в Bitrix24 (режим MOCK)"
            }

        url_base = BITRIX24_WEBHOOK_URL.strip().rstrip("/") + "/"
        updated_leads = 0
        try:
            # 1. Поиск лида по телефону
            if phone:
                search_url = url_base + "crm.lead.list.json"
                filter_payload = {"filter": {"PHONE": phone}, "select": ["ID", "TITLE", "STATUS_ID"]}
                resp = requests.post(search_url, json=filter_payload, timeout=10)
                if resp.status_code == 200:
                    leads = resp.json().get("result", [])
                    for lead in leads:
                        lead_id = lead.get("ID")
                        if lead_id and lead.get("STATUS_ID") not in ("JUNK", "CONVERTED"):
                            upd_url = url_base + "crm.lead.update.json"
                            upd_payload = {
                                "id": lead_id,
                                "fields": {
                                    "STATUS_ID": "JUNK",
                                    "STATUS_DESCRIPTION": f"Отменено клиентом через ИИ-администратора. Время: {booking_time}"
                                }
                            }
                            requests.post(upd_url, json=upd_payload, timeout=10)
                            updated_leads += 1
                            logger.info(f"Лид Bitrix24 #{lead_id} переведен в статус JUNK (Отменен).")
        except Exception as e:
            logger.error(f"Ошибка смены статуса лида в Bitrix24: {e}")

        return {
            "result": "success",
            "mock": False,
            "updated_leads": updated_leads,
            "message": f"Отмена обработана в Bitrix24 (обновлено лидов: {updated_leads})"
        }


class LocalCRMConnector(BaseCRMConnector):
    """
    Коннектор к собственной локальной мини-CRM кабинета мастера (SQLite / YDB).
    Сохраняет заказы в таблицу `orders`, клиентов в `clients` и автоматически
    ставит покупки косметики на 45-дневный контроль в `cosmetic_purchases`.
    """
    @observe_crm_sync
    def send_lead(self, order_data: dict, business_type: str, session_id: str, extra_info: dict = None) -> dict:
        from core.tenant import resolve_business_type, get_tenant_cabinet_address
        from core.utils import is_procedure_or_service, estimate_service_price
        resolved_biz = resolve_business_type(business_type=business_type)
        client_name = order_data.get("client_name") or order_data.get("name") or (extra_info.get("first_name") if extra_info else "Клиент")
        phone = order_data.get("phone") or order_data.get("client_phone") or ""
        service = order_data.get("service") or order_data.get("items") or "Консультация"
        if isinstance(service, list):
            service = ", ".join(service)

        booking_time = order_data.get("booking_time") or order_data.get("appointment_time") or ""
        cab_addr = get_tenant_cabinet_address(resolved_biz)
        default_addr = f"🏢 Кабинет: {cab_addr}" if cab_addr and not cab_addr.startswith("🏢") and cab_addr != "Кабинет" else (cab_addr if cab_addr and cab_addr.startswith("🏢") else "🏢 Кабинет")
        
        is_proc = is_procedure_or_service(service, business_type=resolved_biz)
        address = order_data.get("address") or order_data.get("delivery_type") or default_addr

        # Для процедур адрес всегда салонный кабинет (защита от мусорных дат/слов диалога)
        if is_proc:
            if not address or not address.startswith("🏢") or any(kw in address.lower() for kw in ("завтра", "сегодня", "лифтинг", "лица", "урок", "чистк")):
                address = default_addr

        descr = order_data.get("descr") or order_data.get("notes") or ""

        target_store = get_store(resolved_biz)
        logger.info(f"Сессия {session_id}. Сохранение заявки в базу '{resolved_biz}' (client={client_name}, phone={phone})...")

        try:
            # 1. Добавляем/обновляем клиента в изолированной базе
            if phone:
                target_store.add_client(
                    name=client_name,
                    phone=phone,
                    balance="0.00",
                    source=f"assistant_{resolved_biz or 'local'}"
                )

            # 2. Формируем запись для таблицы orders
            descr_clean = descr.strip() if descr else ""

            raw_amount = order_data.get("amount") or order_data.get("price") or 0.0
            try:
                raw_amount = float(raw_amount or 0.0)
            except (ValueError, TypeError):
                raw_amount = 0.0

            if raw_amount <= 0.0 and service:
                raw_amount = estimate_service_price(service, business_type=resolved_biz)

            order_dict = {
                "business_type": resolved_biz,
                "name": client_name,
                "phone": phone,
                "address": address,
                "products": [service] if isinstance(service, str) else service,
                "service": service,
                "booking_time": booking_time,
                "descr": descr_clean,
                "status": "new",
                "amount": float(raw_amount or 0.0),
                "is_reschedule": bool(order_data.get("is_reschedule")),
            }

            session_state = target_store.get_session_state(session_id) if session_id else {}
            sess_order_id = session_state.get("crm_order_id") if session_state else None
            last_notified_service = session_state.get("last_notified_service", "") if session_state else ""

            if hasattr(target_store, "add_or_update_order"):
                order_id, is_new = target_store.add_or_update_order(order_dict, session_order_id=sess_order_id)
            else:
                order_id = target_store.add_order(order_dict)
                is_new = True

            if session_state and session_id:
                session_state["crm_order_id"] = order_id
                session_state["last_notified_service"] = service
                target_store.save_session_state(session_id, session_state)

            logger.info(f"Сессия {session_id}. Заказ #{order_id} (новый={is_new}) успешно сохранен в базе '{business_type}'.")

            # 3. Отправка карточки заказа в Telegram мастеру/администраторам
            skip_notify = False
            if extra_info and (extra_info.get("skip_notify") or extra_info.get("is_test")):
                skip_notify = True
            if order_data.get("skip_notify") or order_data.get("is_test"):
                skip_notify = True
            force_notify = (extra_info and extra_info.get("force_notify")) or order_data.get("force_notify")
            if not force_notify and (os.environ.get("ENV") == "test" or os.environ.get("TESTING") == "1" or os.environ.get("PYTEST_CURRENT_TEST")):
                skip_notify = True

            if not skip_notify:
                try:
                    from services.telegram_service import notify_admins_telegram
                    from core.phone_utils import format_display_phone
                    disp_phone = format_display_phone(phone, phone) if phone else "Не указан"
                    amount_str = f"{raw_amount:,.0f} ₽".replace(",", " ") if raw_amount and raw_amount > 0 else "Уточняется"
                    
                    if is_new:
                        header = f"🛍 <b>Новый заказ / Заявка в CRM (#{order_id})!</b>"
                    else:
                        header = f"🔄 <b>Уточнение к заявке (#{order_id})!</b>"

                    notify_text = (
                        f"{header}\n\n"
                        f"👤 <b>Клиент:</b> {client_name}\n"
                        f"📞 <b>Телефон:</b> {disp_phone}\n"
                        f"📦 <b>Товар / Услуга:</b> {service}\n"
                        f"⏰ <b>Время / Дата:</b> {booking_time or 'Не указано'}\n"
                        f"📍 <b>Способ получения / Адрес:</b> {address}\n"
                        f"💰 <b>Сумма:</b> {amount_str}\n"
                    )

                    # Формируем примечания: никогда не дублируем название услуги или адрес
                    clean_notes = descr_clean
                    if clean_notes:
                        clean_notes = re.sub(rf"^(?:Товар/Услуга|Товар / Услуга|Услуга|Товар|Выбранный курс):\s*{re.escape(service)}\s*[|.,;\n]*", "", clean_notes, flags=re.IGNORECASE).strip()
                        clean_notes = re.sub(rf"^{re.escape(service)}\s*[|.,;\n]*", "", clean_notes, flags=re.IGNORECASE).strip()
                        if clean_notes.lower().strip() in (
                            service.lower().strip(),
                            f"услуга: {service.lower().strip()}",
                            f"товар: {service.lower().strip()}",
                            f"товар/услуга: {service.lower().strip()}",
                            f"выбранный курс: {service.lower().strip()}"
                        ):
                            clean_notes = ""
                        if address and address in clean_notes:
                            clean_notes = clean_notes.replace(address, "").strip(" |.,;:-")

                    if clean_notes:
                        notify_text += f"📝 <b>Примечания:</b> {clean_notes}\n"
                        
                    notify_admins_telegram(
                        text=notify_text,
                        business_type=resolved_biz
                    )
                    logger.info(f"Сессия {session_id}. Telegram-уведомление (новый={is_new}) о заказе #{order_id} отправлено администраторам.")
                except Exception as tg_err:
                    logger.error(f"Не удалось отправить уведомление о заказе в Telegram: {tg_err}")

            return {
                "result": "success",
                "order_id": order_id,
                "is_new": is_new,
                "message": f"Заявка #{order_id} успешно сохранена в локальной CRM ({business_type})"
            }
        except Exception as e:
            logger.exception(f"Ошибка при сохранении заявки в локальную CRM: {e}")
            return {"result": "error", "message": str(e)}

    @observe_crm_sync
    def cancel_booking(self, cancel_data: dict, business_type: str, session_id: str, extra_info: dict = None) -> dict:
        phone = cancel_data.get("phone") or (extra_info.get("phone") if extra_info else "")
        booking_time = cancel_data.get("booking_time", "")
        client_name = cancel_data.get("client_name") or (extra_info.get("client_name") if extra_info else "") or "Клиент"
        target_date = (extra_info.get("target_date") if extra_info else None) or (resolve_date_from_trial_time(booking_time) if booking_time else None)

        target_store = get_store(business_type)
        logger.info(f"Сессия {session_id}. Отмена записи в базе '{business_type}' (client={client_name}, phone={phone}, time={booking_time}, target_date={target_date})...")
        
        try:
            from core.phone_utils import normalize_phone
            norm_p = normalize_phone(phone) if phone else ""
            phone_core = norm_p[-10:] if len(norm_p) >= 10 else norm_p
            active_sql = "status NOT IN ('cancelled', 'completed', 'отменен', 'отменено', 'отменена', 'проведено', 'выполнен', 'выполнено')"
            non_completed_sql = "status NOT IN ('completed', 'проведено', 'выполнен', 'выполнено')"
            note_tag = " [Отменено клиентом через ИИ]"
            with target_store._get_conn() as conn:
                if phone_core:
                    date_rows = []
                    if target_date:
                        date_rows = conn.execute(
                            f"SELECT id FROM bookings WHERE client_phone LIKE ? AND booking_date = ? AND {non_completed_sql}",
                            (f"%{phone_core}%", target_date)
                        ).fetchall()
                    if date_rows:
                        conn.execute(
                            f"UPDATE bookings SET status = 'cancelled', notes = CASE WHEN INSTR(COALESCE(notes, ''), ?) > 0 THEN notes ELSE COALESCE(notes, '') || ? END WHERE client_phone LIKE ? AND booking_date = ? AND {non_completed_sql}",
                            (note_tag.strip(), note_tag, f"%{phone_core}%", target_date)
                        )
                    elif not target_date:
                        conn.execute(
                            f"UPDATE bookings SET status = 'cancelled', notes = CASE WHEN INSTR(COALESCE(notes, ''), ?) > 0 THEN notes ELSE COALESCE(notes, '') || ? END WHERE client_phone LIKE ? AND {active_sql}",
                            (note_tag.strip(), note_tag, f"%{phone_core}%")
                        )
                        conn.execute(
                            f"UPDATE orders SET status = 'cancelled' WHERE phone LIKE ? AND {active_sql}",
                            (f"%{phone_core}%",)
                        )
                elif client_name and client_name.strip().lower() not in ("клиент", "оператор", "администратор", "пользователь"):
                    c_clean = client_name.strip()
                    date_rows = []
                    if target_date:
                        date_rows = conn.execute(
                            f"SELECT id FROM bookings WHERE client_name LIKE ? AND booking_date = ? AND {non_completed_sql}",
                            (f"%{c_clean}%", target_date)
                        ).fetchall()
                    if date_rows:
                        conn.execute(
                            f"UPDATE bookings SET status = 'cancelled', notes = CASE WHEN INSTR(COALESCE(notes, ''), ?) > 0 THEN notes ELSE COALESCE(notes, '') || ? END WHERE client_name LIKE ? AND booking_date = ? AND {non_completed_sql}",
                            (note_tag.strip(), note_tag, f"%{c_clean}%", target_date)
                        )
                    elif not target_date:
                        conn.execute(
                            f"UPDATE bookings SET status = 'cancelled', notes = CASE WHEN INSTR(COALESCE(notes, ''), ?) > 0 THEN notes ELSE COALESCE(notes, '') || ? END WHERE client_name LIKE ? AND {active_sql}",
                            (note_tag.strip(), note_tag, f"%{c_clean}%")
                        )
                        conn.execute(
                            f"UPDATE orders SET status = 'cancelled' WHERE name LIKE ? AND {active_sql}",
                            (f"%{c_clean}%",)
                        )
                conn.commit()
            return {"result": "success", "message": f"Запись успешно отменена в базе {business_type}"}
        except Exception as e:
            logger.error(f"Ошибка отмены в локальной CRM: {e}")
            return {"result": "error", "message": str(e)}


def get_crm_connector(business_type: str) -> BaseCRMConnector:
    agent = agent_manager.get_agent(business_type)
    if agent.crm_connector == "alfacrm":
        return AlfaCRMConnector()
    if agent.crm_connector == "local":
        return LocalCRMConnector()
    return Bitrix24CRMConnector()


