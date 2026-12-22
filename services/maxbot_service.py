import logging
import os
import re
import sys
import time
from typing import Optional
import requests

from core.config import get_maxbot_token

logger = logging.getLogger("ai_admin")


def is_test_environment() -> bool:
    """Проверяет, запущен ли код в режиме автотестов / сьютов / CI/CD."""
    return bool(
        os.environ.get("ENV") == "test"
        or os.environ.get("TESTING") == "1"
        or os.environ.get("PYTEST_CURRENT_TEST")
        or "pytest" in sys.modules
    )


def _build_max_attachments_from_reply_markup(reply_markup: dict) -> list:
    """
    Преобразует стандартный reply_markup (inline_keyboard) во вложения MAX Bot API (attachments).
    Формат dev.max.ru:
    attachments: [
        {
            "type": "inline_keyboard",
            "payload": {
                "buttons": [
                    [
                        {"type": "callback", "text": "...", "payload": "..."},
                        {"type": "link", "text": "...", "url": "..."}
                    ]
                ]
            }
        }
    ]
    """
    if not reply_markup or not isinstance(reply_markup, dict):
        return []
    ik = reply_markup.get("inline_keyboard", [])
    if not ik:
        return []

    max_rows = []
    for row in ik:
        max_row = []
        for btn in row:
            btn_title = btn.get("text") or "▶️ Включить ИИ обратно"
            btn_url = btn.get("url")
            cb = btn.get("callback_data") or btn.get("payload") or ""
            if btn_url:
                max_row.append({
                    "type": "link",
                    "text": btn_title,
                    "url": btn_url,
                })
            elif cb:
                max_row.append({
                    "type": "callback",
                    "text": btn_title,
                    "payload": cb,
                })
        if max_row:
            max_rows.append(max_row)

    if not max_rows:
        return []

    return [
        {
            "type": "inline_keyboard",
            "payload": {
                "buttons": max_rows,
            },
        }
    ]


