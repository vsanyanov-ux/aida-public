import re
import json
import logging

from database import store
from agent_manager import agent_manager
from llm import call_yandex_gpt, trim_history_by_tokens
from alfacrm_api import get_lessons_for_date

from core.utils import resolve_date_from_trial_time
from services.slots_service import get_busy_and_free_slots
from core.config import (
    ALFACRM_HOSTNAME, ALFACRM_EMAIL, ALFACRM_API_KEY, 
    ALFACRM_BRANCH_ID, MAX_CONCURRENT_LESSONS, YANDEX_API_KEY, YANDEX_FOLDER_ID
)

logger = logging.getLogger("ai_admin")

def update_session_state(session_id: str, order_data: dict, business_type: str = None):
    """
    Обновляет накопленные в сессии сущности на основе извлеченного JSON заказа.
    """
    if not order_data:
        return
    try:
        from database import get_store
        active_store = get_store(business_type) if business_type else store
        state = active_store.get_session_state(session_id)
        for k, v in order_data.items():
            if v is not None and v != "":
                state[k] = v
        active_store.save_session_state(session_id, state)
        logger.info(f"Сессия {session_id}. Обновлен Session State: {state}")
    except Exception as e:
        logger.error(f"Ошибка при обновлении session_state: {e}")

def check_and_process_slot_request(session_id: str, ai_raw_reply: str, business_type: str, trace_id: str = None, additional_context: str = None) -> str:
    """
    Проверяет, содержит ли ответ ИИ запрос на проверку слота [CHECK_SLOT].
    Если содержит, запрашивает расписание из CRM, добавляет системное уведомление в историю
    и делает повторный запрос к LLM, возвращая новый ответ.
    В противном случае возвращает исходный ответ, добавив его в историю.
    """
    from database import get_store
    target_store = get_store(business_type)
    # Загружаем историю сообщений из базы данных
    messages = target_store.get_session_messages(session_id)
    agent = agent_manager.get_agent(business_type)
    
    match_slot = re.search(r"\[CHECK_SLOT\](.*?)\[/CHECK_SLOT\]", ai_raw_reply, re.DOTALL | re.IGNORECASE)
    if match_slot and "check_slot" in agent.features:
        try:
            slot_info = json.loads(match_slot.group(1).strip())
            req_date = resolve_date_from_trial_time(str(slot_info.get("date") or "")) or slot_info.get("date")
            req_time = slot_info.get("time") or ""
            
            # Нормализуем запрашиваемое время через единый нормализатор ('18 00', '14.00', '9:00' -> '09:00')
            from core.utils import extract_normalized_time
            req_time_norm = extract_normalized_time(str(req_time)) or str(req_time).strip()
            if len(req_time_norm) == 4 and req_time_norm[1] == ':':
                req_time_norm = "0" + req_time_norm

            biz = (business_type or "gladkaya").lower().strip()
            
            is_past = False
            is_sunday_coord = False
            from services.slots_service import get_local_crm_slots
            from core.utils import get_msk_now
            from datetime import datetime as _dt
            now_msk = get_msk_now()
            today_str = now_msk.strftime("%Y-%m-%d")
            now_time_str = now_msk.strftime("%H:%M")
            try:
                if _dt.strptime(req_date, "%Y-%m-%d").weekday() == 6:
                    is_sunday_coord = True
            except Exception:
                pass
            free_slots, busy_slots, _ = get_local_crm_slots(target_store, req_date, business_type=biz)
            is_past = req_date < today_str or (req_date == today_str and req_time_norm <= now_time_str)
            is_free = (not is_past) and (not is_sunday_coord) and (req_time_norm not in busy_slots) and (req_time_norm in free_slots)
            
            if is_free:
                system_feedback = f"<system_feedback>Результат проверки расписания: выбранное время {req_time} на дату {req_date} свободно. Пожалуйста, сообщи об этом клиенту и предложи продолжить запись.</system_feedback>"
                try:
                    state = target_store.get_session_state(session_id)
                    state["checked_date"] = req_date
                    state["checked_time"] = req_time
                    target_store.save_session_state(session_id, state)
                except Exception as se:
                    logger.error(f"Ошибка сохранения проверенного слота в session_state: {se}")
            elif is_sunday_coord:
                system_feedback = (
                    f"<system_feedback>Результат проверки расписания: дата {req_date} — воскресенье. "
                    f"Воскресенье НЕ выходной, но приём ведётся по индивидуальному согласованию со специалистом. "
                    f"Не выводите [ORDER_JSON] самостоятельно — вежливо сообщите клиенту, что уточните возможность записи на воскресенье у специалиста.</system_feedback>"
                )
            elif is_past:
                alternatives = ", ".join(free_slots) if free_slots else "нет свободных окон"
                system_feedback = f"<system_feedback>Результат проверки расписания: выбранное время {req_time} на дату {req_date} уже прошло. Свободные слоты в этот день: {alternatives}. Пожалуйста, сообщи об этом клиенту и предложи выбрать из свободных окон.</system_feedback>"
                try:
                    state = target_store.get_session_state(session_id)
                    state.pop("checked_date", None)
                    state.pop("checked_time", None)
                    target_store.save_session_state(session_id, state)
                except Exception as se:
                    logger.error(f"Ошибка сброса проверенного слота в session_state: {se}")
            else:
                alternatives = ", ".join(free_slots) if free_slots else "нет свободных окон"
                system_feedback = f"<system_feedback>Результат проверки расписания: выбранное время {req_time} на дату {req_date} уже занято. Свободные слоты в этот день: {alternatives}. Пожалуйста, сообщи об этом клиенту и предложи выбрать из свободных окон.</system_feedback>"
                try:
                    state = target_store.get_session_state(session_id)
                    state.pop("checked_date", None)
                    state.pop("checked_time", None)
                    target_store.save_session_state(session_id, state)
                except Exception as se:
                    logger.error(f"Ошибка сброса проверенного слота в session_state: {se}")
            
            # Очищаем исходный ответ от тега CHECK_SLOT перед записью в историю
            cleaned_raw = re.sub(r"\[CHECK_SLOT\].*?\[/CHECK_SLOT\]", "", ai_raw_reply, flags=re.DOTALL | re.IGNORECASE).strip()
            if not cleaned_raw:
                cleaned_raw = "Минутку, сейчас проверю расписание..."
            
            # Передаем <system_feedback> только во временный контекст для LLM, не сохраняя его в БД навсегда
            reflection_messages = [
                m for m in messages
                if not (isinstance(m, dict) and str(m.get("text", "")).strip().startswith("<system_feedback>"))
            ]
            reflection_messages.append({"role": "assistant", "text": cleaned_raw})
            reflection_messages.append({"role": "user", "text": system_feedback})
            
            logger.info(f"Сессия {session_id}. CHECK_SLOT перехвачен. Повторный запрос к LLM с результатами расписания.")
            history = trim_history_by_tokens(reflection_messages)
            new_reply = call_yandex_gpt(YANDEX_API_KEY, YANDEX_FOLDER_ID, history, business_type, session_id=session_id, trace_id=trace_id, additional_context=additional_context)
            logger.info(f"Сессия {session_id}. Повторный ответ ИИ после CHECK_SLOT: {new_reply}")
            
            # Записываем только чистый финальный ответ ассистента в историю
            messages.append({"role": "assistant", "text": new_reply})
            target_store.save_session_messages(session_id, messages)
            return new_reply
            
        except Exception as e:
            logger.exception("Ошибка при обработке CHECK_SLOT")
            
    # Если проверки слота не было или произошла ошибка, просто сохраняем исходный ответ
    messages.append({"role": "assistant", "text": ai_raw_reply})
    target_store.save_session_messages(session_id, messages)
    return ai_raw_reply


