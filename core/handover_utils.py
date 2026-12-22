# -*- coding: utf-8 -*-
"""Утилиты распознавания запроса на живого оператора и разбора истории при снятии паузы."""

import re

HUMAN_REQUEST_REGEX = re.compile(
    r"\b(позови|позовите|соедини|соедините|передай|передайте|переключи|переключите|вызови|вызовите|пригласи|пригласите|поговорить\s+с|пообщаться\s+с|общаться\s+с|связаться\s+с|свяжите\s+меня\s+с)\b"
    r"[^.!?\n]{0,35}?\b(администратор\w*|человек\w*|оператор\w*|менеджер\w*|сотрудник\w*|руководитель\w*|руководств\w*|админ\w*|мастер\w*|татьян\w*)\b"
    r"|\b(связаться\s+с\s+(человеком|оператором|менеджером|администратором|руководством|живым\s+сотрудником|мастером))\b"
    r"|\b(живой\s+оператор|живого\s+оператора|живой\s+человек|живого\s+человека|настоящий\s+человек|не\s+робот\w*|не\s+бот\w*|ты\s+бот|вы\s+бот|позови(те)?\s+человека|позови(те)?\s+админа)\b"
    r"|\b(нужен|нужна|хочу|дайте|зови|дай)\b[^.!?\n]{0,25}?\b(жив\w+\s+)?(оператор\w*|админ\w*|администратор\w*|менеджер\w*|сотрудник\w*)\b"
    r"|\b(нужен|дайте|зови|дай)\b[^.!?\n]{0,20}?\b(жив\w+\s+)?человек\w*\b"
    r"|\b(оператор\w*|администратор\w*|жив\w+\s+человек\w*)\s+(нужен|нужна|позовите|ответьте)\b"
    r"|\b(?:на|к)\s+(?:живого\s+)?(?:оператор[ау]?|администратор[ау]?|админ[ау]?|менеджер[ау]?)\b"
    r"|^\s*(?:на\s+|к\s+)?(?:жив\w+\s+)?(?:оператор[ау]?|администратор[ау]?|админ[ау]?|менеджер[ау]?|человек[ау]?)\s*[!?.]*\s*$",
    re.IGNORECASE,
)

_HUMAN_REQUEST_FALSE_POSITIVE_RE = re.compile(
    r"(?:"
    r"\b(?:\d+|два|две|двух|двое|три|трех|трёх|четыре|пять|несколько|пара|пару|много|сколько)\s+человек\w*\b"
    r"|\b(?:близк\w+|родн\w+|любим\w+|друг\w+|молод\w+|пожил\w+|взросл\w+)\s+человек\w*\b"
    r"|\b(?:я\s+)?работа\w+\s+(?:менеджер\w*|администратор\w*|оператор\w*)\b"
    r"|\bя\s+(?:менеджер|администратор|оператор)\b"
    r"|\bоператор\w*\s+(?:связи|сотов\w+|мтс|билайн|мегафон|теле2|t2|йота)\b"
    r")",
    re.IGNORECASE,
)


def is_human_handover_requested(text: str) -> bool:
    """Проверяет, содержит ли входящий текст явный запрос на переключение на человека."""
    if not text:
        return False
    cleaned = _HUMAN_REQUEST_FALSE_POSITIVE_RE.sub(" ", str(text))
    return bool(HUMAN_REQUEST_REGEX.search(cleaned))


HANDOVER_PHRASES = [
    "передаю ваш запрос",
    "передаю ваш вопрос",
    "передаю ваш диалог",
    "передаю диалог",
    "передаю вас",
    "передаю запрос",
    "передала ваш запрос",
    "передала ваш диалог",
    "передал ваш запрос",
    "передал ваш диалог",
    "передал диалог",
    "передала диалог",
    "передаю татьяне",
    "передаю александре",
    "передаю администратору",
    "передаю оператору",
    "передаю мастеру",
    "передаю управление",
    "наш сотрудник свяжется",
    "свяжется с вами в ближайшее время",
    "оператор передал управление",
    "минутку, передаю",
    "перевожу диалог",
    "переведу на",
    "перевожу на",
    "[transfer_to_human]",
]