def send_maxbot_message(
    chat_id: str,
    text: str,
    max_retries: int = 3,
    business_type: str = "gladkaya",
    is_user: Optional[bool] = None,
    reply_markup: dict = None,
):
    """
    Отправляет текстовое сообщение в MAX (Messenger / Bot API) с повторными попытками.
    Поддерживает отправку в личные диалоги (user_id) и групповые чаты (chat_id).
    Если режим адресации неизвестен (is_user=None), сначала пробует user_id (для 1-на-1 диалогов),
    а при ошибке 404 (chat.not.found) автоматически переключается на chat_id.
    """
    token = get_maxbot_token(business_type)
    if not token or "your_maxbot" in token:
        logger.warning(
            f"[MOCK] MaxBot Token для {business_type} отсутствует. Имитируем отправку сообщения в chat_id {chat_id}: {text}"
        )
        return {"status": "mock", "chat_id": chat_id}

    if is_test_environment() and ("TEST" in token or "DUMMY" in token or "MB_TEST" in token):
        logger.info(f"[TEST_ENV] MaxBot Mock sending to {chat_id}: {text[:60]}")
        return {"status": "sent", "mock": True, "chat_id": chat_id}

    clean_id = str(chat_id or "").strip()
    if not clean_id:
        logger.warning(f"[MaxBot] Пустой chat_id/user_id для бизнеса {business_type}, отправка отменена")
        return {"status": "ignored", "reason": "empty_chat_id"}

    from core.formatting import markdown_to_html, strip_all_formatting
    formatted_html = markdown_to_html(text)
    plain_text = strip_all_formatting(text)

    payload_html = {
        "text": formatted_html,
        "format": "html",
    }
    payload_plain = {
        "text": plain_text,
    }

    attachments = _build_max_attachments_from_reply_markup(reply_markup)
    if attachments:
        payload_html["attachments"] = attachments
        payload_plain["attachments"] = attachments

    headers = {
        "Authorization": token,
        "Content-Type": "application/json; charset=utf-8",
    }

    # В MAX Bot API:
    # 1-на-1 личные диалоги адресуются через user_id={user_id}
    # Групповые чаты/каналы адресуются через chat_id={chat_id}
    if is_user is True:
        param_candidates = [f"user_id={clean_id}", f"chat_id={clean_id}"]
    elif is_user is False:
        param_candidates = [f"chat_id={clean_id}", f"user_id={clean_id}"]
    else:
        # По умолчанию в CRM салонов/клиник клиенты пишут боту в личку
        param_candidates = [f"user_id={clean_id}", f"chat_id={clean_id}"]

    for param_str in param_candidates:
        url = f"https://platform-api.max.ru/messages?{param_str}"
        switch_to_next_candidate = False

        for attempt in range(1, max_retries + 1):
            try:
                logger.info(
                    f"Отправка сообщения в MaxBot ({param_str}) (попытка {attempt}/{max_retries}): {text[:100]}..."
                )
                res = requests.post(url, json=payload_html, headers=headers, timeout=5)

                # Если 404 (not.found) или 400 (not.found / invalid recipient) — переключаемся на альтернативный параметр
                if res.status_code == 404 or (
                    res.status_code == 400 and ("not.found" in res.text.lower() or "recipient" in res.text.lower())
                ):
                    logger.warning(
                        f"[MaxBot] Параметр {param_str} вернул ошибку ({res.status_code}, {res.text}). Пробуем альтернативную адресацию..."
                    )
                    switch_to_next_candidate = True
                    break

                if res.status_code != 200:
                    logger.error(
                        f"Ошибка отправки в MaxBot ({param_str}) (попытка {attempt}): {res.status_code}, Ответ: {res.text}"
                    )

                    # Если ошибка парсинга HTML, пробуем чистый текст без тегов
                    if res.status_code == 400 and ("parse" in res.text.lower() or "format" in res.text.lower()):
                        logger.warning("Обнаружена ошибка HTML-разметки MAX. Повторяю отправку без тегов...")
                        res_plain = requests.post(url, json=payload_plain, headers=headers, timeout=5)
                        if res_plain.status_code == 200:
                            logger.info(f"Сообщение успешно отправлено в MaxBot ({param_str}) в текстовом режиме.")
                            return {"status": "sent", "chat_id": clean_id, "param": param_str}

                    if attempt == max_retries:
                        break
                    time.sleep(0.2)
                else:
                    logger.info(f"Сообщение успешно отправлено в MaxBot ({param_str})")
                    return {"status": "sent", "chat_id": clean_id, "param": param_str}
            except Exception as e:
                logger.warning(f"Исключение при отправке сообщения в MaxBot ({param_str}) (попытка {attempt}): {e}")
                if attempt == max_retries:
                    break
                time.sleep(0.2)

        if not switch_to_next_candidate:
            break

    logger.error(f"[MaxBot] Все попытки отправки сообщения в MaxBot для {clean_id} исчерпаны.")
    return {"status": "error", "chat_id": clean_id}