def _check_local_crm_slot(active_store, order_data: dict, state: dict, req_date: str, req_time_norm: str, business_type: str = "gladkaya") -> tuple[bool, str | None]:
    try:
        from services.slots_service import (
            get_local_crm_slots,
            get_slots_for_date,
            _is_non_blocking_retail_delivery,
            estimate_procedure_duration_minutes,
            _time_to_minutes,
        )
        from core.phone_utils import normalize_phone
        from core.utils import get_msk_now
        from datetime import timedelta
        client_phone = order_data.get("phone") or state.get("client_phone") or state.get("phone") or ""
        norm_client_p = normalize_phone(client_phone)
        client_core_p = norm_client_p[-10:] if len(norm_client_p) >= 10 else norm_client_p
        client_name = (order_data.get("client_name") or state.get("client_name") or state.get("name") or "").strip().lower()

        is_retail_delivery = _is_non_blocking_retail_delivery({
            "service_name": order_data.get("service") or "",
            "notes": f"{order_data.get('address') or ''} {order_data.get('delivery_type') or ''} {order_data.get('descr') or ''}",
        })

        now_msk = get_msk_now()
        today_str = now_msk.strftime("%Y-%m-%d")
        now_time_str = now_msk.strftime("%H:%M")

        req_dur = 60 if is_retail_delivery else estimate_procedure_duration_minutes(
            str(order_data.get("service") or ""),
            store=active_store,
            business_type=business_type,
        )

        # 0. Защита от записи в прошедшее время или прошедшую дату
        if req_date < today_str or (req_date == today_str and req_time_norm <= now_time_str):
            free_slots, _, _ = get_local_crm_slots(active_store, req_date, requested_duration_min=req_dur, business_type=business_type)
            if not free_slots:
                tomorrow_str = (now_msk + timedelta(days=1)).strftime("%Y-%m-%d")
                tomorrow_free, _, _ = get_local_crm_slots(active_store, tomorrow_str, requested_duration_min=req_dur, business_type=business_type)
                alternatives = f"на завтра ({tomorrow_str}): " + (", ".join(tomorrow_free) if tomorrow_free else "нет окон")
            else:
                alternatives = ", ".join(free_slots)

            system_feedback = (
                f"<system_feedback>ВНИМАНИЕ! Ошибка проверки расписания в CRM: выбранное время {req_time_norm} "
                f"на дату {req_date} УЖЕ ПРОШЛО (сейчас {now_time_str} МСК)! "
                f"КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО подтверждать запись на прошедшее время и запрещено выводить тег [ORDER_JSON]! "
                f"Пожалуйста, вежливо объясните клиенту, что это время ({req_time_norm}) на сегодня уже прошло, "
                f"и предложите актуальные свободные окна: {alternatives}.</system_feedback>"
            )
            logger.warning(f"[check_booking_slot_availability] Слот {req_date} {req_time_norm} УЖЕ В ПРОШЛОМ!")
            return False, system_feedback

        # Курьерская доставка баночки косметики не занимает кресло мастера
        if is_retail_delivery:
            return True, None

        # 1. Проверка рабочих часов кабинета (нельзя записать на 03:00 ночи или 22:00 вечера)
        day_slots = get_slots_for_date(req_date, business_type=business_type)
        if day_slots:
            open_time = day_slots[0]
            close_start_time = day_slots[-1]
            if req_time_norm < open_time or req_time_norm > close_start_time:
                free_slots, _, _ = get_local_crm_slots(active_store, req_date, requested_duration_min=req_dur, business_type=business_type)
                alternatives = ", ".join(free_slots[:4]) if free_slots else "нет свободных окон на этот день"
                system_feedback = (
                    f"<system_feedback>ВНИМАНИЕ! Выбранное время {req_time_norm} на дату {req_date} выходит за рамки рабочих часов приёма "
                    f"(доступное время начала записи: с {open_time} до {close_start_time})! "
                    f"КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО подтверждать запись на {req_time_norm} и выводить тег [ORDER_JSON]! "
                    f"Вежливо сообщите клиенту часы приёма и предложите доступные окна: {alternatives}.</system_feedback>"
                )
                logger.warning(f"[check_booking_slot_availability] Слот {req_date} {req_time_norm} вне рабочих часов ({open_time}..{close_start_time})!")
                return False, system_feedback

        # 2. Проверка пересечения интервалов с учётом длительности процедур и нечасовых слотов (напр. 14:30)
        free_slots, busy_slots, active_bookings = get_local_crm_slots(
            active_store,
            req_date,
            requested_duration_min=req_dur,
            business_type=business_type,
        )
        req_start = _time_to_minutes(req_time_norm)
        req_end = (req_start + req_dur) if req_start is not None else None

        overlapping_foreign = False
        for ab in active_bookings:
            ab_start = _time_to_minutes(ab.get("time", ""))
            ab_dur = max(30, int(ab.get("duration_min") or 60))
            ab_end = (ab_start + ab_dur) if ab_start is not None else None
            is_overlap = (
                (req_start is not None and req_end is not None and ab_start is not None and ab_end is not None and ab_start < req_end and req_start < ab_end)
                or (ab.get("time") == req_time_norm)
            )
            if not is_overlap:
                continue

            is_own_booking = False
            b_obj = active_store.bookings.get_booking_by_id(ab.get("id")) if hasattr(active_store, "bookings") else None
            if b_obj:
                b_phone = normalize_phone(b_obj.get("client_phone", ""))
                b_core = b_phone[-10:] if len(b_phone) >= 10 else b_phone
                b_name = str(b_obj.get("client_name", "")).strip().lower()
                if client_core_p and b_core and client_core_p == b_core:
                    is_own_booking = True
                elif client_name and b_name and (client_name in b_name or b_name in client_name) and len(client_name) >= 3:
                    is_own_booking = True
            if not is_own_booking:
                overlapping_foreign = True
                break

        if overlapping_foreign or (req_time_norm in busy_slots and not active_bookings):
            alternatives = ", ".join(free_slots) if free_slots else "нет свободных окон на этот день"
            system_feedback = (
                f"<system_feedback>ВНИМАНИЕ! Результат проверки расписания в CRM: выбранное время {req_time_norm} "
                f"на дату {req_date} УЖЕ ЗАНЯТО (пересекается с другой записью в расписании)! "
                f"Свободные окна на эту дату: {alternatives}. "
                f"КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО подтверждать запись или переносить на {req_time_norm}, и запрещено выводить тег [ORDER_JSON]! "
                f"Пожалуйста, вежливо сообщите клиенту, что время {req_time_norm} уже занято, и предложите выбрать из свободных окон: {alternatives}.</system_feedback>"
            )
            logger.warning(f"[check_booking_slot_availability] Слот {req_date} {req_time_norm} ЗАНЯТ в локальной CRM!")
            return False, system_feedback

        return True, None
    except Exception as e:
        logger.exception(f"Ошибка проверки занятости времени в локальной CRM: {e}")
        return True, None


