import json
import logging
import re
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from core.fio_utils import extract_first_name
from core.phone_utils import format_display_phone, is_valid_phone, normalize_phone
from core.utils import get_msk_now

logger = logging.getLogger("ai_admin")

# Сроки расхода косметики (в днях)
CREAM_LIFECYCLE_DAYS = 105   # 3–4 месяца
SERUM_LIFECYCLE_DAYS = 82    # 2.5–3 месяца
HAIR_LIFECYCLE_DAYS = 90     # ~3 месяца

SERUM_KEYWORDS = (
    "сыворотк", "serum", "флюид", "fluid", "эссенц", "концентрат", "ампул", "бустер"
)

COSMETIC_BRAND_OR_ITEM_KW = (
    "крем", "сыворотк", "spf", "тоник", "тонер", "гель", "флюид", "бальзам", "маск",
    "etimia", "angiopharm", "sesderma", "aiva", "atopalm", "celimax", "retises",
    "bioderma", "round lab", "сеспантенол", "ламедерм", "hydraderm", "c-vit", "akme", "kaine"
)

GENERIC_CARE_PLACEHOLDERS = (
    "индивидуальный подбор",
    "по протоколу татьяны",
    "индивидуальная консультация",
    "индивидуальный план",
    "профессиональный домашний уход, кремы и сыворотки",
    "кремы и сыворотки по типу кожи",
    "кремовый уход",
    "сыворотки, легкие эмульсии",
    "очищение, увлажнение",
)

_DATE_RE = re.compile(r"\b(\d{2})\.(\d{2})\.(\d{2,4})\b")


def get_cosmetic_lifecycle_days(product_name: str = "", product_type: str = "cream") -> int:
    """
    Возвращает расчетный срок расхода средства:
    - Сыворотка / флюид: 2.5–3 месяца (82 дня)
    - Крем и базовый уход: 3–4 месяца (105 дней)
    - Уход для волос: 90 дней
    """
    p_low = (product_name or "").lower()
    t_low = (product_type or "cream").lower().strip()

    if t_low == "serum" or any(kw in p_low for kw in SERUM_KEYWORDS):
        return SERUM_LIFECYCLE_DAYS
    if t_low == "hair":
        return HAIR_LIFECYCLE_DAYS
    return CREAM_LIFECYCLE_DAYS


def infer_cosmetic_product_type(product_name: str = "", default_type: str = "cream") -> str:
    """Определяет тип косметики (serum / hair / cream) по названию."""
    p_low = (product_name or "").lower()
    if any(kw in p_low for kw in SERUM_KEYWORDS):
        return "serum"
    if any(kw in p_low for kw in ("шампун", "бальзам", "волос", "ute", "myrica", "virgin hair")):
        return "hair"
    return default_type or "cream"


