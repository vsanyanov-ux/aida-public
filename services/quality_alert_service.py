"""
Quality Gate Alerting Service
=============================
Handles real-time alerting to Telegram administrators and external Webhooks
when Composite Quality Gate drops below the configured threshold.
"""

import ipaddress
import socket
import time
import logging
from urllib.parse import urlparse
import requests
from datetime import datetime, timezone
from typing import Dict, Any, Optional

from core.config import (
    QUALITY_GATE_ALERT_THRESHOLD,
    PILLAR_ALERT_THRESHOLD,
    QUALITY_ALERT_WEBHOOK_URL,
    QUALITY_ALERT_COOLDOWN_HOURS,
    APP_PUBLIC_URL,
)
from services.telegram_service import broadcast_telegram_alert

logger = logging.getLogger("ai_admin.quality_alert")

# In-memory alert cooldown tracker per business_type
_last_alert_time: Dict[str, float] = {}
_last_alerted_score: Dict[str, float] = {}


def should_trigger_alert(
    business_type: str,
    composite_score: float,
    threshold: float,
    cooldown_hours: int,
    force: bool = False,
    pillars_ok: bool = True,
) -> tuple[bool, str]:
    """
    Determines whether an alert should be dispatched based on score, threshold, 3-pillars, and cooldown.
    """
    if force:
        return True, "force_test"

    if composite_score >= threshold and pillars_ok:
        return False, "score_above_threshold"

    now = time.time()
    last_time = _last_alert_time.get(business_type, 0.0)
    last_score = _last_alerted_score.get(business_type, 100.0)
    cooldown_seconds = cooldown_hours * 3600

    # If within cooldown, only re-alert if score severely dropped further by >= 3% or pillars broke
    if (now - last_time) < cooldown_seconds:
        if (last_score - composite_score) >= 3.0:
            return True, "further_degradation"
        elapsed_hours = (now - last_time) / 3600.0
        return False, f"in_cooldown_{elapsed_hours:.1f}h_left"

    return True, "threshold_breached"


def format_quality_alert_telegram_message(
    summary: Dict[str, Any],
    threshold: float,
    business_type: str = "gladkaya",
) -> str:
    """Formats Telegram HTML message for quality drop notification."""
    composite_score = summary.get("composite_score", summary.get("current_quality_gate_score", 0.0))
    evals_score = summary.get("evals_score", 0.0)
    evals_total = summary.get("evals_total_cases", summary.get("regression_cases_count", 0))
    evals_passed = summary.get("evals_passed_cases", 0)

    operator_score = summary.get("operator_score", 0.0)
    op_pos = summary.get("operator_positive_count", 0)
    op_neg = summary.get("operator_negative_count", 0)

    autonomy_score = summary.get("autonomy_score", 0.0)
    handover_rate = summary.get("current_handover_rate", 0.0)

    dataset_size = summary.get("current_dataset_size", 0)
    dataset_pct = summary.get("dataset_pct", 0.0)
    rank = summary.get("current_rank", "Стажёр")

    warnings = summary.get("warnings", [])
    warnings_block = ""
    if warnings:
        warn_lines = "\n".join(f"• {w}" for w in warnings)
        warnings_block = f"⚠️ <b>Предупреждения:</b>\n{warn_lines}\n\n"

    crm_url = f"{APP_PUBLIC_URL}/crm.html#quality"

    msg = (
        f"🚨 <b>Внимание: Просадка Composite Quality Gate (порог ≥ {threshold:.1f}%, столпы ≥ 80%)!</b>\n\n"
        f"🏢 Бизнес: <code>{business_type}</code>\n"
        f"📉 Индекс качества: <b>{composite_score:.1f}%</b> (порог: <b>{threshold:.1f}%</b>)\n\n"
        f"{warnings_block}"
        f"<b>Разбор составляющих (3-Pillars):</b>\n"
        f"• 🧪 <b>Регрессионные эвалы:</b> {evals_score:.1f}% ({evals_passed}/{evals_total} кейсов)\n"
        f"• 👨‍💼 <b>Оценки наставника:</b> {operator_score:.1f}% (👍 {op_pos} / 👎 {op_neg})\n"
        f"• 🤖 <b>Автономность:</b> {autonomy_score:.1f}% (Handover rate: {handover_rate:.1f}%)\n\n"
        f"📦 <b>База эталонов:</b> {dataset_size}/500 ({dataset_pct:.1f}%)\n"
        f"🎖️ <b>Текущий ранг:</b> {rank}\n\n"
        f"👉 <a href=\"{crm_url}\">Перейти к разбору качества в CRM</a>"
    )
    return msg