def _check_alfacrm_slot(req_date: str, req_time_norm: str) -> tuple[bool, str | None]:
    try:
        from core.utils import get_msk_now
        from datetime import timedelta
        now_msk = get_msk_now()
        today_str = now_msk.strftime("%Y-%m-%d")
        now_time_str = now_msk.strftime("%H:%M")

        if req_date < today_str or (req_date == today_str and req_time_norm <= now_time_str):
            lessons = get_lessons_for_date(
                hostname=ALFACRM_HOSTNAME, email=ALFACRM_EMAIL, api_key=ALFACRM_API_KEY,
                branch_id=ALFACRM_BRANCH_ID, date_str=req_date
            )
            free_slots = get_busy_and_free_slots(lessons, req_date)
            alternatives = ", ".join(free_slots) if free_slots else "нет свободных окон"
            return False, (
                f"<system_feedback>ВНИМАНИЕ! Время {req_time_norm} на {req_date} УЖЕ ПРОШЛО (сейчас {now_time_str} МСК)! "
                f"Запись в прошлое запрещена! Предложите свободные окна: {alternatives}</system_feedback>"
            )
        try:
            h, m = map(int, req_time_norm.split(":"))
            req_end = f"{h+1:02d}:{m:02d}"
        except Exception:
            req_end = req_time_norm

        lessons = get_lessons_for_date(
            hostname=ALFACRM_HOSTNAME, email=ALFACRM_EMAIL, api_key=ALFACRM_API_KEY,
            branch_id=ALFACRM_BRANCH_ID, date_str=req_date
        )
        count = 0
        for lesson in lessons:
            time_from_raw = lesson.get("time_from", "")
            time_to_raw = lesson.get("time_to", "")
            if not time_from_raw or not time_to_raw:
                continue
            t_from = ":".join(time_from_raw.split()[-1].split(":")[:2])
            t_to = ":".join(time_to_raw.split()[-1].split(":")[:2])
            if t_from < req_end and req_time_norm < t_to:
                count += 1

        is_free = count < MAX_CONCURRENT_LESSONS
        logger.info(f"check_booking_slot_availability (AlfaCRM): count={count}, MAX={MAX_CONCURRENT_LESSONS}, is_free={is_free}")
        if is_free:
            return True, None
        else:
            free_slots = get_busy_and_free_slots(lessons, req_date)
            alternatives = ", ".join(free_slots) if free_slots else "нет свободных окон"
            system_feedback = (
                f"<system_feedback>Результат проверки расписания: выбранное время {req_time_norm} "
                f"на дату {req_date} уже занято. Свободные слоты в этот день: {alternatives}. "
                f"Пожалуйста, сообщи об этом клиенту и предложи выбрать из свободных окон.</system_feedback>"
            )
            return False, system_feedback
    except Exception as e:
        logger.exception("Ошибка проверки занятости времени при бронировании в AlfaCRM")
        return True, None


