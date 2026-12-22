import xml.etree.ElementTree as ET
import os
import sys
import re
import json
import csv
import logging
import time
import random
import threading
from typing import Optional

from core.phone_utils import normalize_phone, clean_phones_from_text as clean_phone, is_valid_phone
from core.fio_utils import is_male, MALE_NAMES, MALE_KEYWORDS, extract_first_name

logger = logging.getLogger("ai_admin")

# Состояние активных кампаний в памяти (мультитенантное хранилище)
_campaign_states = {}
_campaign_state = {
    "is_running": False,
    "total": 0,
    "processed": 0,
    "sent": 0,
    "failed": 0,
    "logs": [],
    "last_updated": 0,
    "business_type": "gladkaya"
}
_campaign_states["gladkaya"] = _campaign_state
_campaign_lock = threading.Lock()

def _get_campaign_state_for_tenant(biz: str) -> dict:
    if biz not in _campaign_states:
        _campaign_states[biz] = {
            "is_running": False,
            "total": 0,
            "processed": 0,
            "sent": 0,
            "failed": 0,
            "logs": [],
            "last_updated": 0,
            "business_type": biz
        }
    return _campaign_states[biz]

DEFAULT_DAILY_LIMIT = 15
DEFAULT_CAMPAIGN_COOLDOWN_DAYS = 30
CAMPAIGN_WINDOW_START_HM = (11, 30)
CAMPAIGN_WINDOW_END_HM = (18, 30)


def _is_test_env() -> bool:
    return (
        os.environ.get("ENV") == "test"
        or os.environ.get("TESTING") == "1"
        or "pytest" in sys.modules
    )


def get_tenant_campaign_cooldown_days(store, business_type: str = "gladkaya") -> int:
    """Возвращает период кулдауна (в днях) между повторными касаниями рассылки для одного клиента."""
    if store is not None:
        try:
            val = store.get_setting("campaign_cooldown_days", "")
            if val is not None and str(val).strip() != "" and str(val).strip().isdigit():
                return max(0, int(str(val).strip()))
        except Exception:
            pass
    b_upper = (business_type or "gladkaya").upper()
    env_val = os.getenv(
        f"CAMPAIGN_COOLDOWN_DAYS_{b_upper}",
        os.getenv("CAMPAIGN_COOLDOWN_DAYS", str(DEFAULT_CAMPAIGN_COOLDOWN_DAYS)),
    )
    try:
        return max(0, int(env_val))
    except Exception:
        return DEFAULT_CAMPAIGN_COOLDOWN_DAYS


def is_within_campaign_send_window(now_dt=None) -> bool:
    """Проверяет, попадает ли текущее время в безопасное окно отправки (будни, 11:30–18:30 МСК)."""
    if now_dt is None:
        from core.utils import get_msk_now
        now_dt = get_msk_now()
    if not (0 <= now_dt.weekday() <= 4):
        return False
    hm = (now_dt.hour, now_dt.minute)
    return CAMPAIGN_WINDOW_START_HM <= hm <= CAMPAIGN_WINDOW_END_HM


def get_daily_campaign_sent(store, date_str: str = None) -> int:
    """Возвращает количество сообщений рассылки, отправленных за указанную дату (МСК)."""
    if not date_str:
        from core.utils import get_msk_now
        date_str = get_msk_now().strftime("%Y-%m-%d")
    if store is not None:
        try:
            val = store.get_setting(f"campaign_daily_sent_{date_str}", "0")
            return int(val or 0)
        except Exception:
            return 0
    return 0


def increment_daily_campaign_sent(store, date_str: str = None) -> int:
    """Увеличивает счетчик отправленных сообщений рассылки за сегодня."""
    if not date_str:
        from core.utils import get_msk_now
        date_str = get_msk_now().strftime("%Y-%m-%d")
    current = get_daily_campaign_sent(store, date_str)
    new_val = current + 1
    if store is not None:
        try:
            store.set_setting(f"campaign_daily_sent_{date_str}", str(new_val))
        except Exception as e:
            logger.warning(f"[CampaignManager] Не удалось обновить счетчик campaign_daily_sent: {e}")
    return new_val


def get_tenant_daily_limit(store, business_type: str = "gladkaya") -> int:
    """Возвращает суточный лимит рассылки для тенанта (по умолчанию 15)."""
    if store is not None:
        try:
            val = store.get_setting("campaign_daily_limit", "")
            if val and str(val).strip().isdigit():
                return int(str(val).strip())
        except Exception:
            pass
    b_upper = (business_type or "gladkaya").upper()
    env_val = os.getenv(f"CAMPAIGN_DAILY_LIMIT_{b_upper}", os.getenv("CAMPAIGN_DAILY_LIMIT", str(DEFAULT_DAILY_LIMIT)))
    try:
        return int(env_val)
    except Exception:
        return DEFAULT_DAILY_LIMIT


def get_campaign_status(business_type: str = "gladkaya") -> dict:
    from core.tenant import resolve_business_type
    from database import get_store
    biz = resolve_business_type(business_type=business_type)
    with _campaign_lock:
        state = dict(_get_campaign_state_for_tenant(biz))

    try:
        target_store = get_store(biz)
        daily_limit = get_tenant_daily_limit(target_store, biz)
        sent_today = get_daily_campaign_sent(target_store)
        state["daily_limit"] = daily_limit
        state["sent_today"] = sent_today
        state["remaining_today"] = max(0, daily_limit - sent_today)
    except Exception:
        state["daily_limit"] = DEFAULT_DAILY_LIMIT
        state["sent_today"] = 0
        state["remaining_today"] = DEFAULT_DAILY_LIMIT

    return state