def ensure_proactive_drafts_table(store) -> None:
    """Создает таблицу черновиков проактивных напоминаний, если она еще не создана."""
    with store._get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS proactive_reminder_drafts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_type TEXT NOT NULL DEFAULT 'gladkaya',
                client_id INTEGER,
                client_name TEXT NOT NULL DEFAULT '',
                client_phone TEXT NOT NULL DEFAULT '',
                reminder_kind TEXT NOT NULL DEFAULT 'cosmetic',
                product_or_service TEXT NOT NULL DEFAULT '',
                channel TEXT NOT NULL DEFAULT 'max_personal',
                message_text TEXT NOT NULL,
                context_note TEXT NOT NULL DEFAULT '',
                purchase_ids_json TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                resolved_at TIMESTAMP
            )
            """
        )
        conn.commit()


def _parse_ddmmyy(d: str, m: str, y: str) -> Optional[datetime]:
    yy = int(y)
    if len(y) == 2:
        yy = 2000 + yy if yy <= 30 else 1900 + yy
    try:
        return datetime(yy, int(m), int(d))
    except ValueError:
        return None


def _extract_dates_from_text(text: str) -> List[datetime]:
    dates = []
    for d, m, y in _DATE_RE.findall(text or ""):
        dt = _parse_ddmmyy(d, m, y)
        if dt:
            dates.append(dt)
    return dates


def _extract_cosmetic_items_from_home_care(home_care: str) -> List[str]:
    """Выделяет конкретные косметические средства из текстового поля home_care."""
    if not home_care:
        return []
    low = home_care.lower().strip()
    if any(ph in low for ph in GENERIC_CARE_PLACEHOLDERS):
        return []

    # Ищем фрагмент после "Домашний уход:" или "Дома:" если он есть
    match = re.search(r"(?:Домашний уход|Дома)\s*:\s*(.+?)(?:\.\s*Фото|$)", home_care, flags=re.I)
    segment = match.group(1) if match else home_care

    raw_parts = [p.strip(" .;") for p in segment.split(",") if p.strip()]
    items = []
    for part in raw_parts:
        p_low = part.lower()
        if len(part) < 3 or len(part) > 90:
            continue
        # Отсекаем явные процедуры и этапы кабинетной чистки (например, "20 мин", "холодного гидрирования")
        if re.search(r"\b\d+\s*(?:мин|сл\.|сло[яе]|ед\b)", p_low):
            continue
        if any(proc in p_low for proc in (
            "пилинг", "чистка", "плазмолифтинг", "биоревитализац", "биорепарац",
            "рф-лифтинг", "релатокс", "диспорт", "plinest", "карбокси", "липолитик",
            "ботокс", "холодного гидрирования", "экстракция", "механическая", "поросуживающ"
        )):
            continue
        if any(kw in p_low for kw in COSMETIC_BRAND_OR_ITEM_KW):
            items.append(part)
    return items[:4]


def sync_clients_to_cosmetic_purchases(store, business_type: str = "gladkaya") -> int:
    """
    Переносит реальные средства домашнего ухода из карточек clients (max_cards и др.)
    в таблицу cosmetic_purchases с корректными сроками (82 дня для сывороток, 105 дней для кремов).
    Идемпотентно: не создает дубликаты для уже внесенных средств клиента.
    """
    added = 0
    with store._get_conn() as conn:
        clients = conn.execute(
            """
            SELECT id, name, phone, home_care, skin_profile, created_at
            FROM clients
            WHERE phone IS NOT NULL AND TRIM(phone) != ''
              AND home_care IS NOT NULL AND TRIM(home_care) != ''
              AND source IN ('max_cards', 'gladkaya_csv', 'manual_import', 'direct')
            """
        ).fetchall()

        for c in clients:
            c_dict = dict(c)
            items = _extract_cosmetic_items_from_home_care(c_dict.get("home_care") or "")
            if not items:
                continue

            raw_phone = c_dict["phone"]
            norm = normalize_phone(raw_phone)
            if not norm or not is_valid_phone(norm):
                continue
            p_core = norm[-10:]

            # Берем последнюю дату визита из карточки или дату создания карточки
            care_dates = _extract_dates_from_text(f"{c_dict.get('skin_profile') or ''} {c_dict.get('home_care') or ''}")
            if care_dates:
                purchase_dt = max(care_dates)
                date_note = "Из карточки клиента (дата визита)"
            else:
                purchase_dt = datetime(2026, 8, 30)  # дата оцифровки max_cards
                date_note = "Из карточки клиента (ориентировочно)"

            purchase_date_str = purchase_dt.strftime("%Y-%m-%d")

            for item_name in items:
                exists = conn.execute(
                    """
                    SELECT id FROM cosmetic_purchases
                    WHERE client_phone LIKE ? AND LOWER(TRIM(product_name)) = ?
                    LIMIT 1
                    """,
                    (f"%{p_core}%", item_name.strip().lower())
                ).fetchone()
                if exists:
                    continue

                p_type = infer_cosmetic_product_type(item_name)
                lifecycle = get_cosmetic_lifecycle_days(item_name, p_type)
                store.add_cosmetic_purchase(
                    client_name=c_dict.get("name") or "Клиент",
                    client_phone=norm,
                    product_name=item_name,
                    product_type=p_type,
                    purchase_date=purchase_date_str,
                    lifecycle_days=lifecycle,
                    client_id=c_dict["id"],
                    notes=date_note,
                )
                added += 1

    return added


def _extract_visit_entries(skin_profile: str, home_care: str) -> List[Tuple[str, str]]:
    """
    Извлекает пары (service_name, YYYY-MM-DD) из текстовых полей карточки клиента.
    Ищет фрагменты вида '...процедура... (DD.MM.YY, DD.MM.YY)'.
    """
    entries: List[Tuple[str, str]] = []
    seen = set()
    blob = f"{skin_profile or ''}. {home_care or ''}"

    # Разбиваем на предложения/фрагменты, но не рвем скобки с датами
    chunks = re.split(r"\.(?!\d)\s+|\n+", blob)
    for chunk in chunks:
        chunk = chunk.strip(" .;")
        if not chunk:
            continue
        dates = _extract_dates_from_text(chunk)
        if not dates:
            continue

        # Выделяем название процедуры до первой скобки или двоеточия с датами
        clean_srv = re.sub(r"\([^)]*\d{2}\.\d{2}\.\d{2,4}[^)]*\)", "", chunk)
        clean_srv = re.sub(r"\b\d{2}\.\d{2}\.\d{2,4}\b", "", clean_srv)
        clean_srv = re.sub(r"^(?:Курс пилингов|Курс|Домашний уход|Дома|Визиты\s*\d{4})\s*:\s*", "", clean_srv, flags=re.I)
        clean_srv = clean_srv.strip(" :-,;—")
        if not clean_srv or len(clean_srv) < 3:
            clean_srv = "Косметологический визит"
        if len(clean_srv) > 100:
            clean_srv = clean_srv[:97].rstrip() + "..."

        for dt in dates:
            d_str = dt.strftime("%Y-%m-%d")
            key = (clean_srv.lower(), d_str)
            if key not in seen:
                seen.add(key)
                entries.append((clean_srv, d_str))

    return entries


def sync_clients_to_visit_history(store, business_type: str = "gladkaya") -> int:
    """
    Переносит исторические визиты и процедуры из текстовых карточек clients (max_cards и др.)
    в таблицу bookings со статусом 'completed' и погашенными флагами напоминаний.
    Идемпотентно: не создает дубликаты при повторном запуске.
    """
    added = 0
    with store._get_conn() as conn:
        clients = conn.execute(
            """
            SELECT id, name, phone, skin_profile, home_care
            FROM clients
            WHERE source IN ('max_cards', 'gladkaya_csv', 'manual_import', 'direct')
              AND ((home_care IS NOT NULL AND TRIM(home_care) != '')
                   OR (skin_profile IS NOT NULL AND TRIM(skin_profile) != ''))
            """
        ).fetchall()

        for c in clients:
            c_dict = dict(c)
            entries = _extract_visit_entries(
                c_dict.get("skin_profile") or "",
                c_dict.get("home_care") or "",
            )
            if not entries:
                continue

            raw_phone = c_dict.get("phone") or ""
            norm_phone = normalize_phone(raw_phone) if raw_phone else ""
            phone_val = norm_phone or raw_phone
            p_core = norm_phone[-10:] if len(norm_phone) >= 10 else phone_val

            for srv_name, b_date in entries:
                if p_core:
                    exists = conn.execute(
                        """
                        SELECT id FROM bookings
                        WHERE client_phone LIKE ? AND booking_date = ? AND LOWER(TRIM(service_name)) = ?
                        LIMIT 1
                        """,
                        (f"%{p_core}%", b_date, srv_name.lower())
                    ).fetchone()
                else:
                    exists = conn.execute(
                        """
                        SELECT id FROM bookings
                        WHERE client_id = ? AND booking_date = ? AND LOWER(TRIM(service_name)) = ?
                        LIMIT 1
                        """,
                        (c_dict["id"], b_date, srv_name.lower())
                    ).fetchone()

                if exists:
                    continue

                conn.execute(
                    """
                    INSERT INTO bookings
                    (client_id, client_name, client_phone, service_name, booking_date, booking_time,
                     status, notes, reminder_sent_24h, reminder_sent_2h, reminder_sent_noshow,
                     tenant_id, source)
                    VALUES (?, ?, ?, ?, ?, '12:00', 'completed', 'Импорт из карточки клиента', 1, 1, 1, 1, 'max_cards_import')
                    """,
                    (c_dict["id"], c_dict.get("name") or "Клиент", phone_val, srv_name, b_date)
                )
                added += 1

        conn.commit()
    return added


def _has_recent_draft(store, client_phone: str, reminder_kind: Optional[str] = None, days: int = 30) -> bool:
    ensure_proactive_drafts_table(store)
    norm = normalize_phone(client_phone)
    p_core = norm[-10:] if len(norm) >= 10 else norm
    cutoff = (get_msk_now() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    with store._get_conn() as conn:
        if reminder_kind:
            row = conn.execute(
                """
                SELECT id FROM proactive_reminder_drafts
                WHERE client_phone LIKE ? AND reminder_kind = ?
                  AND status IN ('pending', 'approved_sent', 'skipped')
                  AND created_at >= ?
                LIMIT 1
                """,
                (f"%{p_core}%", reminder_kind, cutoff)
            ).fetchone()
        else:
            row = conn.execute(
                """
                SELECT id FROM proactive_reminder_drafts
                WHERE client_phone LIKE ?
                  AND status IN ('pending', 'approved_sent', 'skipped')
                  AND created_at >= ?
                LIMIT 1
                """,
                (f"%{p_core}%", cutoff)
            ).fetchone()
        return row is not None


def _build_procedure_reminder_text(client_name: str, skin_profile: str, home_care: str, last_dt: datetime) -> Tuple[str, str]:
    """Формирует мягкий персональный текст напоминания о процедуре."""
    name = extract_first_name(client_name or "") or "клиент"
    blob = f"{skin_profile} {home_care}".lower()

    if "купероз" in blob or "розацеа" in blob or "эритем" in blob or "сосуд" in blob:
        proc_label = "Уход при куперозе / восстановление барьера"
        text = (
            f"Здравствуйте, {name}! ❄️\n\n"
            f"С приходом холодов вспомнила про вашу кожу и нашу терапию (последний визит был {last_dt.strftime('%d.%m.%Y')}). "
            f"Как сейчас чувствуют себя щёчки, не беспокоит ли реакция на мороз? "
            f"Если хочется поддержать сосуды и укрепить барьер на зиму, буду рада подобрать удобное окошко 🌿"
        )
    elif "рф-лифтинг" in blob or "rf" in blob:
        proc_label = "РФ-лифтинг лица и шеи"
        text = (
            f"Здравствуйте, {name}! ✨\n\n"
            f"После нашего РФ-лифтинга ({last_dt.strftime('%d.%m.%Y')}) прошло уже несколько месяцев — "
            f"подскажите, как вам сейчас тонус и плотность кожи? "
            f"При желании можно запланировать поддерживающий визит или мягкое обновление к зиме 🌿"
        )
    elif "plinest" in blob or "hyalrepair" in blob or "биоревитализац" in blob or "биорепарац" in blob:
        proc_label = "Инъекционное восстановление / биорепарация"
        text = (
            f"Здравствуйте, {name}! 🌸\n\n"
            f"Посмотрела вашу карту — наш прошлый курс ({last_dt.strftime('%d.%m.%Y')}) был уже довольно давно. "
            f"Как сейчас ощущается кожа в холодный сезон, хватает ли увлажнения и сияния? "
            f"Если захочется поддержать ресурс кожи, подберём комфортное время 🤍"
        )
    else:
        proc_label = "Плановый уход / пилинг"
        text = (
            f"Здравствуйте, {name}! 🌸\n\n"
            f"Со времени вашего последнего визита ({last_dt.strftime('%d.%m.%Y')}) прошло уже больше трёх месяцев. "
            f"Как сейчас состояние кожи, всё ли комфортно с приходом зимы? "
            f"Если созрели на обновление или поддерживающую процедуру — напишите, подберу удобное окошко 🌿"
        )
    return proc_label, text


def collect_procedure_candidates(
    store,
    target_date: Optional[str] = None,
    min_days_since_visit: int = 90,
    limit: int = 5
) -> List[Dict[str, Any]]:
    """Находит клиенток из таблицы clients, которым пора мягко напомнить о процедуре."""
    now_dt = datetime.strptime(target_date, "%Y-%m-%d") if target_date else get_msk_now().replace(tzinfo=None)
    candidates = []

    with store._get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, name, phone, notes, skin_profile, home_care
            FROM clients
            WHERE phone IS NOT NULL AND TRIM(phone) != ''
              AND source IN ('max_cards', 'gladkaya_csv', 'manual_import', 'direct')
            """
        ).fetchall()

    parsed_rows = []
    for r in rows:
        d = dict(r)
        dates = _extract_dates_from_text(f"{d.get('skin_profile') or ''} {d.get('home_care') or ''}")
        if not dates:
            continue
        last_dt = max(dates)
        days_since = (now_dt - last_dt).days
        if days_since >= min_days_since_visit:
            parsed_rows.append((last_dt, days_since, d))

    # Приоритет тем, кто был в 2025-2026 (свежие, но уже пора вернуться)
    parsed_rows.sort(key=lambda x: x[0], reverse=True)

    for last_dt, days_since, d in parsed_rows:
        norm = normalize_phone(d["phone"])
        if not norm or not is_valid_phone(norm):
            continue
        from services.campaign_manager import is_client_opted_out
        if is_client_opted_out(client=d, store=store, phone=norm):
            continue
        if _has_recent_draft(store, norm, days=30):
            continue

        proc_label, msg_text = _build_procedure_reminder_text(
            d.get("name") or "",
            d.get("skin_profile") or "",
            d.get("home_care") or "",
            last_dt,
        )
        candidates.append({
            "client_id": d["id"],
            "client_name": d.get("name") or "Клиент",
            "client_phone": norm,
            "reminder_kind": "procedure",
            "product_or_service": proc_label,
            "message_text": msg_text,
            "context_note": f"Последний визит в карте: {last_dt.strftime('%d.%m.%Y')} ({days_since} дн. назад).",
            "purchase_ids": [],
        })
        if len(candidates) >= limit:
            break

    return candidates


