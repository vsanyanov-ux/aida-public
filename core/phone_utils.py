import re

def normalize_phone(phone: str) -> str:
    """
    Нормализует телефон в единый формат 7XXXXXXXXXX (11 цифр, начинается с 7).
    Корректно обрабатывает пустые строки, пробелы, скобки, дефисы, +7, 8 и т.д.
    """
    if not phone:
        return ""
    
    digits = re.sub(r"\D", "", str(phone).strip())
    
    if len(digits) == 11:
        if digits.startswith("8"):
            return "7" + digits[1:]
        if digits.startswith("7"):
            return digits
    elif len(digits) == 10:
        if digits.startswith("9"):
            return "7" + digits
        elif digits.startswith(("3", "4")):
            return "7" + digits
        # 10 цифр, начинающихся с 7 или 8 (например 7989112233 или 8989112233) — это неполный номер РФ!
        # Категорически запрещено приписывать спереди '7', превращая его в '77...' (несуществующий код)!
        return digits
    elif len(digits) > 11 and digits.startswith("7"):
        return digits
    
    return digits


DUMMY_PHONE_EXACT = {
    "79001112233", "79991112233", "79001234567", "79991234567", "79123456789",
    "79281234567", "79001110000", "79000000000", "79999999999", "79001111111",
    "79111111111", "79001231212", "79990000000", "79999990000", "70000000000",
    "71234567890", "79876543210",
}


def is_dummy_phone(phone: str) -> bool:
    """
    Проверяет, является ли номер телефона вымышленным/заглушечным/тестовым плейсхолдером
    (например, 79001112233, 79991234567, 70000000000 и т.д.).
    """
    if not phone:
        return True
        
    s = str(phone).strip()
    digits = re.sub(r"\D", "", s)
    if len(digits) == 11 and digits.startswith("8"):
        digits = "7" + digits[1:]
    elif len(digits) == 10:
        digits = "7" + digits
        
    if digits in DUMMY_PHONE_EXACT:
        return True
        
    if len(digits) == 11:
        # Все одинаковые цифры после кода страны (напр. 79999999999, 70000000000)
        if len(set(digits[1:])) <= 1 or len(set(digits[2:])) <= 1:
            return True
        # Типичные паттерны заглушек
        if "1112233" in digits or "1234567" in digits or "7654321" in digits or "000000" in digits:
            return True
            
    return False


def is_valid_phone(phone: str, allow_dummy: bool = False) -> bool:
    """
    Проверяет, является ли строка валидным реальным телефонным номером пользователя РФ/СНГ (11 цифр).
    Отсекает WhatsApp LID-идентификаторы (14+ цифр) и вымышленные номера-заглушки (79001112233 и т.д.).
    """
    if not phone:
        return False
        
    s = str(phone).strip()
    if "@lid" in s or s.endswith("@lid"):
        return False
        
    digits = re.sub(r"\D", "", s)
    
    # WhatsApp LID обычно длиннее 11 цифр (14-16 цифр)
    if len(digits) != 11:
        return False

    # 11-значный российский номер через 8 (например: 8 (900) 131-29-82 -> 79001312982)
    if digits.startswith("8") and digits[1] in ("9", "8", "3", "4"):
        digits = "7" + digits[1:]
        
    # Проверяем российские и СНГ телефонные префиксы (+7 9xx, +7 8xx, +7 3xx, +7 4xx, +7 7xx)
    if digits.startswith("77"):
        # В Казахстане коды операторов 70x, 74x, 77x, 71x-78x. Префикса 779 не существует!
        if digits.startswith("779"):
            return False
    elif not (digits.startswith("79") or digits.startswith("78") or digits.startswith("73") or digits.startswith("74")):
        return False
        
    if digits.startswith("75179"):
        return False
        
    if not allow_dummy and is_dummy_phone(digits):
        return False
        
    return True


def format_display_phone(real_phone: str = "", raw_chat_id: str = "") -> str:
    """
    Форматирует телефонный номер для красивого отображения в CRM и Telegram.
    Пример: 79001312982 -> +7 (900) 131-29-82.
    Если реального номера нет, форматирует chat_id (WhatsApp LID / Telegram ID).
    """
    if real_phone and is_valid_phone(real_phone, allow_dummy=True):
        p = normalize_phone(real_phone)
        if len(p) == 11 and p.startswith("7"):
            return f"+7 ({p[1:4]}) {p[4:7]}-{p[7:9]}-{p[9:11]}"
        return f"+{p}"
    
    if raw_chat_id:
        chat_str = str(raw_chat_id)
        if "@lid" in chat_str or chat_str.startswith("75179") or (chat_str.isdigit() and len(chat_str) >= 14):
            lid_num = chat_str.split("@")[0]
            return f"WhatsApp LID ({lid_num})"
        elif "@c.us" in chat_str:
            num = chat_str.split("@")[0]
            if is_valid_phone(num, allow_dummy=True):
                p = normalize_phone(num)
                return f"+7 ({p[1:4]}) {p[4:7]}-{p[7:9]}-{p[9:11]}"
            return f"WhatsApp (+{num})"
        elif str(raw_chat_id).isdigit() and len(str(raw_chat_id)) < 11:
            return f"Telegram ID ({raw_chat_id})"
        elif is_valid_phone(raw_chat_id, allow_dummy=True):
            p = normalize_phone(raw_chat_id)
            if len(p) == 11 and p.startswith("7"):
                return f"+7 ({p[1:4]}) {p[4:7]}-{p[7:9]}-{p[9:11]}"
            return f"+{p}"
            
    return "Не указан"


