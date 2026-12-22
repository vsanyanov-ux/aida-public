# -*- coding: utf-8 -*-
"""
Фасад сервисного слоя реактивации `services.reactivation_service` (обратная совместимость).
Реализация разделена на пакет `services.reactivation`:
- `templates.py`: шаблоны рассылки, подвалы 152-ФЗ/СТОП, загрузка клиентов
- `sessions.py`: матчинг сессий (WhatsApp/MAX/Telegram) и расчёт статусов
- `campaigns.py`: списки, статистика, генерация черновиков, AI-копирайтинг, экспорт
- `operator_chat.py`: чат оператора, пауза/возобновление ИИ, ручные статусы
"""

import logging

from database import get_store, store
from services.reactivation.campaigns import (
    calculate_reactivation_stats,
    clear_all_drafts_service,
    clear_client_draft_service,
    compose_ai_message,
    export_client_messages,
    get_reactivation_clients_list,
    start_reactivation_drafts,
)
from services.reactivation.operator_chat import (
    get_client_chat_details,
    record_client_order,
    reset_client_status_and_chat_history,
    reset_client_status_only_service,
    send_operator_message,
    set_client_status_service,
    toggle_client_ai,
)
from services.reactivation.sessions import (
    DEFAULT_ACTIVE_WINDOW_DAYS,
    DEFAULT_RETENTION_DAYS,
    determine_client_status,
    find_matching_sessions,
    find_target_session,
    get_normalized_session,
    get_primary_notify_info,
    get_reactivated_phones,
)
from services.reactivation.templates import (
    _OPT_OUT_FOOTER_RE,
    STOP_OPT_OUT_FOOTER,
    _append_missing_footer_parts,
    _apply_salon_greeting_and_extras,
    _generate_default_salon_message,
    _generate_legacy_code_salon_message,
    _get_tenant_contact_footer,
    _get_tenant_footer_parts,
    _has_opt_out_footer,
    _substitute_salon_template_vars,
    generate_personalized_message_salon,
    get_client_cosmetic_data,
    has_deposit,
    load_salon_clients,
)

logger = logging.getLogger("ai_admin")

__all__ = [
    "store",
    "get_store",
    "DEFAULT_RETENTION_DAYS",
    "DEFAULT_ACTIVE_WINDOW_DAYS",
    "load_salon_clients",
    "has_deposit",
    "get_client_cosmetic_data",
    "generate_personalized_message_salon",
    "STOP_OPT_OUT_FOOTER",
    "_OPT_OUT_FOOTER_RE",
    "_has_opt_out_footer",
    "_get_tenant_footer_parts",
    "_get_tenant_contact_footer",
    "_append_missing_footer_parts",
    "_generate_default_salon_message",
    "_generate_legacy_code_salon_message",
    "_substitute_salon_template_vars",
    "_apply_salon_greeting_and_extras",
    "find_matching_sessions",
    "find_target_session",
    "get_reactivated_phones",
    "determine_client_status",
    "get_normalized_session",
    "get_primary_notify_info",
    "get_reactivation_clients_list",
    "calculate_reactivation_stats",
    "start_reactivation_drafts",
    "compose_ai_message",
    "get_client_chat_details",
    "toggle_client_ai",
    "send_operator_message",
    "export_client_messages",
    "record_client_order",
    "reset_client_status_and_chat_history",
    "reset_client_status_only_service",
    "set_client_status_service",
    "clear_client_draft_service",
    "clear_all_drafts_service",
]
