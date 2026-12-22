# -*- coding: utf-8 -*-
"""Матчинг сессий клиентов (WhatsApp / MAX Personal / MAX Bot / Telegram) и расчёт статусов."""

import logging
import re
from datetime import datetime
from typing import List, Optional, Set, Tuple

from core.phone_utils import normalize_phone

logger = logging.getLogger("ai_admin")

DEFAULT_RETENTION_DAYS = 45
DEFAULT_ACTIVE_WINDOW_DAYS = 30


_DIGITS_SEQ_RE = re.compile(r"\d{7,}")


def build_session_match_index(all_sessions: dict, states_cache: dict = None) -> dict:
    """
    Предварительно индексирует сессии по 10-значным хвостам номеров и предвычисляет
    нормализованные телефоны из состояний, чтобы избежать O(N * M) перебора при построении списков.
    """
    entries = {}
    digit10_buckets = {}
    fallback_sids = []

    for s_id in (all_sessions or {}):
        state = states_cache.get(s_id) if states_cache is not None else None
        st_phones = []
        st_chat = ""
        st_max_chat = ""
        has_short_or_unindexed = False

        if state:
            seen_phones = set()
            for k in ("phone", "client_phone", "real_phone", "sender_phone", "order_phone"):
                val = state.get(k)
                if val:
                    val_str = str(val).strip()
                    if val_str and val_str not in seen_phones:
                        seen_phones.add(val_str)
                        st_phones.append(val_str)
                    norm_val = normalize_phone(val_str)
                    if norm_val and norm_val not in seen_phones:
                        seen_phones.add(norm_val)
                        st_phones.append(norm_val)
            st_chat = str(state.get("chat_id") or "")
            st_max_chat = str(state.get("max_chat_id") or "")

        entries[s_id] = (tuple(st_phones), st_chat, st_max_chat)

        indexed_10 = set()
        for source in (s_id, st_chat, st_max_chat, *st_phones):
            if not source:
                continue
            for seq in _DIGITS_SEQ_RE.findall(source):
                if len(seq) >= 10:
                    indexed_10.add(seq[-10:])
                else:
                    has_short_or_unindexed = True

        for d10 in indexed_10:
            bucket = digit10_buckets.get(d10)
            if bucket is None:
                digit10_buckets[d10] = [s_id]
            else:
                bucket.append(s_id)

        if has_short_or_unindexed or not indexed_10:
            fallback_sids.append(s_id)

    return {
        "entries": entries,
        "digit10_buckets": digit10_buckets,
        "fallback_sids": fallback_sids,
    }


def _match_session_entry(
    s_id: str,
    st_phones: tuple,
    st_chat: str,
    st_max_chat: str,
    phone_str: str,
    norm_phone: str,
    core_digits: str,
    raw_digits: str,
) -> bool:
    if phone_str and (s_id == phone_str or phone_str in s_id):
        return True
    if norm_phone and len(norm_phone) >= 7 and norm_phone in s_id:
        return True
    if core_digits and len(core_digits) >= 7 and core_digits in s_id:
        return True
    if raw_digits and len(raw_digits) >= 7 and raw_digits in s_id:
        return True

    if st_phones or st_chat or st_max_chat:
        if norm_phone and (norm_phone in st_phones or any(norm_phone in p for p in st_phones)):
            return True
        if phone_str and (phone_str in st_phones or phone_str == st_chat or phone_str == st_max_chat):
            return True
        if raw_digits and len(raw_digits) >= 7 and (
            any(raw_digits in p for p in st_phones) or raw_digits in st_chat or raw_digits in st_max_chat
        ):
            return True

    return False