_OFFICIAL_BOT_CHANNELS = frozenset({"maxbot", "telegram_bot", "vk_bot"})

_ACCOUNT_RESTRICTION_MARKERS = (
    "error.user.blocked.send",
    "user is restricted",
    "возможности профиля ограничены",
    "начать диалог не получится",
    "peerflood",
    "peer_flood",
    "floodwait",
    "account restricted",
)


def _is_account_restriction_error(err_text: str) -> bool:
    """Возвращает True, если ошибка указывает на антиспам-ограничение аккаунта отправителя."""
    low = (err_text or "").lower()
    return any(marker in low for marker in _ACCOUNT_RESTRICTION_MARKERS)


def _compute_campaign_delay(primary_channel: str, delay_sec: float, is_test: bool) -> float:
    """Вычисляет безопасную задержку между отправками рассылки с учётом антиспам-лимитов канала."""
    if is_test:
        return max(0.01, float(delay_sec or 60.0))
    if primary_channel in _OFFICIAL_BOT_CHANNELS:
        base_delay = max(5.0, float(delay_sec or 10.0))
        return base_delay + random.uniform(2.0, 18.0)
    # Для личных аккаунтов (MAX Personal, WhatsApp и др.) — 3–4 минуты со случайным джиттером
    base_delay = max(180.0, float(delay_sec or 180.0))
    return base_delay + random.uniform(15.0, 60.0)


def _compute_max_check_delay(delay_sec: float, is_test: bool) -> float:
    """Пауза (15–30 сек) между проверками контактов в MAX, чтобы не спамить резолв-запросами."""
    if is_test:
        return max(0.01, min(float(delay_sec or 0.01), 0.05))
    return random.uniform(15.0, 30.0)


def is_out_of_town(row_text: str) -> bool:
    if not row_text:
        return False
    return "иногород" in row_text.lower()

def parse_balance(balance_str: str) -> tuple:
    if not balance_str:
        return None, 0.0, ""
    balance_str_clean = balance_str.replace('\xa0', ' ').strip()
    balance_type = None
    if "депозит" in balance_str_clean.lower():
        balance_type = "Депозит"
    elif "бонус" in balance_str_clean.lower():
        balance_type = "Бонусы"
    if not balance_type:
        return None, 0.0, ""
    match = re.search(r'([\d\s]+,\d{2}|[\d\s]+)\s*р\.', balance_str_clean)
    if match:
        amount_str = match.group(1).replace(' ', '').replace(',', '.')
        try:
            amount = float(amount_str)
            return balance_type, amount, balance_str_clean
        except ValueError:
            pass
    return balance_type, 0.0, balance_str_clean

def _enrich_clients_from_csv(target_biz: str, clients_by_phone: dict, prev_service: str):
    possible_paths = [
        os.path.join("database", target_biz, "clients.csv"),
        os.path.join("database", target_biz, "cleaned_clients_july.csv"),
        os.path.join("database", target_biz, "Клиенты.xls"),
    ]
    csv_path = None
    for p in possible_paths:
        if os.path.exists(p):
            csv_path = p
            break

    if not csv_path:
        biz_dir = os.path.join("database", target_biz)
        if os.path.exists(biz_dir):
            for fname in os.listdir(biz_dir):
                if fname.lower().endswith((".csv", ".xls", ".xlsx")):
                    csv_path = os.path.join(biz_dir, fname)
                    break

    if not csv_path or not os.path.exists(csv_path):
        return

    try:
        raw_lines = None
        try:
            with open(csv_path, mode="r", encoding="utf-8-sig") as f:
                raw_lines = f.read()
        except UnicodeDecodeError:
            with open(csv_path, mode="r", encoding="cp1251") as f:
                raw_lines = f.read()

        import io
        f = io.StringIO(raw_lines)
        delimiter = ";" if ";" in raw_lines[:100] else ","
        reader = csv.DictReader(f, delimiter=delimiter)
        for row in reader:
            clean_row = {k.lstrip('\ufeff').replace('"', '').strip(): v.replace('"', '').strip() for k, v in row.items() if k}
            fio = clean_row.get("ФИО", "") or clean_row.get("Имя", "")
            if not fio:
                continue
            if fio.endswith(" уч"):
                fio = fio[:-3]
            phone = clean_row.get("Телефон", "").strip()
            balance = clean_row.get("Баланс в Клатч", "").strip() or clean_row.get("Баланс", "").strip()
            message_text = clean_row.get("Текст Сообщения", "").strip()
            norm_p = normalize_phone(phone) or phone
            if not norm_p:
                continue

            if norm_p in clients_by_phone:
                if message_text:
                    clients_by_phone[norm_p]["message"] = message_text
                if balance and clients_by_phone[norm_p]["balance"] in ("Депозит: 0,00 р.", "0.00", "", None):
                    clients_by_phone[norm_p]["balance"] = balance
                if not clients_by_phone[norm_p].get("first_name"):
                    clients_by_phone[norm_p]["first_name"] = extract_first_name(fio)
            else:
                clients_by_phone[norm_p] = {
                    "name": fio.strip(),
                    "first_name": extract_first_name(fio),
                    "phone": phone,
                    "balance": balance if balance else "Депозит: 0,00 р.",
                    "previous_service": prev_service,
                    "status": "Спит",
                    "message": message_text
                }
    except Exception as e:
        logger.error(f"Error parsing client CSV {csv_path}: {e}")