def check_booking_slot_availability(session_id: str, order_data: dict, business_type: str) -> tuple[bool, str | None]:
    """
    Проверяет, свободно ли время в заказе/записи перед окончательным оформлением
    в локальной базе SQLite активного кабинета.
    Возвращает (is_free, system_feedback_if_busy).
    """
    agent = agent_manager.get_agent(business_type)
    if "check_slot" not in agent.features or not order_data:
        return True, None

    time_val = order_data.get("booking_time") or order_data.get("trial_time") or order_data.get("appointment_time") or ""
    if not time_val:
        return True, None

    from core.utils import extract_normalized_time
    req_time = extract_normalized_time(str(time_val))

    from database import get_store
    active_store = get_store(business_type)
    state = active_store.get_session_state(session_id)
    raw_checked_date = state.get("checked_date")
    if not req_time:
        req_time = extract_normalized_time(str(state.get("checked_time") or "")) or state.get("checked_time")

    explicit_date = order_data.get("booking_date") or order_data.get("date") or ""
    req_date = resolve_date_from_trial_time(str(explicit_date), None) if explicit_date else None
    if not req_date:
        req_date = resolve_date_from_trial_time(time_val, raw_checked_date)
    if not req_date or not req_time:
        logger.warning(f"check_booking_slot_availability: не удалось определить дату/время для '{time_val}'")
        return True, None

    req_time_norm = req_time.strip()
    if len(req_time_norm) == 4 and req_time_norm[1] == ':':
        req_time_norm = "0" + req_time_norm

    biz = (business_type or "gladkaya").lower().strip()
    logger.info(f"check_booking_slot_availability: biz={biz}, time_val='{time_val}', req_date={req_date}, req_time={req_time_norm}")

    return _check_local_crm_slot(active_store, order_data, state, req_date, req_time_norm, business_type=biz)
