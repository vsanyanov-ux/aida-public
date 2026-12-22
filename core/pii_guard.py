# -*- coding: utf-8 -*-
"""
core/pii_guard.py — Модуль защиты персональных данных (152-ФЗ) перед отправкой в зарубежные LLM и телеметрию.

Обеспечивает:
1. Обратимое маскирование ПДн (PIIMaskingContext): подменяет телефоны, email, имена клиентов
   на безопасные токены ([PHONE_1], [EMAIL_1], [CLIENT_NAME]) перед запросом к зарубежной LLM
   и восстанавливает реальные значения в ответе модели (включая [ORDER_JSON]).
2. Необратимую редакцию (redact_pii / redact_dict_pii) для OpenTelemetry / Arize Phoenix и логов.
"""

import os
import re
import logging
from typing import Any, Dict, List, Optional

from core.phone_utils import format_masked_phone, sanitize_masked_phones_in_text

logger = logging.getLogger("core.pii_guard")

# Регулярные выражения для поиска ПДн
PHONE_RE = re.compile(
    r"(?<!\d)(?:\+7|8|7)[\s\-\(\)]*\d{3}[\s\-\)\(]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2}(?!\d)"
    r"|(?<!\d)9\d{2}[\s\-\)]+\d{3}[\s\-]+\d{2}[\s\-]+\d{2}(?!\d)"
)
EMAIL_RE = re.compile(r"\b[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}\b")
BIRTH_DATE_LINE_RE = re.compile(
    r"(Дата рождения\s*:\s*)(\d{2}[.\-/]\d{2}[.\-/]\d{2,4}|\d{4}[.\-/]\d{2}[.\-/]\d{2})",
    re.IGNORECASE,
)
NAME_LABEL_RE = re.compile(
    r"((?:Имя контакта|Имя клиента|ФИО|Имя)\s*:\s*)([А-ЯЁA-Z][а-яёa-zА-ЯЁA-Z\-\s]{1,40}?)(?=\s*(?:,|;|\n|$|<))",
    re.IGNORECASE,
)

_GENERIC_NAME_STOPWORDS = {
    "клиент", "пользователь", "оператор", "администратор", "ассистент", "гость",
    "неизвестно", "нет", "none", "unknown", "test", "тест",
}

# Имена специалистов/брендов, которые не являются ПДн клиента и не должны заменяться глобально
_STAFF_PROTECTED_NAMES = {
    "татьяна", "татьяны", "татьяне", "татьяну", "татьяной",
    "гладкая", "гладкой", "гладкую",
    "ольга", "ольги", "ольге", "ольгу", "потапова", "потаповой",
    "александра", "александры", "александре",
    "кира", "киры", "кире", "аида", "aida",
}


def is_pii_masking_enabled(provider: str = "") -> bool:
    """
    Определяет, нужно ли маскировать ПДн перед вызовом LLM.
    PII_MASKING_ENABLED:
      - 'true' / '1' / 'yes': маскировать всегда
      - 'false' / '0' / 'no': отключить маскирование
      - 'auto' (по умолчанию): маскировать для любых зарубежных провайдеров,
        пропускать только для локальных/российских (yandex, mock).
    """
    mode = os.getenv("PII_MASKING_ENABLED", "auto").strip().lower()
    if mode in ("0", "false", "no", "off"):
        return False
    if mode in ("1", "true", "yes", "on"):
        return True
    prov = (provider or os.getenv("LLM_PROVIDER", "yandex")).strip().lower()
    return prov not in ("yandex", "yandexgpt", "mock", "local")


_PHONE_MASKING_GUIDANCE = (
    "\n\n### [ПРАВИЛО РАБОТЫ С ТОКЕНАМИ ТЕЛЕФОНОВ]\n"
    "Токен [PHONE_N] (например, [PHONE_1]) заменяет ПОЛНЫЙ номер телефона целиком. "
    "КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО дописывать перед или после [PHONE_N] звёздочки, точки или префиксы (например, +7****[PHONE_1] или +7 (***) ***-[PHONE_1]), "
    "а также запрещено придумывать маску вручную! "
    "Если нужно показать клиенту номер из базы в частично скрытом виде (с последними цифрами) — "
    "выведи ТОЛЬКО один токен [PHONE_MASKED_N] (например, [PHONE_MASKED_1] для [PHONE_1]), сервер сам подставит готовую маску. "
    "В служебных блоках [ORDER_JSON] и [CANCEL_JSON] всегда передавай [PHONE_N]."
)

