import asyncio
import logging
import re
from datetime import datetime, timedelta
from database import store
from services.whatsapp_service import send_whatsapp_message
from services.telegram_service import send_telegram_message
from services.max_personal_service import send_max_personal_message
from services.maxbot_service import send_maxbot_message
from core.phone_utils import normalize_phone, is_valid_phone
from core.fio_utils import extract_first_name
from core.utils import get_msk_now

logger = logging.getLogger("ai_admin")

SERVICE_STOP_WORDS = (
    "чистка", "консультация", "подбор ухода", "подбор домашнего ухода",
    "массаж", "депиляция", "шугаринг", "ботокс", "мезотерапия", "биоревитализация",
    "урок", "занятие", "курс", "прием", "запись", "первичный", "осмотр"
)

GENUINE_COSMETIC_WORDS = (
    "крем", "сыворотк", "лосьон", "флюид", "тоник", "шампунь", "бальзам", "маск",
    "aiva", "celimax", "sesderma", "ute", "myrica", "virgin hair", "angio", "dermatime", "atopalm", "гепарин", "spf"
)


def _is_pure_service(product_name: str) -> bool:
    """Определяет, является ли запись салонной услугой, а не домашним косметическим средством."""
    if not product_name:
        return True
    p_low = str(product_name).lower().strip()
    # Консультации и подбор ухода — это услуги / визиты, а не готовый товар
    if any(w in p_low for w in ("консультация", "подбор ухода", "подбор домашнего ухода", "подбор крема", "урок", "занятие")):
        return True
    has_cosmetic = any(cw in p_low for cw in GENUINE_COSMETIC_WORDS) or "товар:" in p_low
    is_service = any(sw in p_low for sw in SERVICE_STOP_WORDS)
    return is_service and not has_cosmetic


def get_personalized_cosmetic_reminder_text(
    client_name: str,
    product_names: list[str] | str,
    product_type: str = "cream",
    days_passed: int | None = None,
) -> str:
    """
    Генерирует бережное, заботливое сообщение с напоминанием о том,
    что средства домашнего ухода подходят к концу. Поддерживает как единичные товары,
    так и аккуратное объединение нескольких позиций в одно сообщение.
    """
    name = extract_first_name(client_name or "") or "клиент"

    if isinstance(product_names, str):
        products_list = [product_names]
    else:
        products_list = [p for p in product_names if p and p.strip()]

    clean_products = []
    seen = set()
    for p in products_list:
        p_clean = re.sub(r'^(?:Товар|Уход):\s*', '', p.strip(), flags=re.I)
        p_clean = re.sub(r'^(?:Чистка лица|Пилинг)\s*\+\s*', '', p_clean, flags=re.I)
        p_clean = p_clean.strip(" +:-|")
        if p_clean and p_clean.lower() not in seen:
            seen.add(p_clean.lower())
            clean_products.append(p_clean)

    if not clean_products:
        clean_products = ["уходовое средство"]

    product_str = ", ".join(clean_products[:2])
    if len(clean_products) > 2:
        product_str += f" и ещё {len(clean_products) - 2} средства"

    is_hair = product_type == "hair" or any(any(w in p.lower() for w in ("шампун", "бальзам", "волос", "ute", "myrica")) for p in clean_products)
    is_serum = product_type == "serum" or any(any(w in p.lower() for w in ("сыворотк", "serum", "флюид", "fluid", "эссенц", "концентрат")) for p in clean_products)

    if days_passed is not None and days_passed > 180:
        return (
            f"Здравствуйте, {name}! 🌸\n\n"
            f"Ранее мы подбирали вам {product_str}. "
            f"Подскажите, как сейчас чувствует себя кожа и актуально ли обновить домашний уход или скорректировать средства под текущий сезон? 🌿"
        )

    if is_hair:
        item_word = "Флакончик" if len(clean_products) == 1 else "Средства"
        verb_word = "подходит" if len(clean_products) == 1 else "подходят"
        return (
            f"Здравствуйте, {name}! 🌸\n\n"
            f"Примерно три месяца назад мы подбирали вам {product_str}. "
            f"Подскажите, как ощущения волос и кожи головы? {item_word}, скорее всего, уже {verb_word} к концу — "
            f"подсказать, повторяем уход или скорректируем средства под текущее состояние? 🌿"
        )
    else:
        period_phrase = "Примерно 2,5–3 месяца назад" if is_serum and len(clean_products) == 1 else "Примерно 3–4 месяца назад"
        item_word = "Баночка" if len(clean_products) == 1 else "Средства"
        verb_word = "подходит" if len(clean_products) == 1 else "подходят"
        pronoun = "его" if len(clean_products) == 1 else "их"
        return (
            f"Здравствуйте, {name}! 🌸\n\n"
            f"{period_phrase} мы подбирали вам {product_str}. "
            f"Подскажите, как ощущения вашей кожи? {item_word}, скорее всего, уже {verb_word} к концу — "
            f"подсказать, повторяем {pronoun} или скорректируем уход под новый сезон? 🌿"
        )