def find_matching_sessions(
    phone: str,
    normalized_phone: str = "",
    all_sessions: dict = None,
    target_store=None,
    states_cache: dict = None,
    session_index: dict = None,
) -> List[str]:
    """Находит все идентификаторы сессий (WhatsApp, MAX Personal, Telegram и др.), принадлежащие клиенту."""
    if not phone and not normalized_phone:
        return []

    if target_store is None:
        from database import store as default_store

        target_store = default_store

    if all_sessions is None:
        try:
            all_sessions = target_store.get_all_sessions()
        except Exception:
            all_sessions = {}

    if states_cache is None:
        try:
            states_cache = target_store.get_all_session_states()
        except Exception:
            states_cache = {}

    phone_str = str(phone).strip() if phone else ""
    norm_phone = normalized_phone or normalize_phone(phone_str)
    core_digits = norm_phone[1:] if norm_phone and len(norm_phone) == 11 else (norm_phone if norm_phone else phone_str)
    raw_digits = re.sub(r"\D", "", phone_str) if phone_str else ""

    if session_index is not None:
        entries = session_index["entries"]
        digit10_buckets = session_index["digit10_buckets"]
        fallback_sids = session_index["fallback_sids"]

        # Если у запроса есть 10-значный ключ, проверяем только соответствующий бакет и короткие/нестандартные сессии
        lookup_10 = ""
        if core_digits and len(core_digits) >= 10 and core_digits.isdigit():
            lookup_10 = core_digits[-10:]
        elif raw_digits and len(raw_digits) >= 10:
            lookup_10 = raw_digits[-10:]

        if lookup_10:
            candidates = list(digit10_buckets.get(lookup_10, ()))
            if fallback_sids:
                candidates.extend(fallback_sids)
        else:
            candidates = list(entries.keys())

        matching = []
        seen = set()
        for s_id in candidates:
            if s_id in seen:
                continue
            st_phones, st_chat, st_max_chat = entries[s_id]
            if _match_session_entry(
                s_id, st_phones, st_chat, st_max_chat, phone_str, norm_phone, core_digits, raw_digits
            ):
                seen.add(s_id)
                matching.append(s_id)
        return matching

    matching = []
    for s_id in all_sessions:
        is_match = False

        if phone_str and (s_id == phone_str or phone_str in s_id):
            is_match = True
        elif norm_phone and len(norm_phone) >= 7 and norm_phone in s_id:
            is_match = True
        elif core_digits and len(core_digits) >= 7 and core_digits in s_id:
            is_match = True
        elif raw_digits and len(raw_digits) >= 7 and raw_digits in s_id:
            is_match = True

        if not is_match:
            try:
                state = states_cache.get(s_id) if states_cache is not None else target_store.get_session_state(s_id)
                if state:
                    st_phones = set()
                    for k in ("phone", "client_phone", "real_phone", "sender_phone", "order_phone"):
                        val = state.get(k)
                        if val:
                            val_str = str(val).strip()
                            st_phones.add(val_str)
                            norm_val = normalize_phone(val_str)
                            if norm_val:
                                st_phones.add(norm_val)
                    st_chat = str(state.get("chat_id") or "")
                    st_max_chat = str(state.get("max_chat_id") or "")
                    if norm_phone and (norm_phone in st_phones or any(norm_phone in p for p in st_phones)):
                        is_match = True
                    elif phone_str and (phone_str in st_phones or phone_str == st_chat or phone_str == st_max_chat):
                        is_match = True
                    elif raw_digits and len(raw_digits) >= 7 and (
                        any(raw_digits in p for p in st_phones) or raw_digits in st_chat or raw_digits in st_max_chat
                    ):
                        is_match = True
            except Exception as e:
                logger.debug(f"[Reactivation] Ошибка матчинга сессии {s_id}: {e}")

        if is_match and s_id not in matching:
            matching.append(s_id)

    return matching


def find_target_session(
    phone: str,
    normalized_phone: str = "",
    all_sessions: dict = None,
    target_store=None,
    states_cache: dict = None,
    prefer_whatsapp: bool = True,
    prefer_channel: str = "whatsapp",
    session_index: dict = None,
    matching_sessions: list = None,
) -> Optional[str]:
    """Находит наиболее приоритетную сессию для общения с клиентом."""
    if target_store is None:
        from database import store as default_store

        target_store = default_store

    if all_sessions is None:
        try:
            all_sessions = target_store.get_all_sessions()
        except Exception:
            all_sessions = {}

    if states_cache is None:
        try:
            states_cache = target_store.get_all_session_states()
        except Exception:
            states_cache = {}

    matching = (
        list(matching_sessions)
        if matching_sessions is not None
        else find_matching_sessions(
            phone,
            normalized_phone,
            all_sessions,
            target_store=target_store,
            states_cache=states_cache,
            session_index=session_index,
        )
    )
    if not matching:
        return None

    norm_phone = normalized_phone or normalize_phone(phone)
    is_max_pref = prefer_channel == "max_personal"
    is_maxbot_pref = prefer_channel == "maxbot"
    if is_max_pref:
        exact_norm_sid = f"max_personal_{norm_phone}" if norm_phone else ""
    elif is_maxbot_pref:
        exact_norm_sid = f"maxbot_{norm_phone}" if norm_phone else ""
    else:
        exact_norm_sid = f"whatsapp_{norm_phone}@c.us" if norm_phone else ""
    phone_str = str(phone) if phone else ""

    def sort_key(s_id):
        msgs = all_sessions.get(s_id, [])
        msg_count = len(msgs) if isinstance(msgs, list) else 0
        has_msgs = 1 if msg_count > 0 else 0
        exact_match = 1 if (s_id == exact_norm_sid or (phone_str and phone_str in s_id)) else 0
        if is_max_pref:
            is_pref_channel = 1 if s_id.startswith("max_personal_") else 0
        elif is_maxbot_pref:
            is_pref_channel = 1 if s_id.startswith("maxbot_") else 0
        else:
            is_pref_channel = 1 if (prefer_whatsapp and s_id.startswith("whatsapp_")) else 0

        st = states_cache.get(s_id, {})
        recency = float(st.get("last_active_time") or st.get("last_campaign_send") or 0.0)
        if recency == 0.0 and st.get("updated_at"):
            try:
                recency = datetime.fromisoformat(str(st["updated_at"]).replace("Z", "")[:19]).timestamp()
            except Exception:
                recency = 0.0

        return (recency, is_pref_channel, has_msgs, exact_match, msg_count)

    matching.sort(key=sort_key, reverse=True)
    return matching[0]


