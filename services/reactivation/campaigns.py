# -*- coding: utf-8 -*-
"""Списки клиентов реактивации, статистика ROI, генерация черновиков, AI-копирайтинг и экспорт."""

import logging
from typing import Any, Dict, List, Optional

from core.fio_utils import extract_first_name
from core.phone_utils import normalize_phone
from database import get_store
from services.reactivation.sessions import (
    DEFAULT_RETENTION_DAYS,
    build_session_match_index,
    determine_client_status,
    find_matching_sessions,
    get_normalized_session,
    get_reactivated_phones,
)
from services.reactivation.templates import generate_personalized_message_salon, has_deposit, load_salon_clients

logger = logging.getLogger("ai_admin")


def get_reactivation_clients_list(b_type: str, retention_days: int = DEFAULT_RETENTION_DAYS) -> List[Dict[str, Any]]:
    """Возвращает список клиентов с рассчитанными статусами для тенанта."""
    if b_type == "all":
        all_tenants = ["gladkaya", "test"]
        combined_clients = []
        for t_slug in all_tenants:
            t_clients = get_reactivation_clients_list(t_slug, retention_days=retention_days)
            combined_clients.extend(t_clients)
        return combined_clients

    target_store = get_store(b_type)
    clients = load_salon_clients(business_type=b_type)
    reactivated_phones = get_reactivated_phones(target_store, retention_days=retention_days)

    try:
        all_sessions = target_store.get_all_sessions()
        states_cache = target_store.get_all_session_states()
    except Exception as e:
        logger.error(f"Error fetching sessions for {b_type}: {e}")
        all_sessions = {}
        states_cache = {}

    session_index = build_session_match_index(all_sessions, states_cache)
    try:
        from core.tenant import get_tenant_primary_channel

        prefer_channel = get_tenant_primary_channel(b_type)
    except Exception:
        prefer_channel = "whatsapp"
    tenant_name = "Татьяна" if b_type == "gladkaya" else ("Александра" if b_type == "test" else b_type)

    for client in clients:
        phone = (client.get("phone") or "").strip()
        if not phone:
            continue
        normalized_phone = normalize_phone(phone)
        if not client.get("first_name"):
            client["first_name"] = extract_first_name(client.get("name", ""))
        matching = find_matching_sessions(
            phone,
            normalized_phone=normalized_phone,
            all_sessions=all_sessions,
            target_store=target_store,
            states_cache=states_cache,
            session_index=session_index,
        )
        client["status"] = determine_client_status(
            phone,
            normalized_phone,
            reactivated_phones,
            all_sessions,
            target_store=target_store,
            states_cache=states_cache,
            business_type=b_type,
            prefer_channel=prefer_channel,
            session_index=session_index,
            matching_sessions=matching,
        )
        client["business_type"] = b_type
        client["tenant_label"] = tenant_name

        # Классификация роли цифрового сотрудника и статуса внимания
        emp_role = "manager"
        channel = "whatsapp"
        has_handover = False
        is_paused = False

        if matching:
            for sid in matching:
                st = states_cache.get(sid, {}) if states_cache else {}
                ch = str(st.get("channel") or "").lower()
                s_lower = sid.lower()
                if s_lower.startswith("maxbot_") or ch == "maxbot":
                    emp_role = "receptionist"
                    channel = "maxbot"
                elif s_lower.startswith("max_personal_") or ch == "max_personal":
                    emp_role = "manager"
                    channel = "max_personal"
                elif s_lower.startswith("whatsapp_") or ch == "whatsapp":
                    emp_role = "manager"
                    channel = "whatsapp"

                if st.get("handover_active") or st.get("requires_operator"):
                    has_handover = True
                if st.get("ai_paused"):
                    is_paused = True

        client["employee_role"] = emp_role
        client["channel"] = channel
        client["has_handover"] = has_handover
        client["is_paused"] = is_paused
        client["attention"] = bool(has_handover or is_paused or client["status"] == "paused")

    return clients