def get_phone_variants(phone: str) -> set[str]:
    """
    Генерирует множество всех возможных представлений телефонного номера
    для сопоставления записей в БД и CRM (79..., +79..., 89..., 9...).
    """
    if not phone:
        return set()
        
    raw = str(phone).strip()
    norm = normalize_phone(raw)
    variants = {raw}
    
    if norm:
        variants.add(norm)
        variants.add(f"+{norm}")
        if len(norm) == 11 and norm.startswith("7"):
            variants.add(f"8{norm[1:]}")
            variants.add(norm[1:])
            
    return variants


def clean_phones_from_text(text: str) -> list[str]:
    """
    Извлекает список нормализованных телефонных номеров (10-11 цифр) из сырого текста/ячейки.
    """
    if not text:
        return []
    found = re.findall(r'\b\d{10,11}\b', str(text))
    cleaned_list = []
    for rp in found:
        cleaned = normalize_phone(rp)
        if is_valid_phone(cleaned):
            cleaned_list.append(cleaned)
    return cleaned_list


def format_masked_phone(phone: str) -> str:
    """
    Форматирует телефонный номер с реальным маскированием средних цифр.
    Использует безопасный для Markdown-парсеров мессенджеров (MAX/Telegram/WhatsApp) символ '•':
    Пример: 79001312982 -> +7 (•••) •••-29-82.
    """
    if not phone:
        return ""
    digits = re.sub(r"\D", "", str(phone).strip())
    if not digits:
        return ""
    norm = normalize_phone(digits)
    if len(norm) == 11 and norm.startswith("7"):
        return f"+7 (•••) •••-{norm[7:9]}-{norm[9:11]}"
    if len(digits) >= 7:
        return f"+{digits[0]}{'•' * (len(digits) - 5)}{digits[-4:]}"
    return ""


_JSON_TAG_SEGMENT_RE = re.compile(
    r"(\\*\[\\*(?:ORDER|CANCEL)[-_](?:JSON|BOOKING)\\*\].*?\\*\[\\*\/\\*(?:ORDER|CANCEL)[-_](?:JSON|BOOKING)\\*\])",
    re.DOTALL | re.IGNORECASE,
)

_TRAILING_PHONE_DIGITS_RE = re.compile(
    r"((?:\+?7|8)?[\s\-\(\)]*\d{3}[\s\-\)\(]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2})$"
)

_MALFORMED_MASK_PREFIX_CC_RE = re.compile(
    r"(?<!\d)(?:\+?7|8)(?:[\s\-\(\)]*\d{1,3})?[\s\-\(\)]*[*•xXхХ]{2,}(?:[\s\-\(\)]*[*•xXхХ]+)*[\s\-\(\)]*"
    r"(?:\+?7|8)?[\s\-\(\)]*\d{3}[\s\-\)\(]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2}(?!\d)"
)

_MALFORMED_MASK_PREFIX_BARE_RE = re.compile(
    r"(?<![*•xXхХ])(?:\([*•xXхХ]{2,}\)|[*•xXхХ]{3,}|[•xXхХ]{2,})(?:[\s\-\(\)]*[*•xXхХ]+)*[\s\-\(\)]*"
    r"(?:\+?7|8)[\s\-\(\)]*\d{3}[\s\-\)\(]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2}(?!\d)"
)

_MALFORMED_MASK_SUFFIX_RE = re.compile(
    r"(?<!\d)(?:\+?7|8)[\s\-\(\)]*\d{3}[\s\-\)\(]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2}(?!\d)"
    r"[\s\-\(\)]*(?:\([*•xXхХ]{2,}\)|[*•xXхХ]{3,}|[•xXхХ]{2,})(?:[\s\-\(\)]*[*•xXхХ]+)*"
)


def _replace_malformed_phone_match(match: re.Match) -> str:
    full_match = match.group(0)
    tail_m = _TRAILING_PHONE_DIGITS_RE.search(full_match)
    if tail_m:
        masked = format_masked_phone(tail_m.group(1))
        if masked:
            return masked
    # Для суффиксной маски (телефон + ****)
    head_m = re.match(r"^((?:\+?7|8)[\s\-\(\)]*\d{3}[\s\-\)\(]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2})", full_match)
    if head_m:
        masked = format_masked_phone(head_m.group(1))
        if masked:
            return masked
    return full_match


def sanitize_masked_phones_in_text(text: str) -> str:
    """
    Исправляет артефакты маскирования телефонов (например, '+7****79001312982' -> '+7 (***) ***-29-82'),
    сохраняя нетронутыми служебные блоки [ORDER_JSON] / [CANCEL_JSON] и обычный жирный Markdown (**+7...**).
    """
    if not text or not isinstance(text, str):
        return text

    parts = _JSON_TAG_SEGMENT_RE.split(text)
    for idx in range(0, len(parts), 2):
        seg = parts[idx]
        if not seg:
            continue
        seg = _MALFORMED_MASK_PREFIX_CC_RE.sub(_replace_malformed_phone_match, seg)
        seg = _MALFORMED_MASK_PREFIX_BARE_RE.sub(_replace_malformed_phone_match, seg)
        seg = _MALFORMED_MASK_SUFFIX_RE.sub(_replace_malformed_phone_match, seg)
        parts[idx] = seg
    return "".join(parts)