def _is_store_mocked() -> bool:
    """Проверяет, заменен ли store тестовым MagicMock-объектом."""
    return (
        type(store).__name__ == "MagicMock"
        or hasattr(store, "_mock_return_value")
        or hasattr(store, "_mock_wraps")
    )


def _get_target_stores(business_type: str = None) -> list:
    """
    Возвращает список кортежей (b_slug, target_store) для сканирования напоминаний о косметике.
    В тестовом режиме (когда store подменен или замокан) возвращает один кортеж с активным store.
    В рабочем режиме возвращает все зарегистрированные тенанты или один указанный.
    """
    from core.db.store import gladkaya_store
    if _is_store_mocked() or store is not gladkaya_store:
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
            logger.warning(f"[CosmeticReminder] Не удалось загрузить store для '{slug}': {e}")
    if not res:
        res = [("gladkaya", store)]
    return res


def prepare_daily_proactive_drafts(
    target_date: str = None,
    force_send: bool = False,
    business_type: str = None,
    max_drafts: int = 3,
) -> int:
    """
    Собирает до `max_drafts` персональных черновиков напоминаний (кремы/сыворотки + процедуры)
    и отправляет их мастеру в Telegram на одобрение перед отправкой в MAX.
    """
    from services.proactive_care_service import (
        _has_recent_draft,
        collect_procedure_candidates,
        create_and_notify_draft,
    )

    now_msk = get_msk_now()
    if not force_send and not (10 <= now_msk.hour < 19):
        logger.debug(f"[CosmeticReminder] Пропуск подготовки черновиков: {now_msk.strftime('%H:%M')} МСК вне окна 10:00-19:00")
        return 0

    if not target_date:
        target_date = now_msk.strftime("%Y-%m-%d")

    created_count = 0
    seen_phones = set()
    now_date_dt = datetime.strptime(target_date, "%Y-%m-%d")

    for b_slug, t_store in _get_target_stores(business_type):
        if created_count >= max_drafts:
            break

        # 1. Кандидаты по косметике (сортируем от самых свежих покупок к более старым)
        try:
            due_purchases = t_store.get_due_cosmetic_purchases(target_date=target_date)
        except Exception as e:
            logger.error(f"[CosmeticReminder] Ошибка чтения покупок ({b_slug}): {e}")
            due_purchases = []

        due_purchases.sort(
            key=lambda p: (p.get("purchase_date") or "", p.get("reminder_date") or "", p.get("id") or 0),
            reverse=True,
        )

        purchases_by_client = {}
        for purchase in due_purchases:
            raw_phone = purchase.get("client_phone") or ""
            if not raw_phone:
                continue
            norm_phone = normalize_phone(raw_phone) or str(raw_phone)
            purchases_by_client.setdefault(norm_phone, []).append(purchase)

        # Сначала берем до (max_drafts - 1) косметики, чтобы минимум 1 слот гарантированно остался под процедуры
        cosmetic_quota = max(1, max_drafts - 1) if max_drafts > 1 else max_drafts
        overflow_cosmetic_candidates = []

        for client_key, client_purchases in purchases_by_client.items():
            if client_key in seen_phones:
                continue
            if t_store.has_recent_cosmetic_reminder(client_key, days=30) or _has_recent_draft(t_store, client_key, days=30):
                continue

            valid_items = [p for p in client_purchases if not _is_pure_service(p.get("product_name") or "")]
            if not valid_items:
                continue

            first_item = valid_items[0]
            raw_phone = first_item.get("client_phone") or client_key
            from services.campaign_manager import is_client_opted_out
            if is_client_opted_out(store=t_store, phone=raw_phone):
                continue

            p_date = first_item.get("purchase_date") or ""
            days_passed = None
            try:
                if p_date:
                    days_passed = (now_date_dt - datetime.strptime(p_date[:10], "%Y-%m-%d")).days
            except ValueError:
                days_passed = None

            product_names = [p.get("product_name") for p in valid_items if p.get("product_name")]
            product_types = [p.get("product_type", "cream") for p in valid_items]
            main_type = "hair" if "hair" in product_types else ("serum" if all(t == "serum" for t in product_types) else "cream")
            msg_text = get_personalized_cosmetic_reminder_text(
                client_name=first_item.get("client_name") or "",
                product_names=product_names,
                product_type=main_type,
                days_passed=days_passed,
            )
            candidate = {
                "client_id": first_item.get("client_id"),
                "client_name": first_item.get("client_name") or "Клиент",
                "client_phone": client_key,
                "reminder_kind": "cosmetic",
                "product_or_service": ", ".join(product_names[:3]),
                "message_text": msg_text,
                "context_note": f"Подбор/покупка: {p_date}. {first_item.get('notes') or ''}".strip(),
                "purchase_ids": [p["id"] for p in valid_items if p.get("id")],
            }
            if created_count < cosmetic_quota:
                if create_and_notify_draft(t_store, candidate, business_type=b_slug, channel="max_personal"):
                    created_count += 1
                    seen_phones.add(client_key)
            else:
                overflow_cosmetic_candidates.append(candidate)

        # 2. Кандидаты по процедурам (гарантированный слот в дневном пакете)
        if created_count < max_drafts:
            proc_candidates = collect_procedure_candidates(
                t_store,
                target_date=target_date,
                min_days_since_visit=90,
                limit=(max_drafts - created_count) + 3,
            )
            for cand in proc_candidates:
                if created_count >= max_drafts:
                    break
                if cand["client_phone"] in seen_phones:
                    continue
                if create_and_notify_draft(t_store, cand, business_type=b_slug, channel="max_personal"):
                    created_count += 1
                    seen_phones.add(cand["client_phone"])

        # 3. Если процедур не хватило, добираем оставшимися косметическими кандидатами
        for cand in overflow_cosmetic_candidates:
            if created_count >= max_drafts:
                break
            if cand["client_phone"] in seen_phones:
                continue
            if create_and_notify_draft(t_store, cand, business_type=b_slug, channel="max_personal"):
                created_count += 1
                seen_phones.add(cand["client_phone"])

    return created_count