def calculate_reactivation_stats(b_type: str, retention_days: int = DEFAULT_RETENTION_DAYS) -> Dict[str, Any]:
    """Рассчитывает статистику реактивации, балансов и прогнозируемый ROI."""
    if b_type == "all":
        all_tenants = ["gladkaya", "test"]
        tot_clients = 0
        tot_with_dep = 0
        tot_without_dep = 0
        tot_sleep = 0
        tot_active = 0
        tot_paused = 0
        tot_reactivated = 0
        tot_roi = 0

        for t_slug in all_tenants:
            st = calculate_reactivation_stats(t_slug, retention_days=retention_days)
            tot_clients += st.get("total_clients", 0)
            tot_with_dep += st.get("clients_with_deposit", 0)
            tot_without_dep += st.get("clients_without_deposit", 0)
            tot_sleep += st.get("sleeping", 0)
            tot_active += st.get("active", 0)
            tot_paused += st.get("paused", 0)
            tot_reactivated += st.get("reactivated", 0)
            tot_roi += st.get("roi", 0)

        return {
            "total_clients": tot_clients,
            "clients_with_deposit": tot_with_dep,
            "clients_without_deposit": tot_without_dep,
            "sleeping": tot_sleep,
            "active": tot_active,
            "paused": tot_paused,
            "reactivated": tot_reactivated,
            "roi": tot_roi,
            "retention_days": retention_days,
            "business_type": "all",
        }

    target_store = get_store(b_type)
    clients = load_salon_clients(business_type=b_type)
    total_clients = len(clients)

    clients_with_deposit = sum(1 for c in clients if has_deposit(c.get("balance", "")))
    reactivated_phones = get_reactivated_phones(target_store, retention_days=retention_days)

    try:
        all_sessions = target_store.get_all_sessions()
        states_cache = target_store.get_all_session_states()
    except Exception:
        all_sessions = {}
        states_cache = {}

    session_index = build_session_match_index(all_sessions, states_cache)
    try:
        from core.tenant import get_tenant_primary_channel

        prefer_channel = get_tenant_primary_channel(b_type)
    except Exception:
        prefer_channel = "whatsapp"
    sleeping_count = active_count = paused_count = reactivated_count = 0

    for c in clients:
        phone = (c.get("phone") or "").strip()
        normalized_phone = normalize_phone(phone)
        status = determine_client_status(
            phone,
            normalized_phone,
            reactivated_phones,
            all_sessions,
            target_store=target_store,
            states_cache=states_cache,
            business_type=b_type,
            prefer_channel=prefer_channel,
            session_index=session_index,
        )
        if status == "reactivated":
            reactivated_count += 1
        elif status == "paused":
            paused_count += 1
        elif status == "active":
            active_count += 1
        else:
            sleeping_count += 1

    return {
        "total_clients": total_clients,
        "clients_with_deposit": clients_with_deposit,
        "clients_without_deposit": total_clients - clients_with_deposit,
        "sleeping": sleeping_count,
        "active": active_count,
        "paused": paused_count,
        "reactivated": reactivated_count,
        "roi": reactivated_count * 2500,
        "retention_days": retention_days,
    }


def start_reactivation_drafts(
    b_type: str,
    prompt: str = "",
    segment: str = "all",
    target_phones: Optional[List[str]] = None,
    raw_mode: bool = False,
    include_footer: bool = True,
    include_name: bool = True,
) -> Dict[str, Any]:
    """Генерирует черновики сообщений для клиентов и сохраняет их в базе данных."""
    target_store = get_store(b_type)
    logger.info(f"Запуск генерации сообщений для бизнеса '{b_type}' ('{segment}'), промпт: '{prompt}', include_name={include_name}")
    clients = load_salon_clients(business_type=b_type)
    if target_phones:
        target_norm = set(normalize_phone(p) for p in target_phones if p)
        clients = [c for c in clients if normalize_phone(c.get("phone", "")) in target_norm]

    processed_count = 0
    reactivated_clients = []

    from core.tenant import get_tenant_primary_channel

    primary_channel = get_tenant_primary_channel(b_type)

    for client in clients:
        phone = client.get("phone", "").strip()
        if not phone:
            continue

        message = generate_personalized_message_salon(
            client,
            prompt,
            business_type=b_type,
            raw_mode=raw_mode,
            include_footer=include_footer,
            include_name=include_name,
        )
        _, _, session_id = get_normalized_session(phone, channel=primary_channel)
        try:
            state = target_store.get_session_state(session_id)
            state["reactivation_message"] = message
            state["business_type"] = b_type
            target_store.save_session_state(session_id, state)
            processed_count += 1
        except Exception as e:
            logger.error(f"Error saving draft message for {phone} ({b_type}): {e}")

        prev_serv = client.get("previous_service") or "Консультация косметолога"
        reactivated_clients.append(
            {
                "name": client.get("name", ""),
                "first_name": client.get("first_name") or extract_first_name(client.get("name", "")),
                "phone": phone,
                "balance": client.get("balance", ""),
                "previous_service": prev_serv,
                "status": "sleeping",
                "generated_message": message,
            }
        )

    return {
        "status": "success",
        "clients_processed": processed_count,
        "clients": reactivated_clients,
    }