def validate_external_webhook_url(webhook_url: str) -> str:
    """
    Валидирует URL внешнего вебхука (защита от SSRF во внутреннюю Docker-сеть и приватные IP):
    - Разрешён только HTTPS
    - Запрещены localhost, однокомпонентные внутренние Docker-имена (например whatsapp-bridge) и .local/.internal
    - Все разрешённые DNS IP-адреса обязаны быть публичными (не private/loopback/link-local/reserved/multicast)
    """
    raw = (webhook_url or "").strip()
    if not raw:
        raise ValueError("URL вебхука не может быть пустым.")
    parsed = urlparse(raw)
    if parsed.scheme.lower() != "https":
        raise ValueError("Разрешены только HTTPS-адреса для внешних вебхуков.")
    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise ValueError("В URL вебхука отсутствует имя хоста.")
    if (
        hostname == "localhost"
        or hostname.endswith(".local")
        or hostname.endswith(".internal")
        or "." not in hostname
    ):
        raise ValueError(f"Внутренний или локальный хост запрещён для вебхука: '{hostname}'.")

    # Проверяем прямой IP или резолвим DNS и проверяем все адреса
    ips_to_check = []
    try:
        ips_to_check.append(ipaddress.ip_address(hostname))
    except ValueError:
        try:
            port = parsed.port or 443
            addrinfos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
            for _, _, _, _, sockaddr in addrinfos:
                ips_to_check.append(ipaddress.ip_address(sockaddr[0]))
        except OSError as exc:
            raise ValueError(f"Не удалось разрешить DNS для хоста вебхука '{hostname}': {exc}") from exc

    if not ips_to_check:
        raise ValueError(f"Не найдены IP-адреса для хоста вебхука '{hostname}'.")

    for ip in ips_to_check:
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            raise ValueError(f"Запрещённый внутренний/приватный IP-адрес для вебхука: {ip}.")

    return raw


def send_external_webhook(
    webhook_url: str,
    payload: Dict[str, Any],
    timeout: int = 5,
) -> Dict[str, Any]:
    """Sends JSON POST alert to a validated external HTTPS webhook URL."""
    if not webhook_url:
        return {"status": "not_configured"}

    try:
        safe_url = validate_external_webhook_url(webhook_url)
    except ValueError as e:
        logger.warning(f"[QualityAlert] Blocked unsafe webhook URL '{webhook_url}': {e}")
        return {"status": "blocked", "error": str(e)}

    try:
        resp = requests.post(safe_url, json=payload, timeout=timeout, allow_redirects=False)
        logger.info(f"[QualityAlert] External webhook sent to {safe_url}: {resp.status_code}")
        return {
            "status": "sent",
            "status_code": resp.status_code,
        }
    except Exception as e:
        logger.error(f"[QualityAlert] Error sending external webhook to {safe_url}: {e}")
        return {"status": "error", "error": str(e)}


def check_and_send_quality_alert(
    summary: Dict[str, Any],
    business_type: str = "gladkaya",
    force: bool = False,
    threshold: Optional[float] = None,
    webhook_url: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Checks Composite Quality Gate and dispatches Telegram and HTTP Webhook alerts if needed.
    """
    effective_threshold = threshold if threshold is not None else QUALITY_GATE_ALERT_THRESHOLD
    effective_webhook = webhook_url if webhook_url is not None else QUALITY_ALERT_WEBHOOK_URL
    cooldown_hours = QUALITY_ALERT_COOLDOWN_HOURS

    composite_score = float(summary.get("composite_score", summary.get("current_quality_gate_score", 0.0)))
    pillars_ok = bool(summary.get("pillars_ok", True))

    trigger, reason = should_trigger_alert(
        business_type=business_type,
        composite_score=composite_score,
        threshold=effective_threshold,
        cooldown_hours=cooldown_hours,
        force=force,
        pillars_ok=pillars_ok,
    )

    if not trigger:
        return {
            "triggered": False,
            "reason": reason,
            "composite_score": composite_score,
            "threshold": effective_threshold,
        }

    # Format Telegram alert
    tg_text = format_quality_alert_telegram_message(
        summary=summary,
        threshold=effective_threshold,
        business_type=business_type,
    )

    # 1. Send Telegram Alert
    tg_sent = broadcast_telegram_alert(text=tg_text, business_type=business_type)

    # 2. Build Webhook Payload
    webhook_payload = {
        "event": "quality_gate_degraded",
        "business_type": business_type,
        "composite_score": composite_score,
        "threshold": effective_threshold,
        "evals_score": summary.get("evals_score", 0.0),
        "operator_score": summary.get("operator_score", 0.0),
        "autonomy_score": summary.get("autonomy_score", 0.0),
        "handover_rate": summary.get("current_handover_rate", 0.0),
        "dataset_size": summary.get("current_dataset_size", 0),
        "rank": summary.get("current_rank", "Junior"),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "crm_url": f"{APP_PUBLIC_URL}/crm.html#quality",
        "force_test": force,
    }

    # 3. Send to External Webhook if configured
    webhook_result = send_external_webhook(effective_webhook, webhook_payload)

    # Update cooldown state
    _last_alert_time[business_type] = time.time()
    _last_alerted_score[business_type] = composite_score

    logger.warning(
        f"[QualityAlert] Alert triggered for {business_type}! "
        f"Score={composite_score:.1f}%, Threshold={effective_threshold:.1f}%, "
        f"Telegram sent to {len(tg_sent)} chats, Webhook: {webhook_result.get('status')}"
    )

    return {
        "triggered": True,
        "reason": reason,
        "composite_score": composite_score,
        "threshold": effective_threshold,
        "telegram_chats_sent": tg_sent,
        "webhook_result": webhook_result,
    }