STOP_KEYWORDS = ("нет рассыл", "без рассыл", "отказ от рассыл", "стоп")

_OPT_OUT_EXACT = {
    "стоп", "stop", "отписка", "отписаться", "отпишите", "отпишите меня",
    "не пишите", "не пишите мне", "не пиши", "удалите номер",
    "хватит писать", "без рассылок", "отказ от рассылки",
}
_OPT_OUT_PATTERN = re.compile(
    r"^(?:стоп|stop)\s*(?:[!.,:;—-]*\s*(?:рассылк\w*|спам\w*|больше\s+не\s+пиш\w*|не\s+пиш\w*|отпис\w*))?[!.,:;—\s-]*$|"
    r"\b(?:отпишите(?:\s+меня)?|отписаться(?:\s+от\s+рассылк\w*)?|уберите\s+(?:меня\s+)?из\s+рассылк\w*|больше\s+не\s+пишите|не\s+присылайте\s+рассылк\w*)\b|"
    r"^(?:пожалуйста[,\s]+)?не\s+пишите(?:\s+мне)?(?:\s+больше|\s+сюда)?[!.,:;—\s-]*$",
    re.IGNORECASE,
)


def is_opt_out_message(text: str) -> bool:
    """
    Проверяет, является ли входящее сообщение запросом на отписку от рассылок.
    Защищено от ложных срабатываний на рабочие фразы диалога:
    «Стоп, давайте лучше в 15:00», «Стоп! А сколько длится?», «В вотсап не пишите, пишите в ТГ».
    """
    if not text:
        return False
    cleaned = re.sub(r"[«»\"'`]+", "", text).strip().lower()
    cleaned_no_punct = cleaned.rstrip(".!?,:; ")
    if cleaned_no_punct in _OPT_OUT_EXACT:
        return True
    if len(cleaned) <= 80 and _OPT_OUT_PATTERN.search(cleaned):
        return True
    return False


_STOP_NOTE_MARKER_RE = re.compile(
    r"(?:"
    r"\[\s*стоп(?:\s*:[^\]]*)?\]"
    r"|^\s*стоп\s*$"
    r"|\bстоп[- ]?лист\w*\b"
    r"|\b(?:нет|без)\s+рассыл\w*"
    r"|\bотказ\w*\s+от\s+рассыл\w*"
    r"|\bотписал\w*\b|\bотписк\w*\b"
    r"|\bне\s+беспокоит\w*"
    r")",
    re.IGNORECASE,
)


def _has_stop_keyword(text: str) -> bool:
    """
    Проверяет явную отметку стоп-листа в заметках/карточке клиента.
    Не срабатывает ложно на фамилии («Листопадова», «Чистопольская»), подологию («обработка стоп»),
    протоколы («отказ от кислот») или пометки («не звонить, писать в WhatsApp»).
    """
    if not text:
        return False
    return bool(_STOP_NOTE_MARKER_RE.search(str(text)))


def is_client_opted_out(
    client: dict = None,
    store=None,
    phone: str = "",
    session_state: dict = None,
) -> bool:
    """Проверяет, находится ли клиент в стоп-листе (по заметкам, имени или состоянию любой сессии)."""
    if session_state and (session_state.get("unsubscribed") or session_state.get("stop_list")):
        return True
    if client and (_has_stop_keyword(client.get("name")) or _has_stop_keyword(client.get("notes"))):
        return True
    if store is not None and phone:
        try:
            db_client = store.get_client_by_phone(phone)
            if db_client and (_has_stop_keyword(db_client.get("name")) or _has_stop_keyword(db_client.get("notes"))):
                return True
        except Exception as e:
            logger.error(f"Error checking opt-out status for {phone}: {e}")
        try:
            from services.reactivation_service import find_matching_sessions

            norm_p = normalize_phone(phone) or str(phone)
            matching_sids = find_matching_sessions(norm_p, normalized_phone=norm_p, target_store=store) or []
            for sid in matching_sids:
                st = store.get_session_state(sid) or {}
                if st.get("unsubscribed") or st.get("stop_list"):
                    return True
        except Exception as e_sess:
            logger.debug(f"[OptOut] Cross-channel opt-out check skipped for {phone}: {e_sess}")
    return False


def mark_client_opted_out(
    store,
    phone: str = "",
    session_id: str = "",
    reason: str = "стоп",
) -> bool:
    """Помечает клиента в стоп-листе: добавляет [стоп] в notes карточки и ставит unsubscribed + ai_paused во всех сессиях."""
    updated = False
    if store is None:
        return False

    if phone:
        try:
            db_client = store.get_client_by_phone(phone)
            if db_client:
                existing_notes = (db_client.get("notes") or "").strip()
                if not _has_stop_keyword(existing_notes):
                    tag = f"[стоп: {reason}]" if reason and reason != "стоп" else "[стоп]"
                    new_notes = f"{existing_notes} {tag}".strip() if existing_notes else tag
                    store.update_client(db_client["id"], notes=new_notes)
                updated = True
        except Exception as e:
            logger.error(f"Error marking client {phone} as opted out in DB: {e}")

    if session_id:
        try:
            state = store.get_session_state(session_id) or {}
            state["unsubscribed"] = True
            state["ai_paused"] = True
            state["opt_out_reason"] = reason
            store.save_session_state(session_id, state)
            updated = True
        except Exception as e:
            logger.error(f"Error marking session {session_id} as opted out: {e}")

    if phone:
        try:
            from services.channel_pause_service import _collect_matching_sessions

            matching_sids = _collect_matching_sessions(store, session_id or "", target_id=phone)
            for alt_sid in matching_sids:
                if not alt_sid or alt_sid == session_id:
                    continue
                alt_state = store.get_session_state(alt_sid) or {}
                alt_state["unsubscribed"] = True
                alt_state["ai_paused"] = True
                alt_state["opt_out_reason"] = reason
                store.save_session_state(alt_sid, alt_state)
                updated = True
        except Exception as e_sync:
            logger.debug(f"[OptOut] Cross-channel opt-out propagation skipped for {phone}: {e_sync}")

    return updated