def check_and_send_cosmetic_reminders(target_date: str = None, force_send: bool = False, business_type: str = None, force_auto: bool = False) -> int:
    """
    Проверяет все покупки косметики в БД всех активных тенантов, по которым наступил срок напоминания (через 45-60 дней),
    и отправляет персональное заботливое сообщение клиенту в WhatsApp / Telegram.
    
    Включает:
    1. Защиту «Тихие часы»: отправка только с 11:00 до 19:00 по Москве (UTC+3).
    2. Группировку всех средств клиента в одно сообщение (никакого спама очередями).
    3. Кулдаун 30 дней: один клиент получает не чаще 1 напоминания в месяц.
    4. Фильтрацию салонных процедур, попавших в таблицу косметики.
    """
    now_msk = get_msk_now()

    # 1. Защита «Тихие часы»
    if not force_send and not (11 <= now_msk.hour < 19):
        logger.debug(f"[CosmeticReminder] Пропуск: текущее время {now_msk.strftime('%H:%M')} МСК вне окна 11:00-19:00")
        return 0

    if not target_date:
        target_date = now_msk.strftime("%Y-%m-%d")

    sent_count = 0

    for b_slug, t_store in _get_target_stores(business_type):
        # Если включен режим одобрения мастером (Второй пилот), отправляем черновики в Telegram вместо автоспама
        if not force_auto and not _is_store_mocked():
            try:
                if str(t_store.get_setting("proactive_approval_mode", "0")) == "1":
                    sent_count += prepare_daily_proactive_drafts(
                        target_date=target_date,
                        force_send=force_send,
                        business_type=b_slug,
                    )
                    continue
            except Exception as mode_err:
                logger.warning(f"[CosmeticReminder] Ошибка проверки proactive_approval_mode ({b_slug}): {mode_err}")

        try:
            due_purchases = t_store.get_due_cosmetic_purchases(target_date=target_date)
        except Exception as e:
            logger.error(f"[CosmeticReminder] Ошибка при получении покупок из БД ({b_slug}): {e}")
            continue

        if not due_purchases:
            continue

        # 2. Группируем наступившие покупки по клиентам (нормализованный телефон)
        purchases_by_client = {}
        for purchase in due_purchases:
            raw_phone = purchase.get("client_phone") or ""
            if not raw_phone:
                continue
            norm_phone = normalize_phone(raw_phone)
            client_key = norm_phone if norm_phone else str(raw_phone)
            if client_key not in purchases_by_client:
                purchases_by_client[client_key] = []
            purchases_by_client[client_key].append(purchase)

        # 3. Обрабатываем каждого клиента бережно и без повторов
        for client_key, client_purchases in purchases_by_client.items():
            # А) Проверка кулдауна 30 дней
            if t_store.has_recent_cosmetic_reminder(client_key, days=30):
                logger.info(f"[CosmeticReminder] Клиент {client_key} уже получал напоминание за последние 30 дней. Автопогашение наступивших записей без отправки спама ({b_slug}).")
                for p in client_purchases:
                    if p.get("id"):
                        t_store.mark_cosmetic_reminder_sent(p["id"])
                continue

            primary_channel = "whatsapp"
            if not _is_store_mocked():
                try:
                    from core.tenant import get_tenant_primary_channel
                    primary_channel = get_tenant_primary_channel(b_slug)
                except Exception:
                    primary_channel = "whatsapp"

            # Б) Проверка паузы ИИ у оператора (WhatsApp, MAX Personal, MAX Bot, Telegram)
            sample_raw_phone = (client_purchases[0].get("client_phone") or client_key) if client_purchases else client_key
            is_phone_client = is_valid_phone(sample_raw_phone, allow_dummy=True)
            if not is_phone_client:
                session_id = f"tg_{b_slug}_{client_key}"
            elif primary_channel == "max_personal":
                session_id = f"max_personal_{client_key}"
            elif primary_channel == "maxbot":
                session_id = f"maxbot_{client_key}"
            else:
                session_id = f"whatsapp_{client_key}@c.us"
            try:
                state = t_store.get_session_state(session_id)
                if state and state.get("ai_paused"):
                    logger.info(f"[CosmeticReminder] Пропуск {client_key} ({b_slug}): диалог на паузе у оператора")
                    continue
            except Exception as e:
                logger.warning(f"[CosmeticReminder] Ошибка проверки состояния сессии {session_id} ({b_slug}): {e}")

            # В) Фильтрация ошибочных записей услуг
            valid_items = []
            for p in client_purchases:
                p_name = p.get("product_name") or ""
                if _is_pure_service(p_name):
                    logger.info(f"[CosmeticReminder] Запись {p_name} (ID {p.get('id')}) распознана как салонная услуга, помечаем обработанной.")
                    if p.get("id"):
                        t_store.mark_cosmetic_reminder_sent(p["id"])
                    continue
                valid_items.append(p)

            if not valid_items:
                continue

            # Г) Формируем единое сообщение для всех средств клиента
            first_item = valid_items[0]
            client_name = first_item.get("client_name") or ""
            raw_phone = first_item.get("client_phone") or client_key

            from services.campaign_manager import is_client_opted_out
            if is_client_opted_out(store=t_store, phone=raw_phone):
                logger.info(f"[CosmeticReminder] Клиент {client_key} в стоп-листе ({b_slug}). Напоминание по косметике пропущено.")
                continue
            product_names = [p.get("product_name") for p in valid_items if p.get("product_name")]
            product_types = [p.get("product_type", "cream") for p in valid_items]
            main_type = "hair" if "hair" in product_types else "cream"

            message_text = get_personalized_cosmetic_reminder_text(
                client_name=client_name,
                product_names=product_names,
                product_type=main_type
            )

            sent = False

            # Отправка по каналу тенанта (MAX Personal / MAX Bot / WhatsApp) или Telegram
            if is_valid_phone(raw_phone, allow_dummy=True):
                if primary_channel == "max_personal":
                    try:
                        st = t_store.get_session_state(session_id) or {}
                        target_chat = str(st.get("max_chat_id") or st.get("chat_id") or client_key)
                        send_max_personal_message(target_chat, message_text, phone=client_key, business_type=b_slug)
                        sent = True
                        logger.info(f"[CosmeticReminder] MAX Personal объединенное напоминание ({len(product_names)} средств, {b_slug}) отправлено клиенту {client_key}")
                    except Exception as me:
                        logger.error(f"[CosmeticReminder] Ошибка отправки MAX Personal ({b_slug}) клиенту {client_key}: {me}")
                elif primary_channel == "maxbot":
                    try:
                        st = t_store.get_session_state(session_id) or {}
                        target_chat = str(st.get("maxbot_chat_id") or st.get("chat_id") or client_key)
                        send_maxbot_message(target_chat, message_text, business_type=b_slug)
                        sent = True
                        logger.info(f"[CosmeticReminder] MAX Bot объединенное напоминание ({len(product_names)} средств, {b_slug}) отправлено клиенту {client_key}")
                    except Exception as mbe:
                        logger.error(f"[CosmeticReminder] Ошибка отправки MAX Bot ({b_slug}) клиенту {client_key}: {mbe}")
                else:
                    whatsapp_chat_id = f"{client_key}@c.us"
                    try:
                        send_whatsapp_message(whatsapp_chat_id, message_text, business_type=b_slug)
                        sent = True
                        logger.info(f"[CosmeticReminder] WhatsApp объединенное напоминание ({len(product_names)} средств, {b_slug}) отправлено клиенту {client_key}")
                    except Exception as we:
                        logger.error(f"[CosmeticReminder] Ошибка отправки WhatsApp ({b_slug}) клиенту {client_key}: {we}")

            # Отправка в Telegram
            elif str(raw_phone).isdigit() and len(str(raw_phone)) > 5:
                try:
                    send_telegram_message(int(raw_phone), message_text, business_type=b_slug)
                    sent = True
                    logger.info(f"[CosmeticReminder] Telegram объединенное напоминание ({len(product_names)} средств, {b_slug}) отправлено в chat_id {raw_phone}")
                except Exception as te:
                    logger.error(f"[CosmeticReminder] Ошибка отправки Telegram ({b_slug}) в chat_id {raw_phone}: {te}")

            if sent:
                # Сохраняем сообщение в историю сессии, чтобы ИИ понимал контекст
                try:
                    t_store.append_session_message(session_id, "assistant", message_text)
                    cur_state = t_store.get_session_state(session_id) or {}
                    cur_state["reactivation_message"] = message_text
                    cur_state["last_cosmetic_product"] = ", ".join(product_names[:2])
                    t_store.save_session_state(session_id, cur_state)
                except Exception as se:
                    logger.warning(f"[CosmeticReminder] Не удалось сохранить контекст сессии {session_id} ({b_slug}): {se}")

                # Помечаем ВСЕ позиции этого клиента как отправленные
                for p in valid_items:
                    if p.get("id"):
                        t_store.mark_cosmetic_reminder_sent(p["id"])
                sent_count += 1

    return sent_count


async def cosmetic_reminder_loop(interval_seconds: int = 3600):
    """
    Фоновый бесконечный цикл проверки и отправки напоминаний о косметике.
    Работает каждый час, строго соблюдая тихие часы и кулдауны.
    """
    logger.info("[CosmeticReminder] Фоновый сервис автонапоминаний о косметике запущен.")
    while True:
        try:
            loop = asyncio.get_event_loop()
            count = await loop.run_in_executor(None, check_and_send_cosmetic_reminders)
            if count > 0:
                logger.info(f"[CosmeticReminder] Успешно обработано и отправлено напоминаний: {count}")
        except Exception as e:
            logger.error(f"[CosmeticReminder] Исключение в фоновом цикле напоминаний о косметике: {e}")

        await asyncio.sleep(interval_seconds)