def create_and_notify_draft(
    store,
    candidate: Dict[str, Any],
    business_type: str = "gladkaya",
    channel: str = "max_personal",
) -> Optional[int]:
    """Сохраняет черновик напоминания в БД и отправляет Татьяне в Telegram с кнопками одобрения."""
    ensure_proactive_drafts_table(store)
    with store._get_conn() as conn:
        cursor = conn.execute(
            """
            INSERT INTO proactive_reminder_drafts
            (business_type, client_id, client_name, client_phone, reminder_kind,
             product_or_service, channel, message_text, context_note, purchase_ids_json, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending')
            """,
            (
                business_type,
                candidate.get("client_id"),
                candidate.get("client_name", ""),
                candidate.get("client_phone", ""),
                candidate.get("reminder_kind", "cosmetic"),
                candidate.get("product_or_service", ""),
                channel,
                candidate["message_text"],
                candidate.get("context_note", ""),
                json.dumps(candidate.get("purchase_ids") or []),
            )
        )
        conn.commit()
        draft_id = cursor.lastrowid

    kind_badge = "🧴 Напоминание о креме/сыворотке" if candidate.get("reminder_kind") == "cosmetic" else "💆‍♀️ Напоминание о процедуре"
    disp_phone = format_display_phone(candidate.get("client_phone", ""), candidate.get("client_phone", ""))
    max_text = (
        f"{kind_badge} (#{draft_id})\n\n"
        f"👤 <b>Клиент:</b> {candidate.get('client_name', 'Клиент')} ({disp_phone})\n"
        f"📌 <b>Повод:</b> {candidate.get('product_or_service', '')}\n"
        f"📋 <i>{candidate.get('context_note', '')}</i>\n\n"
        f"💬 <b>Текст для отправки клиенту в MAX:</b>\n"
        f"<i>«{candidate['message_text']}»</i>"
    )
    reply_markup = {
        "inline_keyboard": [
            [
                {"text": "✅ Отправить в MAX", "callback_data": f"proactive_send_{business_type}_{draft_id}"},
                {"text": "⏭️ Пропустить", "callback_data": f"proactive_skip_{business_type}_{draft_id}"},
            ]
        ]
    }
    try:
        from services.maxbot_service import notify_admins_max
        sent_max = notify_admins_max(text=max_text, reply_markup=reply_markup, business_type=business_type)
        if not sent_max:
            from services.telegram_service import notify_admins_telegram
            notify_admins_telegram(text=max_text, reply_markup=reply_markup, business_type=business_type)
    except Exception as e:
        logger.error(f"[ProactiveCare] Ошибка отправки черновика #{draft_id} в бота-секретаря MAX: {e}")

    return draft_id