CAMPAIGN_EXCLUDED_PHONES = {
    "79997776655", "79998880011", "79051239988",
    "79001312983", "79001312984", "79001312985",
    "79001312998", "79001312999", "79001329491",
}


def _filter_campaign_clients(clients_by_phone: dict, business_type: str = "gladkaya") -> list:
    from core.tenant import is_strictly_isolated_tenant
    is_test_tenant = is_strictly_isolated_tenant(business_type)
    filtered_clients = []
    for c in clients_by_phone.values():
        name_lower = (c.get("name") or "").lower().strip()
        norm_p = normalize_phone(c.get("phone", ""))
        if not is_test_tenant:
            if any(kw in name_lower for kw in ("тестовый", "рескедьюл", "лид со звонка")) or name_lower in ("тест", "test"):
                continue
        if is_client_opted_out(client=c):
            continue
        if not norm_p or not is_valid_phone(norm_p, allow_dummy=False) or norm_p in CAMPAIGN_EXCLUDED_PHONES:
            continue
        filtered_clients.append(c)
    return filtered_clients


def load_salon_clients(business_type: str = "gladkaya") -> list:
    """Загружает список клиентов из SQLite БД CRM и объединяет с данными таблиц в database/<business_type>/."""
    from core.tenant import resolve_business_type
    target_biz = resolve_business_type(business_type=business_type)

    prev_service = "Косметология / Уход за кожей"
    try:
        from core.tenant import get_tenant_config
        cfg = get_tenant_config(target_biz)
        if cfg and (cfg.get("subtitle") or cfg.get("display_name")):
            prev_service = cfg.get("subtitle") or cfg.get("display_name")
    except Exception:
        pass

    clients_by_phone = {}
    try:
        from database import get_store
        biz_store = get_store(target_biz)
        db_clients = biz_store.get_all_clients()
        for c in db_clients:
            fio = (c.get("name") or "").strip()
            if not fio:
                continue
            if fio.endswith(" уч"):
                fio = fio[:-3]
            phone = str(c.get("phone") or "").strip()
            norm_p = normalize_phone(phone) or phone
            if not norm_p:
                continue
            notes_str = str(c.get("notes") or "").strip()
            clients_by_phone[norm_p] = {
                "name": fio.strip(),
                "first_name": extract_first_name(fio),
                "phone": phone,
                "balance": c.get("balance") or "Депозит: 0,00 р.",
                "previous_service": prev_service,
                "notes": notes_str,
                "status": "Спит",
                "message": ""
            }
    except Exception as e:
        logger.error(f"Error loading clients from DB for '{target_biz}': {e}")

    _enrich_clients_from_csv(target_biz, clients_by_phone, prev_service)
    return _filter_campaign_clients(clients_by_phone, business_type=target_biz)

def generate_personal_message(
    fio: str,
    balance_str: str,
    prompt: str = "",
    client: dict = None,
    business_type: str = "gladkaya",
    raw_mode: bool = False,
    include_footer: bool = True,
    include_name: bool = True
) -> str:
    from api.admin import generate_personalized_message_salon
    c_dict = client.copy() if client else {}
    if fio:
        c_dict["name"] = fio
    if balance_str:
        c_dict["balance"] = balance_str
    return generate_personalized_message_salon(
        c_dict,
        prompt,
        business_type=business_type,
        raw_mode=raw_mode,
        include_footer=include_footer,
        include_name=include_name
    )

def is_client_in_database(phone: str, business_type: str = None) -> bool:
    if not phone:
        return False
    normalized_phone = normalize_phone(phone)
    
    # Определяем, какие клиентские папки проверять
    if business_type:
        businesses = [business_type]
    else:
        db_dir = "database"
        if os.path.exists(db_dir):
            businesses = [d for d in os.listdir(db_dir) if os.path.isdir(os.path.join(db_dir, d))]
        else:
            from core.tenant import get_all_tenants
            businesses = list(get_all_tenants().keys())

    for b in businesses:
        clients = load_salon_clients(business_type=b)
        for client in clients:
            client_phone = client.get("phone", "").strip()
            if normalize_phone(client_phone) == normalized_phone:
                return True
    return False