def get_reactivated_phones(target_store, retention_days: int = DEFAULT_RETENTION_DAYS) -> Set[str]:
    """Возвращает множество нормализованных номеров телефонов клиентов с актуальными записями."""
    now_date = datetime.now().date()
    active_phones = set()

    try:
        bookings = target_store.get_all_bookings()
    except Exception as e:
        logger.error(f"Error fetching bookings for reactivated phones: {e}")
        bookings = []

    for b in bookings:
        status = str(b.get("status") or "").lower().strip()
        if status in ("cancelled", "canceled", "отменен", "отмена"):
            continue
        phone = normalize_phone(b.get("client_phone") or "")
        if not phone:
            continue

        b_date_str = str(b.get("booking_date") or "").strip()
        is_active = False
        if b_date_str:
            try:
                b_date = datetime.strptime(b_date_str[:10], "%Y-%m-%d").date()
                if b_date >= now_date or (now_date - b_date).days <= retention_days:
                    is_active = True
            except Exception:
                is_active = True
        else:
            created_str = str(b.get("created_at") or "").strip()
            if created_str:
                try:
                    c_date = datetime.strptime(created_str[:10], "%Y-%m-%d").date()
                    if (now_date - c_date).days <= retention_days:
                        is_active = True
                except Exception:
                    is_active = True
            else:
                is_active = True

        if is_active:
            active_phones.add(phone)

    try:
        orders = target_store.get_all_orders()
    except Exception as e:
        logger.error(f"Error fetching orders for reactivated phones: {e}")
        orders = []

    for o in orders:
        status = str(o.get("status") or "").lower().strip()
        if status in ("cancelled", "canceled", "отменен", "отмена"):
            continue
        phone = normalize_phone(o.get("phone") or "")
        if not phone or phone in active_phones:
            continue

        created_str = str(o.get("created_at") or "").strip()
        is_active = False
        if created_str:
            try:
                c_date = datetime.strptime(created_str[:10], "%Y-%m-%d").date()
                if (now_date - c_date).days <= retention_days:
                    is_active = True
            except Exception:
                is_active = True
        else:
            is_active = True

        if is_active:
            active_phones.add(phone)

    return active_phones


def determine_client_status(
    phone: str,
    normalized_phone: str,
    reactivated_phones: set,
    all_sessions: dict,
    target_store=None,
    states_cache: dict = None,
    active_window_days: int = DEFAULT_ACTIVE_WINDOW_DAYS,
    business_type: str = "gladkaya",
    prefer_channel: str = None,
    session_index: dict = None,
    matching_sessions: list = None,
) -> str:
    """Вычисляет статус клиента: paused / reactivated / active / sleeping."""
    if target_store is None:
        from database import store as default_store

        target_store = default_store

    if not prefer_channel:
        try:
            from core.tenant import get_tenant_primary_channel

            prefer_channel = get_tenant_primary_channel(business_type)
        except Exception:
            prefer_channel = "whatsapp"

    norm_phone = normalized_phone or normalize_phone(phone)
    if matching_sessions is None:
        matching_sessions = find_matching_sessions(
            phone,
            norm_phone,
            all_sessions,
            target_store=target_store,
            states_cache=states_cache,
            session_index=session_index,
        )
    target_session = find_target_session(
        phone,
        norm_phone,
        all_sessions,
        target_store=target_store,
        states_cache=states_cache,
        prefer_channel=prefer_channel,
        session_index=session_index,
        matching_sessions=matching_sessions,
    )

    if target_session:
        target_state = (
            states_cache.get(target_session) if states_cache is not None else target_store.get_session_state(target_session)
        )
        if target_state and target_state.get("ai_paused") is False and target_state.get("last_campaign_send"):
            pass
        elif target_state and target_state.get("ai_paused"):
            return "paused"
        else:
            for s_id in matching_sessions:
                state = states_cache.get(s_id) if states_cache is not None else target_store.get_session_state(s_id)
                if state and state.get("ai_paused"):
                    return "paused"
    else:
        for s_id in matching_sessions:
            state = states_cache.get(s_id) if states_cache is not None else target_store.get_session_state(s_id)
            if state and state.get("ai_paused"):
                return "paused"

    if norm_phone and norm_phone in reactivated_phones:
        return "reactivated"

    if not matching_sessions:
        return "sleeping"

    target_session = find_target_session(
        phone,
        norm_phone,
        all_sessions,
        target_store=target_store,
        states_cache=states_cache,
        session_index=session_index,
        matching_sessions=matching_sessions,
    )
    if target_session:
        state = states_cache.get(target_session) if states_cache is not None else target_store.get_session_state(target_session)
        msgs = all_sessions.get(target_session) if all_sessions else None
        messages = msgs if msgs is not None else target_store.get_session_messages(target_session)
        if len(messages) > 0 or (state and "ai_paused" in state):
            last_act = (state.get("last_campaign_send") or state.get("updated_at")) if state else None
            if last_act:
                try:
                    if isinstance(last_act, (int, float)):
                        act_dt = datetime.fromtimestamp(last_act).date()
                    else:
                        act_dt = datetime.fromisoformat(str(last_act).replace("Z", "")[:19]).date()
                    if (datetime.now().date() - act_dt).days > active_window_days:
                        return "sleeping"
                except Exception as e:
                    logger.debug(f"[Reactivation] Ошибка парсинга даты активности {last_act}: {e}")
            return "active"

    return "sleeping"


