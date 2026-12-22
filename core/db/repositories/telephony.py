import logging
from typing import Optional, List, Dict, Any
from core.db.base import DatabaseConnection

logger = logging.getLogger(__name__)


class TelephonyRepository:
    """Репозиторий для управления перехватом звонков Call Bridge и связкой телефонии с мессенджерами."""

    def __init__(self, db: DatabaseConnection):
        self.db = db

    def get_call_bridge_settings(self, business_type: str = "gladkaya") -> dict:
        """Возвращает настройки моста звонков для бизнеса."""
        biz = (business_type or "gladkaya").lower().strip()
        default_settings = {
            "business_type": biz,
            "enabled": True,
            "preferred_channel": "whatsapp_first",
            "sms_provider": "mock",
            "sms_api_key": "",
            "message_template": "Здравствуйте! Не успела ответить на звонок — сейчас на процедуре. Наш ИИ-администратор на связи 24/7, готов ответить на любые вопросы и записать вас онлайн: {link}",
            "telegram_bot_username": "GladkayaBeautyBot" if biz == "gladkaya" else "AICyberSchoolBot",
            "whatsapp_phone": "79001312982" if biz == "gladkaya" else "",
            "rate_limit_minutes": 15
        }
        try:
            with self.db.connect() as conn:
                row = conn.execute("SELECT * FROM call_bridge_settings WHERE business_type = ?", (biz,)).fetchone()
                if row:
                    d = dict(row)
                    d["enabled"] = bool(d.get("enabled", 1))
                    return d
                return default_settings
        except Exception as e:
            logger.error(f"[TelephonyRepository] get_call_bridge_settings failed: {e}")
            return default_settings

    def update_call_bridge_settings(self, business_type: str, settings: dict) -> dict:
        """Обновляет настройки моста звонков."""
        biz = (business_type or "gladkaya").lower().strip()
        current = self.get_call_bridge_settings(biz)
        enabled = int(settings.get("enabled", current.get("enabled", True)))
        preferred_channel = settings.get("preferred_channel", current.get("preferred_channel", "whatsapp_first"))
        sms_provider = settings.get("sms_provider", current.get("sms_provider", "mock"))
        sms_api_key = settings.get("sms_api_key", current.get("sms_api_key", ""))
        message_template = settings.get("message_template", current.get("message_template", ""))
        telegram_bot_username = settings.get("telegram_bot_username", current.get("telegram_bot_username", ""))
        whatsapp_phone = settings.get("whatsapp_phone", current.get("whatsapp_phone", ""))
        rate_limit_minutes = int(settings.get("rate_limit_minutes", current.get("rate_limit_minutes", 15)))

        try:
            with self.db.connect() as conn:
                conn.execute(
                    """
                    INSERT INTO call_bridge_settings 
                        (business_type, enabled, preferred_channel, sms_provider, sms_api_key, message_template, telegram_bot_username, whatsapp_phone, rate_limit_minutes, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                    ON CONFLICT(business_type) DO UPDATE SET
                        enabled=excluded.enabled,
                        preferred_channel=excluded.preferred_channel,
                        sms_provider=excluded.sms_provider,
                        sms_api_key=excluded.sms_api_key,
                        message_template=excluded.message_template,
                        telegram_bot_username=excluded.telegram_bot_username,
                        whatsapp_phone=excluded.whatsapp_phone,
                        rate_limit_minutes=excluded.rate_limit_minutes,
                        updated_at=CURRENT_TIMESTAMP
                    """,
                    (biz, enabled, preferred_channel, sms_provider, sms_api_key, message_template, telegram_bot_username, whatsapp_phone, rate_limit_minutes)
                )
                conn.commit()
                return self.get_call_bridge_settings(biz)
        except Exception as e:
            logger.error(f"[TelephonyRepository] update_call_bridge_settings failed: {e}")
            return current

    def log_call_bridge_event(
        self,
        caller_phone: str,
        raw_phone: str = "",
        provider: str = "generic",
        call_type: str = "missed",
        status: str = "pending",
        channel_used: str = "",
        message_sent: str = "",
        business_type: str = "gladkaya",
        tenant_id: int = 1
    ) -> int:
        """Сохраняет событие перехвата звонка в журнал."""
        try:
            with self.db.connect() as conn:
                cursor = conn.execute(
                    """
                    INSERT INTO call_bridge_events 
                        (caller_phone, raw_phone, provider, call_type, status, channel_used, message_sent, business_type, tenant_id, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                    """,
                    (caller_phone, raw_phone, provider, call_type, status, channel_used, message_sent, business_type, tenant_id)
                )
                conn.commit()
                return cursor.lastrowid
        except Exception as e:
            logger.error(f"[TelephonyRepository] log_call_bridge_event failed: {e}")
            return 0

    def get_recent_call_event_by_phone(self, caller_phone: str, minutes: int = 15, business_type: str = "gladkaya") -> Optional[dict]:
        """Проверяет, было ли недавнее событие по номеру (защита от спама)."""
        try:
            with self.db.connect() as conn:
                row = conn.execute(
                    """
                    SELECT * FROM call_bridge_events 
                    WHERE caller_phone = ? 
                      AND business_type = ?
                      AND created_at >= datetime('now', '-' || ? || ' minutes')
                    ORDER BY id DESC LIMIT 1
                    """,
                    (caller_phone, business_type, minutes)
                ).fetchone()
                return dict(row) if row else None
        except Exception as e:
            logger.error(f"[TelephonyRepository] get_recent_call_event_by_phone failed: {e}")
            return None

    def get_call_bridge_events(self, business_type: str = "gladkaya", limit: int = 50) -> List[Dict[str, Any]]:
        """Возвращает историю перехваченных звонков."""
        try:
            with self.db.connect() as conn:
                rows = conn.execute(
                    """
                    SELECT * FROM call_bridge_events 
                    WHERE business_type = ?
                    ORDER BY id DESC LIMIT ?
                    """,
                    (business_type, limit)
                ).fetchall()
                return [dict(r) for r in rows]
        except Exception as e:
            logger.error(f"[TelephonyRepository] get_call_bridge_events failed: {e}")
            return []

    def get_call_bridge_stats(self, business_type: str = "gladkaya") -> Dict[str, Any]:
        """Возвращает аналитику конверсии звонков в чат."""
        try:
            with self.db.connect() as conn:
                total_calls = conn.execute("SELECT COUNT(*) FROM call_bridge_events WHERE business_type = ?", (business_type,)).fetchone()[0]
                converted_whatsapp = conn.execute("SELECT COUNT(*) FROM call_bridge_events WHERE business_type = ? AND channel_used LIKE '%whatsapp%' AND status = 'sent'", (business_type,)).fetchone()[0]
                converted_sms = conn.execute("SELECT COUNT(*) FROM call_bridge_events WHERE business_type = ? AND channel_used LIKE '%sms%' AND status = 'sent'", (business_type,)).fetchone()[0]
                rate_limited = conn.execute("SELECT COUNT(*) FROM call_bridge_events WHERE business_type = ? AND status = 'rate_limited'", (business_type,)).fetchone()[0]
                converted_bookings = conn.execute("SELECT COUNT(*) FROM bookings WHERE source IN ('call_bridge', 'missed_call')").fetchone()[0]

                return {
                    "total_calls": total_calls,
                    "converted_whatsapp": converted_whatsapp,
                    "converted_sms": converted_sms,
                    "rate_limited": rate_limited,
                    "converted_bookings": converted_bookings,
                    "conversion_rate_pct": round((converted_bookings / total_calls * 100), 1) if total_calls > 0 else 0.0
                }
        except Exception as e:
            logger.error(f"[TelephonyRepository] get_call_bridge_stats failed: {e}")
            return {
                "total_calls": 0,
                "converted_whatsapp": 0,
                "converted_sms": 0,
                "rate_limited": 0,
                "converted_bookings": 0,
                "conversion_rate_pct": 0.0
            }