def send_max_notify_message(
    chat_id: str | int,
    text: str,
    max_retries: int = 3,
    is_user: Optional[bool] = None,
    reply_markup: dict = None,
) -> dict:
    """
    Отправляет операционное уведомление мастеру/администратору через общий бот оповещений se15084870_1_bot.
    """
    from core.config import get_max_notify_token
    token = get_max_notify_token()
    if not token or "your_max" in token:
        logger.warning(f"[MOCK] Max Notify Bot Token отсутствует. Имитируем отправку в chat_id {chat_id}: {text[:60]}")
        return {"status": "mock", "chat_id": chat_id}

    if is_test_environment() and ("TEST" in token or "DUMMY" in token or "MB_TEST" in token):
        logger.info(f"[TEST_ENV] Max Notify Mock sending to {chat_id}: {text[:60]}")
        return {"status": "sent", "mock": True, "chat_id": chat_id}

    clean_id = str(chat_id or "").strip()
    if not clean_id:
        return {"status": "ignored", "reason": "empty_chat_id"}

    from core.formatting import markdown_to_html, strip_all_formatting
    formatted_html = markdown_to_html(text)
    plain_text = strip_all_formatting(text)

    # Если есть callback data для включения ИИ обратно, добавляем быструю подсказку и инлайн-кнопку
    max_attachments = _build_max_attachments_from_reply_markup(reply_markup)

    if reply_markup and isinstance(reply_markup, dict):
        ik = reply_markup.get("inline_keyboard", [])
        for row in ik:
            for btn in row:
                cb = btn.get("callback_data") or btn.get("payload") or ""
                if cb.startswith("unpause_") or "unpause" in cb:
                    quick_unpause_hint = f"\n\n▶️ <i>Или ответьте текстом:</i> <code>/{cb}</code>"
                    formatted_html += quick_unpause_hint
                    plain_text += f"\n\n▶️ Или ответьте текстом: /{cb}"
                    break

    payload_html = {"text": formatted_html, "format": "html"}
    payload_plain = {"text": plain_text}

    if max_attachments:
        payload_html["attachments"] = max_attachments
        payload_plain["attachments"] = max_attachments

    headers = {
        "Authorization": token,
        "Content-Type": "application/json; charset=utf-8",
    }

    if is_user is True:
        param_candidates = [f"user_id={clean_id}", f"chat_id={clean_id}"]
    elif is_user is False:
        param_candidates = [f"chat_id={clean_id}", f"user_id={clean_id}"]
    else:
        param_candidates = [f"user_id={clean_id}", f"chat_id={clean_id}"]

    for param_str in param_candidates:
        url = f"https://platform-api.max.ru/messages?{param_str}"
        switch_to_next = False
        for attempt in range(1, max_retries + 1):
            try:
                res = requests.post(url, json=payload_html, headers=headers, timeout=5)
                if res.status_code == 404 or (
                    res.status_code == 400 and ("not.found" in res.text.lower() or "recipient" in res.text.lower())
                ):
                    switch_to_next = True
                    break

                if res.status_code != 200:
                    if res.status_code == 400 and ("parse" in res.text.lower() or "format" in res.text.lower()):
                        res_plain = requests.post(url, json=payload_plain, headers=headers, timeout=5)
                        if res_plain.status_code == 200:
                            return {"status": "sent", "chat_id": clean_id}
                    if attempt == max_retries:
                        break
                    time.sleep(0.2)
                else:
                    return {"status": "sent", "chat_id": clean_id}
            except Exception as e:
                logger.warning(f"[MaxNotify] Ошибка отправки ({param_str}) попытка {attempt}: {e}")
                if attempt == max_retries:
                    break
                time.sleep(0.2)
        if not switch_to_next:
            break

    return {"status": "error", "chat_id": clean_id}


def notify_admins_max(text: str, reply_markup: dict = None, business_type: str = "salon") -> list:
    """
    Рассылает операционное уведомление администраторам/мастерам в MAX через общий бот оповещений se15084870_1_bot.
    """
    from core.config import get_admin_max_chat_ids, get_max_notify_token
    token = get_max_notify_token()
    if not token or "your_max" in token:
        return []

    recipients = get_admin_max_chat_ids(business_type=business_type)
    if not recipients:
        return []

    sent = []
    for rid in recipients:
        try:
            res = send_max_notify_message(
                chat_id=rid,
                text=text,
                reply_markup=reply_markup,
                is_user=True,
            )
            if res.get("status") in ("sent", "mock"):
                sent.append(rid)
        except Exception as e:
            logger.error(f"[NotifyAdminsMax] Ошибка отправки уведомления в MAX user_id {rid}: {e}")
    return sent