def resolve_campaign_channel(business_type: str = "gladkaya", requested_channel: Optional[str] = None) -> str:
    """
    Определяет целевой мессенджер для рассылки с учетом фактического подключения в личном кабинете:
    Если подключен Макс -> в Макс. Если подключен WhatsApp -> в WhatsApp.
    """
    from core.tenant import get_tenant_primary_channel, is_tenant_whatsapp_enabled, resolve_business_type
    business_type = resolve_business_type(business_type=business_type)

    req_clean = (requested_channel or "").strip().lower()
    if req_clean in ("max", "max_personal"):
        req_clean = "max_personal"

    base_channel = req_clean if req_clean in ("max_personal", "maxbot", "whatsapp") else get_tenant_primary_channel(business_type)

    max_connected = False
    try:
        from services.max_personal_service import get_max_bridge_status
        max_st = get_max_bridge_status(business_type)
        max_connected = bool(max_st.get("authenticated") or str(max_st.get("status", "")).upper() in ("READY", "CONNECTED", "AUTHENTICATED"))
    except Exception:
        pass

    wa_connected = False
    try:
        from services.whatsapp_service import get_whatsapp_bridge_status
        wa_st = get_whatsapp_bridge_status(business_type)
        wa_connected = bool(wa_st.get("authenticated") or str(wa_st.get("status", "")).upper() in ("READY", "CONNECTED", "AUTHENTICATED"))
    except Exception:
        pass

    # Если в личном кабинете подключен конкретный мессенджер:
    if max_connected and not wa_connected:
        return "max_personal"
    if wa_connected and not max_connected:
        return "whatsapp"

    return base_channel


def _has_client_replied_since_broadcast(target_store, session_id: str, state: dict) -> bool:
    """Проверяет, отвечал ли клиент после точки отсчёта последней рассылки."""
    try:
        msgs = target_store.get_session_messages(session_id) or []
    except Exception:
        return False
    reset_idx = int((state or {}).get("broadcast_reset_index") or 0)
    tail = msgs[reset_idx:] if 0 < reset_idx < len(msgs) else msgs
    return any(isinstance(m, dict) and m.get("role") == "user" for m in tail)