def compose_ai_message(task: str, b_type: str) -> str:
    """Генерирует текст рассылки с помощью нейросети."""
    biz_names = {
        "gladkaya": "кабинета косметологии Татьяны Гладкой",
        "test": "кабинета эстетической косметологии",
    }
    biz_title = biz_names.get(b_type)
    if not biz_title:
        try:
            from core.tenant import get_tenant_config

            biz_title = f"кабинета «{get_tenant_config(b_type).get('display_name') or b_type}»"
        except Exception:
            biz_title = "бьюти-салона"

    sys_prompt = (
        f"Ты внимательный и тактичный менеджер заботы для {biz_title}.\n"
        "Твоя задача — написать короткое, тёплое, личное сообщение клиенту в мессенджере (в стиле Care-First, без спама).\n\n"
        "Правила:\n"
        "1. Начни с приветствия: 'Здравствуйте, {имя}!'\n"
        "2. Текст должен быть коротким (2-4 предложения), живым и человечным, максимум 1-2 спокойных эмодзи.\n"
        "3. Не используй рекламные спам-триггеры ('СКИДКА!', 'АКЦИЯ!', 'ТОЛЬКО СЕГОДНЯ!', 'СПЕЦПРЕДЛОЖЕНИЕ', 'УСПЕЙТЕ'), восклицательные цепочки и ссылки, если пользователь прямо не попросил упомянуть конкретное условие.\n"
        "4. Заверши сообщение лёгким открытым вопросом без давления и навязывания записи.\n"
        "5. НЕ придумывай вводных слов вроде 'Вот ваше сообщение:'. Верни ТОЛЬКО готовый текст сообщения."
    )

    try:
        from llm import call_llm

        history = [{"role": "user", "text": f"Составь заботливое сообщение по задаче: {task}"}]
        llm_resp = call_llm(history, system_prompt=sys_prompt, business_type=b_type)
        composed_text = llm_resp.text.strip()
        if composed_text.startswith('"') and composed_text.endswith('"'):
            composed_text = composed_text[1:-1].strip()
        return composed_text
    except Exception as e:
        logger.error(f"Error in ai_compose: {e}")
        return (
            f"Здравствуйте, {{имя}}! 🌿\n\n"
            f"Давно не общались — хотела уточнить: {task}\n\n"
            "Если появятся вопросы, просто ответьте на это сообщение."
        )


def export_client_messages(b_type: str, format_type: str = "whatsapp") -> Dict[str, Any]:
    """Экспортирует сгенерированные сообщения для текущего тенанта."""
    from core.tenant import get_tenant_primary_channel

    primary_channel = get_tenant_primary_channel(b_type)
    target_store = get_store(b_type)
    clients = load_salon_clients(business_type=b_type)

    export_data = []
    for client in clients:
        phone = client.get("phone", "").strip()
        _, _, session_id = get_normalized_session(phone, channel=primary_channel)

        try:
            state = target_store.get_session_state(session_id)
            message = state.get("reactivation_message", "")
        except Exception:
            message = ""

        if not message:
            message = generate_personalized_message_salon(client, "", business_type=b_type)

        export_data.append(
            {
                "client_name": client.get("name", ""),
                "phone": phone,
                "message": message,
                "balance": client.get("balance", ""),
            }
        )

    return {"format": format_type, "messages": export_data, "count": len(export_data)}


def clear_client_draft_service(phone: str, b_type: str) -> None:
    """Очищает сохраненный черновик рассылки для конкретного клиента."""
    from core.tenant import get_tenant_primary_channel

    primary_channel = get_tenant_primary_channel(b_type)
    target_store = get_store(b_type)
    norm_phone = normalize_phone(phone)
    all_sessions = target_store.get_all_sessions()
    matching_sessions = find_matching_sessions(phone, norm_phone, all_sessions, target_store=target_store)
    if not matching_sessions:
        _, _, session_id = get_normalized_session(phone, channel=primary_channel)
        matching_sessions = [session_id]

    for s_id in matching_sessions:
        state = target_store.get_session_state(s_id)
        if "reactivation_message" in state:
            state["reactivation_message"] = ""
            target_store.save_session_state(s_id, state)


def clear_all_drafts_service(b_type: str) -> int:
    """Очищает все сохраненные черновики рассылки для текущего тенанта."""
    target_store = get_store(b_type)
    states = target_store.get_all_session_states()
    cleared_count = 0
    for s_id, state in states.items():
        if state.get("reactivation_message"):
            state["reactivation_message"] = ""
            target_store.save_session_state(s_id, state)
            cleared_count += 1
    return cleared_count