def parse_proactive_callback_data(data: str, default_business_type: str = "gladkaya") -> Optional[Tuple[str, str, int]]:
    """
    Разбирает callback_data вида:
    - proactive_send_<business_type>_<draft_id>
    - proactive_skip_<business_type>_<draft_id>
    - proactive_send_<draft_id>
    - proactive_skip_<draft_id>
    Возвращает (action, business_type, draft_id) или None.
    """
    raw = (data or "").strip()
    m = re.match(r"^proactive_(send|skip)_(?:([a-z0-9_]+)_)?(\d+)$", raw, flags=re.I)
    if not m:
        return None
    action = m.group(1).lower()
    b_type = (m.group(2) or default_business_type).lower()
    draft_id = int(m.group(3))
    return action, b_type, draft_id


def handle_proactive_draft_callback(
    store,
    draft_id: int,
    action: str,
    business_type: str = "gladkaya"
) -> Tuple[bool, str]:
    """
    Обрабатывает нажатие Татьяной кнопки в Telegram:
    - action='skip': помечает черновик пропущенным
    - action='send': отправляет сообщение в MAX, сохраняет контекст сессии и помечает покупки
    """
    ensure_proactive_drafts_table(store)
    with store._get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM proactive_reminder_drafts WHERE id = ?",
            (draft_id,)
        ).fetchone()
        if not row:
            return False, "Черновик не найден."
        draft = dict(row)

    if draft["status"] != "pending":
        return False, ""

    now_ts = get_msk_now().strftime("%Y-%m-%d %H:%M:%S")
    if action == "skip":
        with store._get_conn() as conn:
            conn.execute(
                "UPDATE proactive_reminder_drafts SET status = 'skipped', resolved_at = ? WHERE id = ?",
                (now_ts, draft_id)
            )
            conn.commit()
        return True, f"⏭️ #{draft_id} - Черновик пропущен."

    if action != "send":
        return False, "Неизвестное действие."

    client_phone = normalize_phone(draft["client_phone"]) or draft["client_phone"]
    from services.campaign_manager import is_client_opted_out
    if is_client_opted_out(store=store, phone=client_phone):
        with store._get_conn() as conn:
            conn.execute(
                "UPDATE proactive_reminder_drafts SET status = 'skipped', resolved_at = ? WHERE id = ?",
                (now_ts, draft_id),
            )
            conn.commit()
        return False, f"⛔ #{draft_id} - Клиент находится в стоп-листе, отправка отменена."
    msg_text = draft["message_text"]
    channel = draft.get("channel") or "max_personal"
    b_slug = draft.get("business_type") or business_type

    sent = False
    err_msg = ""
    if channel == "maxbot":
        session_id = f"maxbot_{client_phone}"
        try:
            from services.maxbot_service import send_maxbot_message
            st = store.get_session_state(session_id) or {}
            target_chat = str(st.get("maxbot_chat_id") or st.get("chat_id") or client_phone)
            send_maxbot_message(target_chat, msg_text, business_type=b_slug)
            sent = True
        except Exception as e:
            err_msg = str(e)
    else:
        session_id = f"max_personal_{client_phone}"
        try:
            from services.max_personal_service import send_max_personal_message
            st = store.get_session_state(session_id) or {}
            target_chat = str(st.get("max_chat_id") or st.get("chat_id") or client_phone)
            send_max_personal_message(target_chat, msg_text, phone=client_phone, business_type=b_slug)
            sent = True
        except Exception as e:
            err_msg = str(e)

    if not sent:
        logger.error(f"[ProactiveCare] Не удалось отправить черновик #{draft_id} в {channel}: {err_msg}")
        return False, f"Ошибка отправки в MAX: {err_msg}"

    # Сохраняем сообщение в историю сессии, чтобы Кира помнила контекст, когда клиентка ответит
    try:
        store.append_session_message(session_id, "assistant", msg_text)
        cur_state = store.get_session_state(session_id) or {}
        cur_state["reactivation_message"] = msg_text
        if draft["reminder_kind"] == "cosmetic":
            cur_state["last_cosmetic_product"] = draft["product_or_service"]
        store.save_session_state(session_id, cur_state)
    except Exception as se:
        logger.warning(f"[ProactiveCare] Ошибка сохранения истории сессии {session_id}: {se}")

    # Помечаем связанные покупки как отправленные
    try:
        purchase_ids = json.loads(draft.get("purchase_ids_json") or "[]")
        for pid in purchase_ids:
            store.mark_cosmetic_reminder_sent(int(pid))
    except Exception as pe:
        logger.warning(f"[ProactiveCare] Ошибка пометки покупок по черновику #{draft_id}: {pe}")

    with store._get_conn() as conn:
        conn.execute(
            "UPDATE proactive_reminder_drafts SET status = 'approved_sent', resolved_at = ? WHERE id = ?",
            (now_ts, draft_id)
        )
        conn.commit()

    return True, f"✅ #{draft_id} - Сообщение отправлено в MAX! Кира продолжит диалог при ответе клиентки."