_LITERAL_PLACEHOLDER_MASK_RE = re.compile(
    r"(?<!\d)(?:\+?7|8)[\s\-\(]*(?:\([*•xXхХ]{2,}\)|[*•xXхХ]{2,})(?:[\s\-\(\)]*[*•xXхХ]{2,})*[\s\-]+(?:[xXхХ*•]{2}[\s\-]+[xXхХ*•]{2}|[xXхХ]{4})(?![\s\-]*\d)"
)

_JSON_BLOCK_SPLIT_RE = re.compile(
    r"(\\*\[\\*(?:ORDER|CANCEL)[-_](?:JSON|BOOKING)\\*\].*?\\*\[\\*\/\\*(?:ORDER|CANCEL)[-_](?:JSON|BOOKING)\\*\])",
    re.DOTALL | re.IGNORECASE,
)


class PIIMaskingContext:
    """Контекст обратимого маскирования ПДн в рамках одного запроса к LLM."""

    def __init__(self, enabled: bool = True, client_name: str = "", extra_phones: Optional[List[str]] = None):
        self.enabled = enabled
        self._forward_map: Dict[str, str] = {}
        self._reverse_map: Dict[str, str] = {}
        self._masked_phone_map: Dict[str, str] = {}
        self._phone_counter = 0
        self._email_counter = 0
        self._client_name = ""

        if client_name:
            self.register_client_name(client_name)
        if extra_phones:
            for p in extra_phones:
                if p:
                    self.register_phone(str(p))

    @classmethod
    def from_session(
        cls,
        business_type: str = "gladkaya",
        session_id: Optional[str] = None,
        provider: str = "",
    ) -> "PIIMaskingContext":
        """Создаёт контекст маскирования, подтягивая известные ПДн клиента из session_state."""
        enabled = is_pii_masking_enabled(provider)
        client_name = ""
        extra_phones: List[str] = []

        if enabled and session_id:
            try:
                from core.db.store import get_store
                st = get_store(business_type).get_session_state(session_id) or {}
                for k in ("client_name", "name", "parent_name"):
                    val = str(st.get(k) or "").strip()
                    if val and val.lower() not in _GENERIC_NAME_STOPWORDS:
                        client_name = val
                        break
                for k in ("phone", "client_phone", "real_phone"):
                    val = str(st.get(k) or "").strip()
                    if val:
                        extra_phones.append(val)
            except Exception as e:
                logger.debug(f"[PIIGuard] Не удалось загрузить session_state для {session_id}: {e}")

        return cls(enabled=enabled, client_name=client_name, extra_phones=extra_phones)

    def register_client_name(self, name: str) -> None:
        clean = str(name or "").strip()
        if not clean or len(clean) < 2 or clean.lower() in _GENERIC_NAME_STOPWORDS:
            return
        if not self._client_name:
            self._client_name = clean
        self._reverse_map["[CLIENT_NAME]"] = self._client_name

    def register_phone(self, raw_phone: str) -> str:
        clean = str(raw_phone or "").strip()
        if not clean:
            return clean
        if clean in self._forward_map:
            return self._forward_map[clean]

        digits = re.sub(r"\D", "", clean)
        for existing_raw, token in self._forward_map.items():
            if token.startswith("[PHONE_") and re.sub(r"\D", "", existing_raw) == digits and digits:
                self._forward_map[clean] = token
                return token

        self._phone_counter += 1
        token = f"[PHONE_{self._phone_counter}]"
        masked_token = f"[PHONE_MASKED_{self._phone_counter}]"
        self._forward_map[clean] = token
        self._reverse_map[token] = clean
        masked_display = format_masked_phone(clean)
        if masked_display:
            self._masked_phone_map[token] = masked_display
            self._masked_phone_map[masked_token] = masked_display
        return token

    def register_email(self, raw_email: str) -> str:
        clean = str(raw_email or "").strip()
        if not clean:
            return clean
        if clean in self._forward_map:
            return self._forward_map[clean]
        self._email_counter += 1
        token = f"[EMAIL_{self._email_counter}]"
        self._forward_map[clean] = token
        self._reverse_map[token] = clean
        return token

    def mask_text(self, text: str) -> str:
        """Маскирует ПДн в строке перед отправкой в зарубежную LLM."""
        if not self.enabled or not text:
            return text

        masked = text

        # 1. Явные метки имени (Имя: ..., Имя контакта: ..., ФИО: ...)
        def _replace_name_label(match: re.Match) -> str:
            prefix, val = match.group(1), match.group(2).strip()
            if not val or val.lower() in _GENERIC_NAME_STOPWORDS or val.startswith("["):
                return match.group(0)
            self.register_client_name(val)
            return f"{prefix}[CLIENT_NAME]"

        masked = NAME_LABEL_RE.sub(_replace_name_label, masked)

        # 2. Даты рождения по явной метке
        def _replace_birth_date(match: re.Match) -> str:
            prefix, val = match.group(1), match.group(2)
            self._reverse_map.setdefault("[BIRTH_DATE]", val)
            return f"{prefix}[BIRTH_DATE]"

        masked = BIRTH_DATE_LINE_RE.sub(_replace_birth_date, masked)

        # 3. Телефоны
        masked = PHONE_RE.sub(lambda m: self.register_phone(m.group(0)), masked)

        # 4. Email
        masked = EMAIL_RE.sub(lambda m: self.register_email(m.group(0)), masked)

        # 5. Зарегистрированное имя клиента в свободном тексте (если оно не совпадает с именем мастера)
        if self._client_name and self._client_name.lower() not in _STAFF_PROTECTED_NAMES:
            parts = [p for p in self._client_name.split() if len(p) >= 2 and p.lower() not in _STAFF_PROTECTED_NAMES]
            candidates = [self._client_name] + (parts if len(parts) > 1 else [])
            for cand in candidates:
                pattern = re.compile(rf"(?<![\w\[]){re.escape(cand)}(?![\w\]])", re.IGNORECASE)
                masked = pattern.sub("[CLIENT_NAME]", masked)

        return masked

    def mask_messages(self, messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Возвращает копию списка сообщений OpenAI-формата с замаскированными ПДн."""
        if not self.enabled or not messages:
            return messages
        result: List[Dict[str, Any]] = []
        for msg in messages:
            if not isinstance(msg, dict):
                result.append(msg)
                continue
            item = dict(msg)
            if isinstance(item.get("content"), str):
                item["content"] = self.mask_text(item["content"])
            if isinstance(item.get("text"), str):
                item["text"] = self.mask_text(item["text"])
            result.append(item)
        return result

    def append_phone_masking_guidance(self, messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Добавляет к системному сообщению инструкцию по безопасному использованию [PHONE_N] и [PHONE_MASKED_N]."""
        if not self.enabled or not messages:
            return messages
        has_phone_token = any(
            isinstance(m, dict) and "[PHONE_" in str(m.get("content") or m.get("text") or "")
            for m in messages
        )
        if not has_phone_token:
            return messages
        for msg in messages:
            if isinstance(msg, dict) and msg.get("role") == "system":
                if isinstance(msg.get("content"), str) and "[PHONE_MASKED_N]" not in msg["content"]:
                    msg["content"] += _PHONE_MASKING_GUIDANCE
                elif isinstance(msg.get("text"), str) and "[PHONE_MASKED_N]" not in msg["text"]:
                    msg["text"] += _PHONE_MASKING_GUIDANCE
                break
        return messages

    def unmask_text(self, text: str) -> str:
        """Восстанавливает реальные ПДн в ответе модели (включая [ORDER_JSON]), исправляя артефакты маскирования со звёздочками."""
        if not self.enabled or not text or not self._reverse_map:
            return text

        parts = _JSON_BLOCK_SPLIT_RE.split(text)
        for idx, segment in enumerate(parts):
            if not segment:
                continue
            is_json_block = idx % 2 == 1
            if is_json_block:
                for token, original in self._reverse_map.items():
                    if token in segment:
                        segment = segment.replace(token, original)
                    if token.startswith("[PHONE_"):
                        masked_tok = token.replace("[PHONE_", "[PHONE_MASKED_", 1)
                        if masked_tok in segment:
                            segment = segment.replace(masked_tok, original)
                parts[idx] = segment
                continue

            # Для обычного текста: сначала исправляем попытки модели приписать звёздочки/маску к [PHONE_N] или [PHONE_MASKED_N]
            for token, original in self._reverse_map.items():
                if not token.startswith("[PHONE_"):
                    continue
                masked_display = self._masked_phone_map.get(token) or format_masked_phone(original)
                if not masked_display:
                    continue
                masked_tok = token.replace("[PHONE_", "[PHONE_MASKED_", 1)
                for candidate_tok in (masked_tok, token):
                    esc_tok = re.escape(candidate_tok)
                    # Префикс со страной/кодом + маска (например: +7****[PHONE_1], +7 (***) ***-[PHONE_1], +7 (900) ***-[PHONE_1])
                    segment = re.sub(
                        rf"(?<!\d)(?:\+?7|8)(?:[\s\-\(\)]*\d{{1,3}})?[\s\-\(\)]*[*•xXхХ]{{2,}}(?:[\s\-\(\)]*[*•xXхХ]+)*[\s\-\(\)]*{esc_tok}",
                        masked_display,
                        segment,
                    )
                    # Префикс из 3+ звёздочек/маски без кода страны (например: ****[PHONE_1], (***) [PHONE_1]), не трогая **bold**
                    segment = re.sub(
                        rf"(?<![*•xXхХ])(?:\([*•xXхХ]{{2,}}\)|[*•xXхХ]{{3,}}|[•xXхХ]{{2,}})(?:[\s\-\(\)]*[*•xXхХ]+)*[\s\-\(\)]*{esc_tok}",
                        masked_display,
                        segment,
                    )
                    # Суффикс маски после токена (например: [PHONE_1]****)
                    segment = re.sub(
                        rf"{esc_tok}[\s\-\(\)]*(?:\([*•xXхХ]{{2,}}\)|[*•xXхХ]{{3,}}|[•xXхХ]{{2,}})(?:[\s\-\(\)]*[*•xXхХ]+)*",
                        masked_display,
                        segment,
                    )
                if masked_tok in segment:
                    segment = segment.replace(masked_tok, masked_display)

            for token, original in self._reverse_map.items():
                if token in segment:
                    segment = segment.replace(token, original)

            if self._phone_counter == 1 and "[PHONE_MASKED_1]" in self._masked_phone_map:
                single_masked = self._masked_phone_map["[PHONE_MASKED_1]"]
                segment = _LITERAL_PLACEHOLDER_MASK_RE.sub(single_masked, segment)

            parts[idx] = sanitize_masked_phones_in_text(segment)

        return "".join(parts)


def redact_pii(text: Any) -> str:
    """
    Необратимая редакция ПДн для телеметрии (Arize Phoenix) и логов.
    Заменяет телефоны, email и метки ФИО/даты рождения на обезличенные маркеры.
    """
    if text is None:
        return ""
    s = str(text)
    if not s:
        return s
    s = PHONE_RE.sub("[REDACTED_PHONE]", s)
    s = EMAIL_RE.sub("[REDACTED_EMAIL]", s)
    s = BIRTH_DATE_LINE_RE.sub(r"\1[REDACTED_DATE]", s)
    s = NAME_LABEL_RE.sub(r"\1[REDACTED_NAME]", s)
    return s


_SENSITIVE_DICT_KEYS = {
    "phone", "client_phone", "real_phone", "senderphonenumber", "caller", "caller_id",
    "caller_phone", "from_number", "called", "number", "email", "birth_date",
    "first_name", "last_name", "full_name", "client_name", "caller_name",
    "sendername", "sendercontactname", "username", "home_care", "notes",
}


def redact_dict_pii(data: Any, _depth: int = 0) -> Any:
    """Рекурсивно редактирует ПДн в словарях и списках для логов и OTel."""
    if _depth > 8:
        return "[REDACTED_DEPTH]"
    if isinstance(data, dict):
        cleaned: Dict[Any, Any] = {}
        for k, v in data.items():
            k_lower = str(k).lower().strip()
            if k_lower in _SENSITIVE_DICT_KEYS and v not in (None, "", []):
                cleaned[k] = "[REDACTED]"
            else:
                cleaned[k] = redact_dict_pii(v, _depth + 1)
        return cleaned
    if isinstance(data, list):
        return [redact_dict_pii(item, _depth + 1) for item in data]
    if isinstance(data, tuple):
        return tuple(redact_dict_pii(item, _depth + 1) for item in data)
    if isinstance(data, str):
        return redact_pii(data)
    return data


class PIIRedactionFilter(logging.Filter):
    """Фильтр Python logging, редактирующий ПДн в сообщениях до записи в поток/файл."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
            redacted = redact_pii(rendered)
            if redacted != rendered:
                record.msg = redacted
                record.args = None
        except Exception:
            pass
        return True


def install_pii_log_filter(target_logger: Optional[logging.Logger] = None) -> None:
    """Идемпотентно подключает PIIRedactionFilter к root-логгеру и его обработчикам."""
    root = target_logger or logging.getLogger()
    if not any(isinstance(f, PIIRedactionFilter) for f in root.filters):
        root.addFilter(PIIRedactionFilter())
    for handler in root.handlers:
        if not any(isinstance(f, PIIRedactionFilter) for f in handler.filters):
            handler.addFilter(PIIRedactionFilter())