def _run_campaign_thread(
    prompt: str,
    delay_sec: float,
    limit: int,
    target_phones: list = None,
    business_type: str = "gladkaya",
    raw_mode: bool = False,
    include_footer: bool = True,
    include_name: bool = True,
    channel: Optional[str] = None,
    skill_id: Optional[str] = None,
    stage: int = 1,
    only_unanswered: bool = False,
    min_hours_since_stage1: float = 0.0,
    cooldown_days: Optional[int] = None,
    enforce_send_window: Optional[bool] = None,
):
    from services.whatsapp_service import send_whatsapp_message
    from services.max_personal_service import check_max_personal_phone, send_max_personal_message
    from services.maxbot_service import send_maxbot_message
    from core.tenant import resolve_business_type
    from database import get_store

    business_type = resolve_business_type(business_type=business_type)
    primary_channel = resolve_campaign_channel(business_type=business_type, requested_channel=channel)
    effective_include_footer = False if primary_channel == "max_personal" else bool(include_footer)
    target_store = get_store(business_type)

    should_enforce_window = (not _is_test_env()) if enforce_send_window is None else bool(enforce_send_window)
    if should_enforce_window and not is_within_campaign_send_window():
        logger.warning(f"[Anti-Ban] Рассылка {business_type} отклонена: вне окна отправки (будни 11:30–18:30 МСК).")
        with _campaign_lock:
            t_state = _get_campaign_state_for_tenant(business_type)
            t_state["is_running"] = False
            t_state["logs"].append("⏰ Рассылка отложена: разрешённое окно отправки — будние дни с 11:30 до 18:30 МСК.")
            t_state["last_updated"] = time.time()
            if business_type == "gladkaya":
                _campaign_state.update(t_state)
        return

    effective_cooldown_days = (
        get_tenant_campaign_cooldown_days(target_store, business_type)
        if cooldown_days is None
        else max(0, int(cooldown_days))
    )
    clients = load_salon_clients(business_type=business_type)
    if target_phones:
        target_norm = set(normalize_phone(p) for p in target_phones if p)
        clients = [c for c in clients if normalize_phone(c.get("phone", "")) in target_norm]

    # Лимит рассылки
    if limit and limit > 0:
        clients = clients[:limit]

    # Защита от банов Meta (WhatsApp Anti-Abuse): проверка суточного лимита
    daily_limit = get_tenant_daily_limit(target_store, business_type)
    sent_today = get_daily_campaign_sent(target_store)
    remaining_today = max(0, daily_limit - sent_today)

    if remaining_today <= 0:
        logger.warning(f"[Anti-Ban] Суточный лимит {business_type} исчерпан: {sent_today}/{daily_limit}")
        with _campaign_lock:
            t_state = _get_campaign_state_for_tenant(business_type)
            t_state["is_running"] = False
            t_state["logs"].append(f"⚠️ Суточный лимит антиспама ({daily_limit} сообщений/сутки) уже исчерпан сегодня. Рассылка остановлена для безопасности номера.")
            t_state["last_updated"] = time.time()
            if business_type == "gladkaya":
                _campaign_state.update(t_state)
        return

    # Защита от банов: обрезаем список контактов по оставшемуся суточному лимиту
    if len(clients) > remaining_today:
        logger.warning(f"[Anti-Ban] Обрезка рассылки {business_type}: запрошено {len(clients)}, разрешено сегодня {remaining_today}/{daily_limit}")
        clients = clients[:remaining_today]

    channel_label = (
        "личный MAX" if primary_channel == "max_personal"
        else ("MAX-бот" if primary_channel == "maxbot" else "WhatsApp")
    )
    with _campaign_lock:
        t_state = _get_campaign_state_for_tenant(business_type)
        t_state["is_running"] = True
        t_state["total"] = len(clients)
        t_state["processed"] = 0
        t_state["sent"] = 0
        t_state["failed"] = 0
        t_state["logs"] = [f"Запуск безопасной рассылки ({channel_label}) по {len(clients)} контактам (доступно сегодня: {remaining_today}/{daily_limit}, задержка {delay_sec}с)..."]
        t_state["last_updated"] = time.time()
        if business_type == "gladkaya":
            _campaign_state.update(t_state)

    user_prompt_clean = (prompt or "").strip()

    for idx, client in enumerate(clients, start=1):
        phone = client.get("phone", "").strip()
        name = client.get("name", "Клиент")
        norm_phone = normalize_phone(phone)
        if not norm_phone:
            continue

        if primary_channel == "max_personal":
            chat_id = norm_phone
            session_id = f"max_personal_{norm_phone}"
        elif primary_channel == "maxbot":
            chat_id = norm_phone
            session_id = f"maxbot_{norm_phone}"
        else:
            chat_id = f"{norm_phone}@c.us"
            session_id = f"whatsapp_{chat_id}"

        # Получаем состояние сессии
        try:
            state = target_store.get_session_state(session_id)
        except Exception:
            state = {}

        if state.get("ai_paused") or is_client_opted_out(client=client, store=target_store, phone=norm_phone, session_state=state):
            skip_entry = f"[{idx}/{len(clients)}] Пропуск {name} (+{norm_phone}): на паузе или в стоп-листе."
            logger.info(skip_entry)
            with _campaign_lock:
                t_state = _get_campaign_state_for_tenant(business_type)
                t_state["logs"].append(skip_entry)
                t_state["processed"] = idx
                t_state["last_updated"] = time.time()
                if business_type == "gladkaya":
                    _campaign_state.update(t_state)
            continue

        if not only_unanswered and effective_cooldown_days > 0:
            last_send_ts = float(state.get("last_campaign_send") or 0.0)
            try:
                from services.channel_pause_service import _collect_matching_sessions

                for alt_sid in _collect_matching_sessions(target_store, session_id, target_id=norm_phone):
                    if alt_sid == session_id:
                        continue
                    alt_st = target_store.get_session_state(alt_sid) or {}
                    alt_ts = float(alt_st.get("last_campaign_send") or 0.0)
                    if alt_ts > last_send_ts:
                        last_send_ts = alt_ts
            except Exception as e_cd:
                logger.debug(f"[Campaign] Cross-channel cooldown check skipped for {norm_phone}: {e_cd}")
            if last_send_ts > 0:
                elapsed_days = (time.time() - last_send_ts) / 86400.0
                if elapsed_days < effective_cooldown_days:
                    skip_entry = (
                        f"[{idx}/{len(clients)}] Пропуск {name} (+{norm_phone}): "
                        f"недавно уже отправляли ({elapsed_days:.1f} дн. < {effective_cooldown_days} дн. кулдауна)."
                    )
                    logger.info(skip_entry)
                    with _campaign_lock:
                        t_state = _get_campaign_state_for_tenant(business_type)
                        t_state["logs"].append(skip_entry)
                        t_state["processed"] = idx
                        t_state["last_updated"] = time.time()
                        if business_type == "gladkaya":
                            _campaign_state.update(t_state)
                    continue

        if only_unanswered:
            if _has_client_replied_since_broadcast(target_store, session_id, state):
                skip_entry = f"[{idx}/{len(clients)}] Пропуск {name} (+{norm_phone}): клиент уже ответил на Этап 1."
                logger.info(skip_entry)
                with _campaign_lock:
                    t_state = _get_campaign_state_for_tenant(business_type)
                    t_state["logs"].append(skip_entry)
                    t_state["processed"] = idx
                    t_state["last_updated"] = time.time()
                    if business_type == "gladkaya":
                        _campaign_state.update(t_state)
                continue
            if min_hours_since_stage1 > 0 and state.get("last_campaign_send"):
                elapsed_hours = (time.time() - float(state["last_campaign_send"])) / 3600.0
                if elapsed_hours < min_hours_since_stage1:
                    skip_entry = (
                        f"[{idx}/{len(clients)}] Пропуск {name} (+{norm_phone}): "
                        f"прошло {elapsed_hours:.1f}ч < {min_hours_since_stage1:.1f}ч после Этапа 1."
                    )
                    logger.info(skip_entry)
                    with _campaign_lock:
                        t_state = _get_campaign_state_for_tenant(business_type)
                        t_state["logs"].append(skip_entry)
                        t_state["processed"] = idx
                        t_state["last_updated"] = time.time()
                        if business_type == "gladkaya":
                            _campaign_state.update(t_state)
                    continue

        # Если задан текст/промпт в рассылке — форматируем персонально для клиента на его основе
        if user_prompt_clean:
            message = generate_personal_message(
                name,
                client.get("balance", ""),
                prompt=user_prompt_clean,
                client=client,
                business_type=business_type,
                raw_mode=raw_mode,
                include_footer=effective_include_footer,
                include_name=include_name
            )
        else:
            message = state.get("reactivation_message", "")
            if not message:
                message = generate_personal_message(
                    name,
                    client.get("balance", ""),
                    prompt="",
                    client=client,
                    business_type=business_type,
                    raw_mode=raw_mode,
                    include_footer=effective_include_footer,
                    include_name=include_name
                )

        log_entry = f"[{idx}/{len(clients)}] Отправка ({channel_label}) для {name} (+{norm_phone})..."
        logger.info(log_entry)

        with _campaign_lock:
            t_state = _get_campaign_state_for_tenant(business_type)
            t_state["logs"].append(log_entry)
            if business_type == "gladkaya":
                _campaign_state.update(t_state)

        did_check_only = False
        try:
            if primary_channel == "max_personal":
                cached_max_chat = str(state.get("max_chat_id") or "")
                check_res = check_max_personal_phone(
                    norm_phone,
                    chat_id=cached_max_chat,
                    business_type=business_type,
                )
                if isinstance(check_res, dict) and check_res.get("status") == "error":
                    err_text = str(check_res.get("error") or "Ошибка проверки номера в MAX")
                    if not _is_account_restriction_error(err_text):
                        did_check_only = True
                    raise RuntimeError(err_text)
                if isinstance(check_res, dict) and check_res.get("exists") is False:
                    did_check_only = True
                    raise RuntimeError(f"Номер +{norm_phone} не зарегистрирован в MAX")

                resolved_chat_id = check_res.get("chatId") if isinstance(check_res, dict) else None
                target_max_chat = str(resolved_chat_id or cached_max_chat or norm_phone)
                res = send_max_personal_message(target_max_chat, message, phone=norm_phone, business_type=business_type)
                if isinstance(res, dict) and res.get("status") == "error":
                    raise RuntimeError(str(res.get("error") or "Пользователь не найден в личном MAX"))
                if isinstance(res, dict) and res.get("chatId"):
                    state["max_chat_id"] = str(res["chatId"])
                    state["chat_id"] = str(res["chatId"])
            elif primary_channel == "maxbot":
                target_maxbot_chat = str(state.get("maxbot_chat_id") or state.get("chat_id") or norm_phone)
                res = send_maxbot_message(target_maxbot_chat, message, business_type=business_type)
                if isinstance(res, dict) and res.get("status") == "error":
                    raise RuntimeError(res.get("error") or "Ошибка отправки в MAX-бот")
            else:
                res = send_whatsapp_message(chat_id, message, business_type=business_type)
                if isinstance(res, dict) and res.get("status") == "error":
                    raise RuntimeError(res.get("error") or "Ошибка отправки в WhatsApp")
            
            # Обновляем сессию клиента и сбрасываем устаревшие черновики прошлых записей
            for stale_key in ("checked_date", "checked_time", "booking_time", "crm_order_id", "last_notified_service"):
                state.pop(stale_key, None)
            state["session_active"] = True
            state["ai_paused"] = False # Бот ответит если клиент напишет
            state["is_reactivation_target"] = True
            state["last_campaign_send"] = time.time()
            state["campaign_stage"] = int(stage or 1)
            if int(stage or 1) == 1:
                state["campaign_stage_1_at"] = state["last_campaign_send"]
            if skill_id:
                from services.reactivation.skills import normalize_skill_id
                state["active_skill"] = normalize_skill_id(skill_id)
            state["reactivation_message"] = message
            state["real_phone"] = norm_phone
            state["phone"] = norm_phone
            state["client_phone"] = norm_phone
            if name and str(name).strip().lower() not in ("клиент", "оператор", "администратор"):
                state["client_name"] = name
            # Сохраняем исходящее сообщение в историю и фиксируем точку отсчёта новой рассылки для LLM
            msgs = target_store.get_session_messages(session_id)
            state["broadcast_reset_index"] = len(msgs)
            target_store.save_session_state(session_id, state)
            msgs.append({"role": "assistant", "text": message})
            target_store.save_session_messages(session_id, msgs)

            # Синхронно снимаем паузу со всех связанных сессий клиента (WhatsApp, MAX и т.д.),
            # чтобы рассылка гарантированно оставляла ИИ в активном режиме диалога.
            try:
                from services.channel_pause_service import _collect_matching_sessions
                matching_sids = _collect_matching_sessions(target_store, session_id, target_id=norm_phone)
                for alt_sid in matching_sids:
                    if alt_sid != session_id:
                        alt_st = target_store.get_session_state(alt_sid) or {}
                        if alt_st.get("unsubscribed") or alt_st.get("stop_list"):
                            continue
                        alt_changed = False
                        if not alt_st.get("is_reactivation_target"):
                            alt_st["is_reactivation_target"] = True
                            alt_changed = True
                        if alt_st.get("ai_paused"):
                            alt_st["ai_paused"] = False
                            alt_st["session_active"] = True
                            alt_changed = True
                        if alt_changed:
                            target_store.save_session_state(alt_sid, alt_st)
            except Exception as e_unpause:
                logger.debug(f"[Campaign] Could not sync unpause to matching sessions: {e_unpause}")

            increment_daily_campaign_sent(target_store)
            with _campaign_lock:
                t_state = _get_campaign_state_for_tenant(business_type)
                t_state["sent"] += 1
                t_state["logs"].append(f"Успешно отправлено +{norm_phone}!")
                if business_type == "gladkaya":
                    _campaign_state.update(t_state)

        except Exception as e:
            err_str = str(e)
            logger.error(f"Ошибка отправки рассылки клиенту {name} (+{norm_phone}): {err_str}")
            is_restricted = _is_account_restriction_error(err_str)
            with _campaign_lock:
                t_state = _get_campaign_state_for_tenant(business_type)
                t_state["failed"] += 1
                t_state["logs"].append(f"Ошибка +{norm_phone}: {err_str}")
                if is_restricted:
                    t_state["logs"].append(
                        "⛔ Рассылка остановлена: ограничение аккаунта со стороны мессенджера (антиспам)."
                    )
                if business_type == "gladkaya":
                    _campaign_state.update(t_state)

            if is_restricted:
                logger.error(
                    f"[Campaign {business_type}] Стоп-кран: антиспам-ограничение канала ({primary_channel}). "
                    "Прерываем рассылку."
                )
                try:
                    from services.telegram_service import broadcast_telegram_alert
                    broadcast_telegram_alert(
                        f"⛔ <b>Рассылка остановлена (антиспам-ограничение)</b>\n"
                        f"Тенант: <code>{business_type}</code>\n"
                        f"Канал: <code>{primary_channel}</code>\n"
                        f"Причина: {err_str[:250]}",
                        business_type=business_type,
                    )
                except Exception as tg_err:
                    logger.warning(f"[Campaign {business_type}] Не удалось отправить TG-алерт о стоп-кране: {tg_err}")

                if primary_channel == "max_personal":
                    try:
                        from services.maxbot_service import notify_admins_max
                        notify_admins_max(
                            f"⛔ Рассылка остановлена (антиспам-ограничение)\n"
                            f"Тенант: {business_type}\n"
                            f"Канал: {primary_channel}\n"
                            f"Причина: {err_str[:250]}",
                            business_type=business_type,
                        )
                    except Exception as max_err:
                        logger.warning(f"[Campaign {business_type}] Не удалось отправить MAX-алерт о стоп-кране: {max_err}")

                with _campaign_lock:
                    t_state = _get_campaign_state_for_tenant(business_type)
                    t_state["processed"] = idx
                    t_state["last_updated"] = time.time()
                    if business_type == "gladkaya":
                        _campaign_state.update(t_state)
                break

        with _campaign_lock:
            t_state = _get_campaign_state_for_tenant(business_type)
            t_state["processed"] = idx
            t_state["last_updated"] = time.time()
            if business_type == "gladkaya":
                _campaign_state.update(t_state)

        # Задержка с рандомизацией (Human-like cadence для защиты от обнаружения ботов Meta / MAX)
        if idx < len(clients):
            is_test = _is_test_env()
            actual_delay = (
                _compute_max_check_delay(delay_sec, is_test)
                if did_check_only
                else _compute_campaign_delay(primary_channel, delay_sec, is_test)
            )
            time.sleep(actual_delay)

    with _campaign_lock:
        t_state = _get_campaign_state_for_tenant(business_type)
        t_state["is_running"] = False
        t_state["logs"].append(f"Рассылка завершена! Отправлено: {t_state['sent']}, Ошибок: {t_state['failed']}")
        t_state["last_updated"] = time.time()
        if business_type == "gladkaya":
            _campaign_state.update(t_state)

