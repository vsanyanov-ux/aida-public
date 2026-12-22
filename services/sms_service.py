import os
import logging
import requests
import json
from typing import Dict, Any, Optional

logger = logging.getLogger("ai_admin.sms")

def send_sms(phone: str, text: str, provider: str = "mock", api_key: str = "") -> Dict[str, Any]:
    """
    Отправляет SMS-сообщение через выбранный шлюз (sms_ru, smsc_ru или mock).
    """
    if not phone or not text:
        return {"success": False, "error": "Empty phone or text"}

    clean_phone = "".join(c for c in phone if c.isdigit())
    if len(clean_phone) == 10:
        clean_phone = "7" + clean_phone
    elif len(clean_phone) == 11 and clean_phone.startswith("8"):
        clean_phone = "7" + clean_phone[1:]

    # 1. SMS.RU
    if provider == "sms_ru" and api_key:
        try:
            url = "https://sms.ru/sms/send"
            params = {
                "api_id": api_key,
                "to": clean_phone,
                "msg": text,
                "json": 1
            }
            res = requests.get(url, params=params, timeout=10)
            data = res.json()
            if data.get("status") == "OK":
                sms_info = data.get("sms", {}).get(clean_phone, {})
                return {
                    "success": sms_info.get("status") == "OK",
                    "provider": "sms_ru",
                    "status_code": sms_info.get("status_code"),
                    "sms_id": sms_info.get("sms_id"),
                    "raw": data
                }
            return {"success": False, "provider": "sms_ru", "error": data.get("status_text", "Unknown error"), "raw": data}
        except Exception as e:
            logger.error(f"[SMS.RU] Ошибка отправки SMS на {clean_phone}: {e}")
            return {"success": False, "provider": "sms_ru", "error": str(e)}

    # 2. SMSC.RU
    elif provider == "smsc_ru" and api_key:
        try:
            url = "https://smsc.ru/sys/send.php"
            params = {
                "phones": clean_phone,
                "mes": text,
                "fmt": 3,
                "apikey": api_key
            }
            res = requests.get(url, params=params, timeout=10)
            data = res.json()
            if "id" in data:
                return {
                    "success": True,
                    "provider": "smsc_ru",
                    "sms_id": str(data.get("id")),
                    "raw": data
                }
            return {"success": False, "provider": "smsc_ru", "error": data.get("error", "Unknown error"), "raw": data}
        except Exception as e:
            logger.error(f"[SMSC.RU] Ошибка отправки SMS на {clean_phone}: {e}")
            return {"success": False, "provider": "smsc_ru", "error": str(e)}

    # 3. MOCK
    logger.info(f"[MOCK SMS] Имитация отправки SMS на номер +{clean_phone}: {text}")
    return {
        "success": True,
        "provider": "mock",
        "phone": clean_phone,
        "text": text,
        "status": "delivered_mock"
    }