HANDOVER_REGEX = re.compile(
    r"(?:переда(?:ю|ла|л|дим|дут)|перевод(?:жу|ит|им)|перевед(?:у|ем))\s+(?:ваш\s+)?(?:диалог|запрос|вопрос|контакт|детал|сообщен|управлен|номер|обращен)"
    r"|свяж(?:ется|усь|емся)\s+с\s+вами\s+в\s+ближайш"
    r"|\[transfer_to_human\]",
    re.IGNORECASE,
)


AUTOMATED_REMINDER_PATTERNS = [
    r"жд[её]м\s+вас\s+сегодня",
    r"напоминаем,\s+что\s+вы\s+записаны",
    r"напоминаем\s+о\s+вашей\s+записи",
    r"напоминание\s+о\s+записи",
    r"мы\s+ждали\s+вас\s+сегодня",
    r"удалось\s+ли\s+вам\s+дойти",
    r"через\s+\d+\s+час\w*\s*:",
    r"до\s+скорой\s+встречи\s*!",
    r"запись\s+на\s+процедуру\s+подтверждена",
]

AUTOMATED_REMINDER_REGEX = re.compile(
    "|".join(AUTOMATED_REMINDER_PATTERNS),
    re.IGNORECASE,
)


def is_automated_system_or_reminder_msg(msg: dict) -> bool:
    """
    Проверяет, является ли сообщение автоматическим напоминанием, системным уведомлением
    или рассылкой (не живым сообщением мастера/клиента).
    """
    if not isinstance(msg, dict):
        return False
    if (
        msg.get("is_reminder")
        or msg.get("is_automated")
        or msg.get("tag") in ("reminder", "broadcast", "campaign", "system")
    ):
        return True
    txt = (msg.get("text") or "").strip()
    if not txt:
        return False
    if txt.startswith("<system_feedback>") or txt.startswith("[SYSTEM]") or txt.startswith("[АВТОНАПОМИНАНИЕ]"):
        return True
    return bool(AUTOMATED_REMINDER_REGEX.search(txt))


def is_stale_simple_greeting(text: str, message_time: float, max_age_seconds: float = 4 * 3600) -> bool:
    """
    Проверяет, является ли неотвеченное сообщение простым приветствием старше допустимого времени (TTL).
    Предотвращает нелепый ответ ассистента утром на вчерашнее вечернее 'Привет'.
    """
    if not text or message_time <= 0:
        return False
    import time
    if time.time() - message_time <= max_age_seconds:
        return False
    cleaned = text.strip().lower().rstrip("!.,")
    greetings = {
        "привет", "здравствуйте", "добрый день", "добрый вечер", "доброе утро",
        "хай", "приветствую", "салют", "ку", "доброго дня", "здравствуй"
    }
    return cleaned in greetings


def is_handover_msg(msg: dict) -> bool:
    if not isinstance(msg, dict) or msg.get("role") != "assistant":
        return False
    txt = (msg.get("text") or "").lower()
    if HANDOVER_REGEX.search(txt):
        return True
    return any(phrase in txt for phrase in HANDOVER_PHRASES)


def extract_unanswered_user_messages(session_messages: list) -> tuple[str | None, list]:
    """Извлекает неотвеченные сообщения клиента в конце истории диалога."""
    if not session_messages:
        return None, []
    if session_messages[-1].get("role") == "assistant":
        return None, session_messages

    messages = [dict(m) for m in session_messages]
    user_msgs = []
    while messages and messages[-1].get("role") == "user":
        user_msgs.insert(0, messages.pop().get("text", "").strip())

    if user_msgs:
        return "\n".join([m for m in user_msgs if m]), messages

    return None, session_messages


def extract_last_operator_message(session_messages: list) -> str | None:
    """
    Извлекает последнее осмысленное сообщение живого оператора/мастера из конца истории.
    Игнорирует сообщения эскалации и автоматические напоминания/рассылки.
    """
    if not session_messages:
        return None
    for msg in reversed(session_messages):
        if msg.get("role") == "assistant":
            if not is_handover_msg(msg) and not is_automated_system_or_reminder_msg(msg):
                txt = (msg.get("text") or "").strip()
                if txt and not txt.startswith("<system_feedback>"):
                    return txt
        elif msg.get("role") == "user":
            break
    return None
