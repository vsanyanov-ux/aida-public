# -*- coding: utf-8 -*-
"""Сборка контекста диалога: расписание, услуги, косметика, RAG БЗ, CRM-досье и Few-Shot."""

import logging
import re
from datetime import datetime, timedelta

from core.phone_utils import is_valid_phone, normalize_phone
from core.tenant import get_tenant_specialist_name
from core.utils import extract_all_dates_from_text, get_msk_now
from rag_search import get_kb_context
from services.few_shot_service import get_dynamic_few_shot_prompt
from services.order_service import resolve_real_phone
from services.slots_service import get_local_crm_slots, get_multiple_free_slots, get_upcoming_saturday_str

logger = logging.getLogger("ai_admin")


def _is_yellow_peel_context_active(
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


def build_proactive_schedule_context(
    agent,
    business_type: str = "gladkaya",
    store=None,
    user_message: str = "",
    session_messages: list = None,
    session_state: dict = None,
) -> str:
    """Формирует блок актуального расписания свободных и занятых слотов для инжекции в промпт."""
    if "check_slot" not in agent.features:
        return ""
    try:
        today_dt = get_msk_now()
        today_str = today_dt.strftime("%Y-%m-%d")
        tomorrow_str = (today_dt + timedelta(days=1)).strftime("%Y-%m-%d")
        biz = (business_type or "gladkaya").lower().strip()
        dates_to_fetch = [(today_dt + timedelta(days=offset)).strftime("%Y-%m-%d") for offset in range(7)]

        if user_message:
            for req_date in extract_all_dates_from_text(user_message):
                if req_date and req_date >= today_str and req_date not in dates_to_fetch:
                    dates_to_fetch.append(req_date)
        if session_messages:
            reset_idx = int((session_state or {}).get("broadcast_reset_index") or 0)
            recent_msgs = session_messages[reset_idx:] if 0 < reset_idx < len(session_messages) else session_messages
            for msg in reversed(recent_msgs[-6:]):
                if not isinstance(msg, dict):
                    continue
                m_text = str(msg.get("text", ""))
                if not m_text or m_text.strip().startswith("<system_feedback>"):
                    continue
                for hist_date in extract_all_dates_from_text(m_text):
                    if hist_date and hist_date >= today_str and hist_date not in dates_to_fetch:
                        dates_to_fetch.append(hist_date)

        dates_to_fetch = sorted(dates_to_fetch)

        weekdays_ru = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
        months_ru = ["", "января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"]

        lines = []
        spec_name = get_tenant_specialist_name(biz) or "специалистом"

        for d_str in dates_to_fetch:
            dt_obj = None
            try:
                dt_obj = datetime.strptime(d_str, "%Y-%m-%d")
                d_label = f"{dt_obj.day} {months_ru[dt_obj.month]} ({weekdays_ru[dt_obj.weekday()]})"
            except Exception:
                d_label = d_str

            if biz in ("gladkaya", "salon", "cosmetology") and dt_obj and dt_obj.weekday() == 6:
                day_line = (
                    f"- {d_label}: Индивидуальное согласование (НЕ выходной!). "
                    f"Связаться с {spec_name}, возможно, получится принять."
                )
                lines.append(day_line)
                continue

            free_slots, busy_slots, active_bookings = get_local_crm_slots(store, d_str)
            if not free_slots and d_str == today_str:
                free_desc = "на сегодня свободных окон больше нет (запись на сегодня завершена)"
            else:
                free_desc = ", ".join(free_slots) if free_slots else "нет свободных окон"

            day_line = f"- {d_label}: Свободные окна: {free_desc}"
            if busy_slots:
                busy_details = [f"{ab['time']} ({ab['client_name']})" for ab in active_bookings]
                busy_desc = ", ".join(busy_details) if busy_details else ", ".join(busy_slots)
                day_line += f" | ЗАНЯТЫЕ ОКНА: {busy_desc}"
            lines.append(day_line)

        is_yellow_peel_ctx = _is_yellow_peel_context_active(
            user_message, session_messages=session_messages, session_state=session_state, business_type=biz
        )
        yellow_guard_note = (
            "\n\n🟡 КРИТИЧЕСКОЕ ПРАВИЛО ДЛЯ ЖЁЛТОГО (РЕТИНОЕВОГО) ПИЛИНГА:\n"
            "- ЗАПРЕЩЕНО предлагать клиенту ближайшие свободные окна (сегодня/завтра) на жёлтый пилинг до проверки подготовки кремом с ретинолом!\n"
            "- Сначала спросите, пользуется ли клиентка сейчас кремом с ретинолом (если есть — попросите фото/состав для Татьяны и передайте [TRANSFER_TO_HUMAN]; если нет — деловым и заботливым тоном объясните необходимость предварительной подготовки кожи (без неё возможны стойкое покраснение и сильное шелушение) и сообщите, что специалист Татьяна свяжется для подбора крема с ретинолом и схемы его применения [TRANSFER_TO_HUMAN]).\n"
            "- Окошки ниже допустимы ТОЛЬКО если клиентка перешла на консультацию или всесезонный пилинг (миндальный/азелаиновый/BioRePeel) либо после личного одобрения Татьяны."
            if is_yellow_peel_ctx
            else ""
        )

        return (
            "### [АКТУАЛЬНОЕ РАСПИСАНИЕ СВОБОДНЫХ И ЗАНЯТЫХ СЛОТОВ В CRM]"
            + yellow_guard_note
            + "\n"
            + "\n".join(lines)
            + "\n\n⚠️ КРИТИЧЕСКИ ВАЖНЫЕ ПРАВИЛА РАСПИСАНИЯ:\n"
            "1. Категорически ЗАПРЕЩЕНО соглашаться, подтверждать запись или выводить тег [ORDER_JSON] на время, которое УЖЕ ЗАНЯТО в расписании!\n"
            "2. Если клиент просит записать или перенести на занятый слот:\n"
            "   - Вежливо сообщите клиенту, что запрошенное время уже занято.\n"
            "   - Сразу предложите 2–3 альтернативных свободных окна на этот день из списка свободных окон выше.\n"
            "   - Ни в коем случае НЕ выводите тег [ORDER_JSON] на занятое время!\n"
            "3. ЗАПИСЬ НА ВОСКРЕСЕНЬЕ (НОВАЯ БИЗНЕС-ЛОГИКА):\n"
            "   - Если клиент обращается с вопросом о записи на воскресенье: категорически ЗАПРЕЩЕНО говорить ему, что воскресенье выходной!\n"
            "   - Вместо этого ОБЯЗАТЕЛЬНО сказать, что по поводу записи на воскресенье нужно согласовать лично со специалистом — возможно, получится принять.\n"
            "   - Категорически ЗАПРЕЩЕНО самостоятельно подтверждать запись или выводить тег [ORDER_JSON] на воскресенье без личного согласования со специалистом.\n"
            "4. КАТЕГОРИЧЕСКИЙ ЗАПРЕТ ЗАПИСИ НА ПРОШЕДШЕЕ ВРЕМЯ:\n"
            "   - Категорически ЗАПРЕЩЕНО предлагать окошки или подтверждать запись на время, которое УЖЕ ПРОШЛО сегодня (например, если сейчас день или вечер, нельзя предлагать или записывать на утро или прошедшие часы)!\n"
            "   - Если клиент просит записать на время, которое уже прошло сегодня (например, днем/вечером просит на 11:00 утра) — категорически ЗАПРЕЩЕНО выводить [ORDER_JSON]! Вежливо объясните, что это время на сегодня уже прошло, и предложите оставшиеся свободные окна на сегодня (если есть) или на завтра/ближайшие дни.\n"
            "   - Если на сегодня свободных окон больше нет — предлагайте запись на завтра и последующие доступные дни!\n"
            "5. ФОРМАТ ПРЕДЛОЖЕНИЯ СЛОТОВ (ТОЧЕЧНО, БЕЗ ПРОСТЫНИ):\n"
            "   - Предлагайте клиенту 2–3 КОНКРЕТНЫХ свободных часа на выбор (например: «11:00, 14:00 или 17:00»). ЗАПРЕЩЕНО перечислять списком все 10–11 часов дня подряд или писать широкий интервал «с 09:00 до 19:00»!\n"
            "6. СВОБОДНЫЕ ОКНА:\n"
            "   - Если запрошенное клиентом время ПРИСУТСТВУЕТ в строке «Свободные окна» выше для этой даты — оно действительно свободно! Подтверждайте его и запрашивайте имя и контактный телефон."
        )
    except Exception as e:
        logger.error(f"[DialogEngine] Ошибка при вычислении проактивного расписания: {e}")
        return ""


def build_kb_context(query: str, business_type: str, agent) -> str:
    """Выполняет BM25 поиск по базе знаний и формирует контекстный блок."""
    if "kb" not in agent.features or not query:
        return ""
    try:
        return get_kb_context(query, business_type, top_n=3) or ""
    except Exception as kb_err:
        logger.error(f"[DialogEngine] Ошибка при поиске в базе знаний: {kb_err}")
        return ""


def build_services_catalog_context(store, business_type: str = "gladkaya", user_message: str = "") -> str:
    """Формирует структурированный контекст официального каталога услуг из БД CRM."""
    if not store or not hasattr(store, "services"):
        return ""

    biz = (business_type or "gladkaya").lower().strip()
    try:
        services = store.services.get_services(business_type=biz, only_active=True)
        if not services:
            return ""

        categories = {}
        for s in services:
            cat = s.get("category") or "Услуги"
            categories.setdefault(cat, []).append(s)

        lines = [
            "### [АКТУАЛЬНЫЙ ОФИЦИАЛЬНЫЙ ПРАЙС-ЛИСТ И КАТАЛОГ УСЛУГ (ИЗ ЛИЧНОГО КАБИНЕТА CRM)]",
            "Официальный перечень процедур и услуг кабинета:",
        ]

        for cat, items in categories.items():
            lines.append(f"\n{cat}:")
            for item in items:
                name = item.get("name", "").strip()
                price = int(item.get("price", 0))
                price_max = item.get("price_max")
                dur = item.get("duration_min", 60)
                desc = (item.get("description") or "").strip()
                desc_str = f" — {desc}" if desc else ""
                if price_max and int(price_max) > price:
                    price_str = f"{price:,} – {int(price_max):,}".replace(",", " ")
                else:
                    price_str = f"{price:,}".replace(",", " ")
                lines.append(f"- {name} — {price_str} ₽ ({dur} мин){desc_str}")

        lines.extend(
            [
                "\n⚠️ СТРОЖАЙШИЕ ПРАВИЛА ПРЕДОСТАВЛЕНИЯ ПРАЙСА И УСЛУГ:",
                "1. Опирайтесь СТРОГО на официальный каталог выше. Называйте процедуры и цены ТОЛЬКО из этого списка.",
                "2. КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО выдумывать несуществующие процедуры (например: ультразвуковая чистка, мезотерапия лица и др., если их нет в списке выше) или искажать цены!",
                "3. Если клиент просит «полный список», «все услуги с ценами», «полный прайс» или перечень процедур — обязательно отправьте ПОЛНЫЙ список всех услуг кабинета по категориям с ценами из этого каталога, не урезая и не пропуская категории!",
                "4. Форматирование категорий: пишите названия категорий чистым текстом без кавычек и без звездочек (например: Аппаратная косметология:, Инъекционная косметология: — строго без звездочек и без кавычек).",
                "5. В конце ответа с прайсом обязательно задайте ровно 1 вовлекающий вопрос (например: «Что вас интересует больше всего?» или «Какая процедура вас больше привлекает?»).",
            ]
        )

        return "\n".join(lines)
    except Exception as e:
        logger.error(f"[DialogEngine] Ошибка при формировании контекста каталога услуг: {e}")
        return ""


def build_cosmetics_catalog_context(store, business_type: str = "gladkaya", user_message: str = "") -> str:
    """Формирует структурированный контекст каталога косметики из изолированной БД тенанта."""
    if not store or not hasattr(store, "cosmetics"):
        return ""

    biz = (business_type or "gladkaya").lower().strip()

    try:
        catalog = store.cosmetics.get_catalog(business_type=biz, in_stock_only=True)
        if not catalog and biz in ("gladkaya", "salon", "cosmetology"):
            catalog = store.cosmetics.get_catalog(business_type="gladkaya", in_stock_only=True)
        if not catalog:
            return ""

        lines = []
        for idx, item in enumerate(catalog, 1):
            brand = item.get("brand", "")
            name = item.get("name", "")
            vol = item.get("volume", "")
            price = int(item.get("price", 0))
            skin_types = item.get("skin_types", "")
            desc = item.get("description", "")
            lines.append(f"{idx}. {brand}: {name} ({vol}) — {price} ₽. [Для: {skin_types}] — {desc}")

        catalog_text = "\n".join(lines)
        spec_name = get_tenant_specialist_name(biz) or "мастера"
        return (
            "### [АКТУАЛЬНЫЙ ОФИЦИАЛЬНЫЙ КАТАЛОГ КОСМЕТИКИ В НАЛИЧИИ (ИЗ ЛИЧНОГО КАБИНЕТА / CRM)]\n"
            f"{catalog_text}\n\n"
            "⚠️ СТРОЖАЙШИЕ ПРАВИЛА РЕКОМЕНДАЦИЙ И ПРОДАЖИ КОСМЕТИКИ:\n"
            "1. РЕКОМЕНДУЙТЕ И ПРЕДЛАГАЙТЕ К ПОКУПКЕ СРЕДСТВА ТОЛЬКО ИЗ ЭТОГО КАТАЛОГА ВЫШЕ!\n"
            "2. КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО выдумывать бренды, средства, объемы или цены!\n"
            "3. Если клиент спрашивает средство или бренд, которого НЕТ в каталоге кабинета выше:\n"
            "   - Прямо и честно ответьте, что данной позиции сейчас нет в наличии в кабинете.\n"
            f"   - Предложите консультацию специалиста ({spec_name}) по подбору домашнего ухода либо предложите уточнить у мастера.\n"
            "   - КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО предлагать оформить доставку/самовывоз или выводить [ORDER_JSON] на товар, которого нет в каталоге кабинета!"
        )
    except Exception as e:
        logger.error(f"[DialogEngine] Ошибка при формировании контекста каталога косметики: {e}")
        return ""


def _format_client_dossier_lines(store, client_obj, client_name: str) -> list:
    """Формирует строки досье клиента 360° и историю купленной косметики."""
    lines = []
    c_name = client_obj.get("name") or client_name or "Клиент"
    skin_prof = (client_obj.get("skin_profile") or "").strip()
    home_care = (client_obj.get("home_care") or "").strip()
    c_notes = (client_obj.get("notes") or "").strip()

    dossier_parts = []
    if skin_prof:
        dossier_parts.append(f"• Профиль кожи / Анамнез: {skin_prof}")
    if home_care:
        dossier_parts.append(f"• Назначенный домашний уход (протокол мастера): {home_care}")
    if c_notes:
        dossier_parts.append(f"• Заметки и особенности мастера: {c_notes}")

    if dossier_parts:
        lines.append(f"👤 ДОСЬЕ КЛИЕНТА В CRM ({c_name}):")
        lines.extend(dossier_parts)

    if hasattr(store, "cosmetics") and client_obj.get("id"):
        try:
            purchases = store.cosmetics.get_all_cosmetic_purchases(client_id=client_obj["id"])
            if purchases:
                cosm_lines = []
                for p in purchases:
                    p_name = p.get("product_name", "")
                    days_passed = p.get("days_passed", 0)
                    days_left = p.get("days_left", 0)
                    is_due = p.get("is_due", False)
                    status_text = "ПОРА ПОПОЛНИТЬ!" if is_due else f"осталось ~{days_left} дн."
                    cosm_lines.append(f"- {p_name} (куплен {p.get('purchase_date', '—')}, прошло {days_passed} дн., статус: {status_text})")
                if cosm_lines:
                    lines.append("\n🧴 КУПЛЕННАЯ КОСМЕТИКА И ТРЕКИНГ РАСХОДА:")
                    lines.extend(cosm_lines)
        except Exception as ce:
            logger.debug(f"[DialogEngine] Ошибка загрузки покупок косметики клиента: {ce}")
    return lines


def _format_client_bookings_lines(store, sender_phone: str, client_name: str) -> list:
    """Формирует строки активных и архивных записей клиента для контекста."""
    lines = []
    if not hasattr(store, "get_client_bookings_summary"):
        return lines

    summary = store.get_client_bookings_summary(phone=sender_phone, name=client_name)
    active_list = summary.get("active", [])
    completed_list = summary.get("completed", [])
    cancelled_list = summary.get("cancelled", [])

    if not active_list and not completed_list and not cancelled_list:
        lines.append("\n📅 АКТИВНЫЕ ЗАПИСИ: У клиента в CRM сейчас нет действующих записей (все слоты в расписании выше актуальны).")
        lines.append("⚠️ Если в переписке выше упоминались записи, которых нет в списке АКТИВНЫХ ЗАПИСЕЙ — они были ОТМЕНЕНЫ или УДАЛЕНЫ в CRM! Запрещено писать «ждём вас» на удалённую/отменённую запись или считать это время занятым.")
        return lines

    weekdays_ru = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
    months_ru = ["", "января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"]

    if active_list:
        lines.append("\n📅 АКТИВНЫЕ (ПРЕДСТОЯЩИЕ) ЗАПИСИ КЛИЕНТА В CRM:")
        for b in active_list:
            b_date = b.get("booking_date", "")
            b_time = b.get("booking_time", "")
            b_srv = b.get("service_name", "")
            b_status = b.get("status", "Подтверждена")
            b_notes = b.get("notes", "")

            date_label = b_date
            if b_date:
                try:
                    dt_obj = datetime.strptime(b_date, "%Y-%m-%d")
                    date_label = f"{dt_obj.day} {months_ru[dt_obj.month]} ({weekdays_ru[dt_obj.weekday()]})"
                except Exception as e:
                    logger.debug(f"[DialogEngine] Ошибка форматирования даты брони '{b_date}': {e}")

            status_label = "ПОДТВЕРЖДЕНА (АКТИВНА)" if b_status in ("confirmed", "подтверждена") else "ОЖИДАЕТ ПОДТВЕРЖДЕНИЯ"
            line = f"- Запись #{b.get('id')}: {date_label} в {b_time} — {b_srv} [Статус: {status_label}]"
            if b_notes:
                line += f" | {b_notes}"
            lines.append(line)
    else:
        lines.append("\n📅 АКТИВНЫЕ ЗАПИСИ: Нет действующих предстоящих записей.")

    if completed_list:
        lines.append("\n📜 АРХИВ ЗАВЕРШЕННЫХ ПРОЦЕДУР (УЖЕ ПРОВЕДЕНЫ / СОСТОЯЛИСЬ):")
        for b in completed_list:
            b_srv = b.get("service_name", "")
            b_date = b.get("booking_date", "")
            date_str = ""
            if b_date:
                try:
                    dt_obj = datetime.strptime(b_date, "%Y-%m-%d")
                    date_str = f" (была запланирована на {dt_obj.day} {months_ru[dt_obj.month]})"
                except Exception as e:
                    logger.debug(f"[DialogEngine] Ошибка форматирования архивной даты '{b_date}': {e}")
            lines.append(f"- Процедура «{b_srv}»{date_str} — УЖЕ ПРОВЕДЕНА (визит завершен, в CRM закрыта).")

    if cancelled_list:
        lines.append("\n🚫 ОТМЕНЁННЫЕ / УДАЛЁННЫЕ ЗАПИСИ (НЕДЕЙСТВИТЕЛЬНЫ, СЛОТЫ СВОБОДНЫ):")
        for b in cancelled_list[:5]:
            b_srv = b.get("service_name", "")
            b_date = b.get("booking_date", "")
            b_time = b.get("booking_time", "")
            date_str = b_date
            if b_date:
                try:
                    dt_obj = datetime.strptime(b_date, "%Y-%m-%d")
                    date_str = f"{dt_obj.day} {months_ru[dt_obj.month]}"
                except Exception:
                    pass
            lines.append(f"- {date_str} в {b_time} — «{b_srv}» [ОТМЕНЕНА В CRM — клиент на это время НЕ записан!]")

    lines.append("\n⚠️ КРИТИЧЕСКИ ВАЖНЫЕ ПРАВИЛА РАБОТЫ С ЗАПИСЯМИ:")
    lines.append("1. Процедуры со статусом «УЖЕ ПРОВЕДЕНА» или «ОТМЕНЕНА В CRM» — НЕДЕЙСТВИТЕЛЬНЫ! На них клиент сейчас НЕ записан, эти даты/слоты свободны (если не заняты другим клиентом в расписании), и их КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО упоминать как действующие записи, писать «ждём вас» или переносить!")
    lines.append("2. Список действующих записей выше содержит ВСЕ актуальные записи клиента. Если какой-то даты/времени в этом списке нет (даже если это время обсуждалось или подтверждалось ранее в переписке!), значит у клиента на это время НЕТ никакой записи — она была удалена или отменена!")
    lines.append("3. Когда клиент просит перенести свою запись на новую дату/время:")
    lines.append("   - Переносите его действующую АКТИВНУЮ запись на запрошенные клиентом новые дату и время.")
    lines.append("   - Подтвердите клиенту успешный перенос его активной записи.")
    lines.append("   - ОБЯЗАТЕЛЬНО выведите в самом конце ответа тег [ORDER_JSON] с новыми согласованными датой и временем!")
    return lines


def build_client_crm_context(store, sender_phone: str = "", client_name: str = "", business_type: str = "gladkaya") -> str:
    """Формирует структурированный контекст из CRM об актуальных записях и досье клиента."""
    if not store or (not sender_phone and not client_name):
        return ""

    try:
        lines = []
        client_obj = None
        if hasattr(store, "get_client_by_phone") and sender_phone:
            client_obj = store.get_client_by_phone(sender_phone)
        elif hasattr(store, "clients") and sender_phone:
            client_obj = store.clients.get_client_by_phone(sender_phone)

        if client_obj:
            lines.extend(_format_client_dossier_lines(store, client_obj, client_name))

        booking_lines = _format_client_bookings_lines(store, sender_phone, client_name)
        if booking_lines:
            lines.extend(booking_lines)

        if not lines:
            return ""

        header = "### [АКТУАЛЬНЫЕ ДАННЫЕ КЛИЕНТА ИЗ БАЗЫ ДАННЫХ CRM]"
        return "<system_feedback>\n" + header + "\n" + "\n".join(lines) + "\n</system_feedback>"
    except Exception as e:
        logger.error(f"[DialogEngine] Ошибка при формировании CRM-контекста клиента: {e}")
        return ""


def _assemble_turn_context(
    session_id: str,
    user_message: str,
    business_type: str,
    agent,
    active_store,
    session_state: dict,
    sender_phone: str,
    client_name: str,
) -> tuple[str, str, str]:
    """Извлекает имя/телефон и собирает проактивное расписание, каталоги, БЗ, CRM-досье и Few-Shot."""
    user_name_match = re.search(
        r"(?:\bменя зовут\b|\bмое имя\b|\bмоё имя\b|\bя\s*[-—:]\s*|\bя\s+)([А-Яа-яЁёA-Za-z]+)",
        user_message,
        re.IGNORECASE,
    )
    if user_name_match:
        cand_name = user_name_match.group(1).strip().capitalize()
        stop_name_candidates = (
            "клиент", "здравствуйте", "привет", "хочу", "можно", "заказ", "доставка", "этой", "завтра",
            "появилась", "появились", "думаю", "пигментация", "кожа", "крем", "волосы", "лицо", "тело",
            "вижу", "знаю", "была", "буду", "могу", "хотела", "хотел", "надо", "нужно",
        )
        if cand_name.lower() not in stop_name_candidates and len(cand_name) >= 2:
            if not client_name or client_name.strip().lower() in ("клиент", "пользователь", "оператор"):
                client_name = cand_name
                session_state["client_name"] = cand_name
                session_state["name"] = cand_name
                active_store.save_session_state(session_id, session_state)

    user_phone_match = re.search(
        r"(?:(?:\+?7|8)[\s\(\-]*(\d{3})[\s\)\-]*(\d{3})[\s\-]*(\d{2})[\s\-]*(\d{2})|(?<!\d)(9\d{2})[\s\)\-]*(\d{3})[\s\-]*(\d{2})[\s\-]*(\d{2})(?!\d))",
        user_message,
    )
    if user_phone_match:
        detected_p = normalize_phone(user_phone_match.group(0))
        if is_valid_phone(detected_p):
            session_state["phone"] = detected_p
            session_state["client_phone"] = detected_p
            session_state["real_phone"] = detected_p
            active_store.save_session_state(session_id, session_state)
            sender_phone = detected_p

        if not client_name or client_name.strip().lower() in ("клиент", "пользователь", "оператор"):
            adj_name_match = re.search(
                r"([А-ЯЁ][а-яё]{2,})\s*[,;:\-—]*\s*" + re.escape(user_phone_match.group(0)),
                user_message,
            )
            if adj_name_match:
                cand_adj = adj_name_match.group(1).strip()
                if cand_adj.lower() not in (
                    "клиент", "телефон", "номер", "мой", "контакт", "пилинг", "чистка", "завтра", "сегодня"
                ):
                    client_name = cand_adj
                    session_state["client_name"] = cand_adj
                    session_state["name"] = cand_adj
                    active_store.save_session_state(session_id, session_state)

    incomplete_phone_str = None
    if not user_phone_match:
        cand_digits = re.sub(r"\D", "", user_message)
        if (len(cand_digits) in (9, 10) and cand_digits.startswith(("79", "89", "9"))) or (
            len(cand_digits) == 10 and cand_digits.startswith(("7", "8"))
        ):
            incomplete_phone_str = cand_digits

    session_msgs_ctx = active_store.get_session_messages(session_id) if active_store else []
    retrieval_query = user_message
    if user_message and len(user_message.split()) <= 4:
        prev_bot_text = ""
        for m in reversed(session_msgs_ctx):
            if isinstance(m, dict) and m.get("role") == "assistant" and m.get("text"):
                prev_bot_text = str(m.get("text", ""))
                break
        if not prev_bot_text and session_state:
            prev_bot_text = str(session_state.get("reactivation_message", ""))
        if prev_bot_text:
            retrieval_query = f"{prev_bot_text[:280]} {user_message}".strip()

    context_parts = []
    if incomplete_phone_str:
        context_parts.append(
            f"<system_feedback>Внимание: Клиент указал неполный номер телефона '{incomplete_phone_str}' (не хватает цифр, указано {len(incomplete_phone_str)} вместо 11). "
            f"КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО подтверждать запись, запрещено выводить [ORDER_JSON] и запрещено вызывать инструменты бронирования! "
            f"Вежливо укажите клиенту, что в номере {incomplete_phone_str} не хватает одной цифры, и попросите уточнить полный 11-значный номер телефона.</system_feedback>"
        )
    schedule_ctx = build_proactive_schedule_context(
        agent,
        business_type=business_type,
        store=active_store,
        user_message=user_message,
        session_messages=session_msgs_ctx,
        session_state=session_state,
    )
    if schedule_ctx:
        context_parts.append(schedule_ctx)

    services_ctx = build_services_catalog_context(active_store, business_type=business_type, user_message=retrieval_query)
    if services_ctx:
        context_parts.append(services_ctx)

    cosmetics_ctx = build_cosmetics_catalog_context(active_store, business_type=business_type, user_message=retrieval_query)
    if cosmetics_ctx:
        context_parts.append(cosmetics_ctx)

    kb_ctx = build_kb_context(retrieval_query, business_type, agent)
    if kb_ctx:
        context_parts.append(kb_ctx)

    client_meta_parts = []
    if client_name and client_name.strip().lower() not in ("клиент", "оператор", "администратор"):
        client_meta_parts.append(f"Имя: {client_name}")
        if not sender_phone or not is_valid_phone(sender_phone):
            resolved_p = resolve_real_phone(client_name=client_name, store=active_store, session_id=session_id)
            if resolved_p and is_valid_phone(resolved_p):
                sender_phone = resolved_p
                session_state["phone"] = resolved_p
                session_state["client_phone"] = resolved_p
                active_store.save_session_state(session_id, session_state)
    if sender_phone and is_valid_phone(sender_phone):
        disp = (
            f"+7 ({sender_phone[1:4]}) {sender_phone[4:7]}-{sender_phone[7:9]}-{sender_phone[9:11]}"
            if len(sender_phone) == 11 and sender_phone.startswith("7")
            else sender_phone
        )
        client_meta_parts.append(f"Телефон: {disp}")
    if client_meta_parts:
        meta_str = ", ".join(client_meta_parts)
        context_parts.append(
            f"<system_feedback>Данные клиента из сообщения/канала связи: {meta_str}. "
            "Данные подтверждены клиентом, не запрашивайте их повторно!</system_feedback>"
        )

    crm_ctx = build_client_crm_context(
        store=active_store,
        sender_phone=sender_phone,
        client_name=client_name,
        business_type=business_type,
    )
    if crm_ctx:
        context_parts.append(crm_ctx)

    few_shot_ctx = get_dynamic_few_shot_prompt(user_query=retrieval_query, business_type=business_type, top_k=2)
    if few_shot_ctx:
        context_parts.append(few_shot_ctx)

    try:
        from services.reactivation.skills import build_active_skill_feedback

        skill_ctx = build_active_skill_feedback(session_state, business_type=business_type)
        if skill_ctx:
            context_parts.append(skill_ctx)
    except Exception:
        pass

    additional_context = "\n\n".join(context_parts) if context_parts else None
    return additional_context, sender_phone, client_name