def launch_campaign_async(
    prompt: str = "",
    delay_sec: float = 180.0,
    limit: int = 0,
    target_phones: list = None,
    business_type: str = "gladkaya",
    channel: Optional[str] = None,
    raw_mode: bool = False,
    include_footer: bool = True,
    include_name: bool = True,
    skill_id: Optional[str] = None,
    stage: int = 1,
    only_unanswered: bool = False,
    min_hours_since_stage1: float = 0.0,
    cooldown_days: Optional[int] = None,
    enforce_send_window: Optional[bool] = None,
) -> dict:
    from core.tenant import resolve_business_type
    from database import get_store
    biz = resolve_business_type(business_type=business_type)
    target_store = get_store(biz)

    should_enforce_window = (not _is_test_env()) if enforce_send_window is None else bool(enforce_send_window)
    if should_enforce_window and not is_within_campaign_send_window():
        return {
            "status": "error",
            "message": "Для защиты от спам-фильтров рассылки разрешены только в будние дни с 11:30 до 18:30 МСК."
        }

    daily_limit = get_tenant_daily_limit(target_store, biz)
    sent_today = get_daily_campaign_sent(target_store)
    remaining_today = max(0, daily_limit - sent_today)

    if remaining_today <= 0:
        return {
            "status": "error",
            "message": f"Безопасный суточный лимит ({daily_limit} сообщ./день) для защиты номера от блокировок Meta уже исчерпан сегодня ({sent_today}/{daily_limit}). Отправка возобновится завтра."
        }

    with _campaign_lock:
        t_state = _get_campaign_state_for_tenant(biz)
        if t_state["is_running"]:
            return {"status": "error", "message": f"Рассылка для кабинета '{biz}' уже выполняется!"}
        t_state["is_running"] = True
        t_state["total"] = 0
        t_state["processed"] = 0
        t_state["sent"] = 0
        t_state["failed"] = 0
        t_state["logs"] = [f"Инициализация рассылки для {biz} (доступно сегодня: {remaining_today}/{daily_limit})..."]
        t_state["last_updated"] = time.time()
        if biz == "gladkaya":
            _campaign_state.update(t_state)

    t = threading.Thread(
        target=_run_campaign_thread,
        args=(
            prompt,
            delay_sec,
            limit,
            target_phones,
            biz,
            raw_mode,
            include_footer,
            include_name,
            channel,
            skill_id,
            stage,
            only_unanswered,
            min_hours_since_stage1,
            cooldown_days,
            enforce_send_window,
        ),
        daemon=True
    )
    t.start()
    return {"status": "started", "message": f"Рассылка сообщений успешно запущена в фоновом режиме для {biz} (лимит: {remaining_today} сообщ. сегодня)"}