def get_normalized_session(phone_str: str, channel: str = "whatsapp") -> Tuple[str, str, str]:
    """Возвращает чистый номер, chat_id и session_id для канала ('whatsapp', 'max_personal' или 'maxbot')."""
    norm = normalize_phone(phone_str)
    raw = str(phone_str or "").replace("@c.us", "").strip()
    digits = re.sub(r"\D", "", raw)
    clean = norm if norm else (digits if digits else raw)
    if channel == "max_personal":
        return clean, clean, f"max_personal_{clean}"
    if channel == "maxbot":
        return clean, clean, f"maxbot_{clean}"
    chat_id = f"{clean}@c.us"
    return clean, chat_id, f"whatsapp_{chat_id}"


def get_primary_notify_info(
    matching_sessions: list,
    target_session: str,
    phone: str,
    target_store=None,
    default_business_type: str = "gladkaya",
) -> Tuple[str, str, str, str]:
    """Формирует данные для отправки уведомления в Telegram (тип бизнеса, callback, контакты, имя)."""
    from services.order_service import format_display_phone, resolve_real_phone

    if target_store is None:
        from database import store as default_store

        target_store = default_store

    primary_sid = target_session
    for s in matching_sessions:
        if "@c.us" in s or s.startswith("tg_") or s.startswith("maxbot_") or s.startswith("max_personal_"):
            primary_sid = s
            break

    state = target_store.get_session_state(primary_sid) if primary_sid else {}
    client_name = state.get("client_name") or state.get("name") or "Клиент"

    if primary_sid and primary_sid.startswith("tg_"):
        parts = primary_sid.split("_", 2)
        b_type = parts[1] if len(parts) > 2 else default_business_type
        tg_chat = parts[2] if len(parts) > 2 else primary_sid.replace("tg_", "")
        cb_data = f"unpause_tg_{tg_chat}"
        disp_id = f"Telegram ID: {tg_chat}"
    elif primary_sid and primary_sid.startswith("max_personal_"):
        max_target = primary_sid.replace("max_personal_", "")
        b_type = default_business_type
        real_phone = resolve_real_phone(
            order_phone=state.get("phone") or state.get("real_phone") or state.get("client_phone"),
            chat_id=max_target,
            store=target_store,
        ) or phone
        cb_target = real_phone or max_target
        cb_data = f"unpause_maxp_{cb_target}"
        disp_id = f"MAX: {format_display_phone(real_phone, max_target)}"
    elif primary_sid and primary_sid.startswith("maxbot_"):
        parts = primary_sid.split("_", 2)
        b_type = parts[1] if len(parts) > 2 else default_business_type
        max_chat = parts[2] if len(parts) > 2 else primary_sid.replace("maxbot_", "")
        cb_data = f"unpause_max_{max_chat}"
        disp_id = f"MAX Bot ID: {max_chat}"
    else:
        wa_chat = primary_sid.replace("whatsapp_", "") if primary_sid else phone
        cb_data = f"unpause_wa_{wa_chat}"
        b_type = default_business_type
        real_phone = resolve_real_phone(
            order_phone=state.get("phone") or state.get("real_phone") or state.get("client_phone"),
            chat_id=wa_chat,
            store=target_store,
        ) or phone
        disp_id = format_display_phone(real_phone, wa_chat)

    return b_type, cb_data, disp_id, client_name
