# -*- coding: utf-8 -*-
"""Генерация персонализированных шаблонов сообщений реактивации и подвалов (152-ФЗ/СТОП)."""

import logging
import re
from typing import Any, Dict, List, Tuple

from core.fio_utils import extract_first_name

logger = logging.getLogger("ai_admin")

STOP_OPT_OUT_FOOTER = "___\nЕсли вы отказываетесь получать сообщения, напишите СТОП"
_OPT_OUT_FOOTER_RE = re.compile(
    r"(?:отказываетесь\s+получать"
    r"|(?:напишите|отправьте|ответьте|пришлите|введите|слово|команд[ауы])\s*[«\"'—–:-]?\s*стоп(?:\b|[»\"'.,!])"
    r"|отпис(?:аться|ки|ка)\b.*\bстоп\b"
    r"|\bстоп\b.*отпис(?:аться|ки|ка))",
    re.IGNORECASE,
)


def load_salon_clients(business_type: str = "gladkaya") -> List[Dict[str, Any]]:
    """Парсит файлы клиентов из папок 'database/<business_type>/' или загружает из изолированной БД."""
    from services.campaign_manager import load_salon_clients as _load_clients

    return _load_clients(business_type=business_type)


def has_deposit(balance_str: str) -> bool:
    """Проверяет, есть ли у клиента реальный депозит (больше 0 рублей)."""
    s = balance_str.replace("р.", "").strip()
    cleaned = ""
    for char in s:
        if char.isdigit():
            cleaned += char
        elif char in (",", "."):
            cleaned += "."
    try:
        return float(cleaned) > 0.0
    except ValueError:
        return False


def get_client_cosmetic_data(client: dict) -> Tuple[str, str, str]:
    """Возвращает данные о последнем креме, рекомендуемом креме и последней процедуре клиента."""
    name = client.get("name", "")
    phone = client.get("phone", "")
    seed_str = f"{name}_{phone}"

    creams = [
        "Увлажняющий крем с гиалуроновой кислотой",
        "Восстанавливающий ночной крем Lipikar",
        "Защитный крем с пептидами и ниацинамидом",
        "Омолаживающий крем с ретинолом",
        "Успокаивающий флюид для чувствительной кожи",
    ]
    next_creams = [
        "Солнцезащитный крем SPF 50+ с эффектом сияния",
        "Увлажняющая сыворотка с витамином C",
        "Интенсивная маска-крем с церамидами",
        "Антиоксидантный крем для кожи вокруг глаз",
        "Питательный эликсир с липидным комплексом",
    ]
    procedures = [
        "Ультразвуковая чистка лица",
        "Комбинированная чистка и всесезонный пилинг BioRePeel",
        "Биоревитализация лица",
        "РФ-лифтинг и омоложение",
        "Комплексный уход за кожей лица",
        "Микротоковая терапия",
    ]

    idx = sum(ord(c) for c in seed_str) if seed_str else 0
    last_cream = client.get("last_cream") or creams[idx % len(creams)]
    suggested_cream = client.get("suggested_cream") or next_creams[(idx + 1) % len(next_creams)]

    prev = client.get("last_procedure") or client.get("previous_service") or ""
    if not prev or prev in ("Косметология / Уход за кожей", "Маникюр / Стрижка", "Маникюр"):
        last_procedure = procedures[idx % len(procedures)]
    else:
        last_procedure = prev

    return last_cream, suggested_cream, last_procedure


def _has_opt_out_footer(text: str) -> bool:
    """Проверяет, содержит ли текст уже инструкцию отписки со словом СТОП."""
    return bool(text and _OPT_OUT_FOOTER_RE.search(text))


def _get_tenant_footer_parts(b_type: str) -> Tuple[str, str, str]:
    b_low = (b_type or "gladkaya").lower().strip()
    if b_low in ("test", "test_max", "alexandra_rehearsal"):
        return (
            "📩 Записаться или задать вопрос можно прямо в ответном сообщении! ☝🏼",
            "📍 Кабинет эстетической косметологии (тестовый контур)",
            STOP_OPT_OUT_FOOTER,
        )
    if b_low in ("gladkaya", "cosmetology", "default", ""):
        return (
            "📩 Записаться или задать вопрос можно прямо в ответном сообщении! ☝🏼",
            "📍 ИП Гладкая | Косметология & Уход за кожей",
            STOP_OPT_OUT_FOOTER,
        )
    try:
        from core.tenant import get_tenant_config

        cfg = get_tenant_config(b_low)
        display_name = str(cfg.get("display_name") or b_low).strip()
        addr = str(cfg.get("cabinet_address") or "").strip()
        contact_line = f"📍 {display_name} | {addr}" if addr else f"📍 {display_name}"
    except Exception:
        contact_line = f"📍 {b_low}"
    return (
        "📩 Записаться или задать вопрос можно прямо в ответном сообщении! ☝🏼",
        contact_line,
        STOP_OPT_OUT_FOOTER,
    )


def _get_tenant_contact_footer(b_type: str) -> str:
    cta_line, contact_line, stop_line = _get_tenant_footer_parts(b_type)
    return f"{cta_line}\n\n{contact_line}\n{stop_line}"


def _append_missing_footer_parts(text: str, b_type: str) -> str:
    """Дописывает недостающие части подвала (контакты и СТОП) без навязывания чужого CTA."""
    _, contact_line, stop_line = _get_tenant_footer_parts(b_type)
    has_contact = "📍" in text
    has_stop = _has_opt_out_footer(text)

    bottom_lines = []
    if not has_contact:
        bottom_lines.append(contact_line)
    if not has_stop:
        bottom_lines.append(stop_line)

    if bottom_lines:
        return text.rstrip() + "\n\n" + "\n".join(bottom_lines)
    return text


def _generate_default_salon_message(
    b_type: str,
    name: str,
    balance: str,
    contact_footer: str,
    client_message: str = None,
) -> str:
    if client_message:
        if contact_footer:
            return _append_missing_footer_parts(client_message, b_type).strip()
        return client_message.strip()

    base_greeting = f"Здравствуйте, {name}! 🌸\n\n" if name else "Здравствуйте! 🌸\n\n"
    deposit_reminder = ""
    if has_deposit(balance):
        deposit_reminder = f"💡 Кстати! У вас на балансе есть {balance}. Вы можете использовать их при оплате услуг или косметики! 🥰\n\n"

    if b_type in ("test", "test_max", "alexandra_rehearsal"):
        body = (
            "Меня зовут Владимир, я виртуальный ассистент (ИИ-помощник) косметолога Александры. "
            "Заметил, что мы давно не виделись — подскажите, как сейчас чувствует себя кожа, всё ли комфортно с домашним уходом? 🌿\n\n"
            "Если появятся вопросы по уходу или захочется что-то освежить — напишите, я на связи и с радостью помогу!\n\n"
        )
    elif b_type in ("gladkaya", "cosmetology", "default", ""):
        body = (
            "Это администратор кабинета эстетической косметологии. "
            "Надеемся, после прошлого визита кожа чувствует себя комфортно! 🌸\n\n"
            "Если вы планируете плановый уход или хотите обновить домашние средства в этом месяце, "
            "с радостью подскажем удобные свободные окошки или поможем с подбором. ✨\n\n"
        )
    else:
        body = (
            "Давно не виделись — надеемся, вы чувствуете себя прекрасно! 🌿\n\n"
            "Если появятся вопросы по уходу или захочется подобрать удобное время для визита — "
            "просто напишите в ответном сообщении.\n\n"
        )
    return (base_greeting + body + deposit_reminder + contact_footer).strip()


def _generate_legacy_code_salon_message(
    prompt_lower: str,
    name: str,
    balance: str,
    last_cream: str,
    suggested_cream: str,
    last_procedure: str,
    contact_footer: str,
) -> str:
    base_greeting = f"Здравствуйте, {name}! 🌸\n\n" if name else "Здравствуйте! 🌸\n\n"
    deposit_reminder = ""
    if has_deposit(balance):
        deposit_reminder = f"💡 Кстати! У вас на балансе есть {balance}. Вы можете использовать их при оплате услуг или косметики! 🥰\n\n"

    if prompt_lower in ("cream", "deposit"):
        body = (
            f"Подскажите, пожалуйста, как ваш крем ({last_cream})? Не закончился ли еще флакончик? 🥰\n\n"
            f"Кстати, сейчас для домашнего ухода отлично подойдет наше новое средство — {suggested_cream}. "
            "Оно идеально дополняет ваш уход и помогает сохранять результат гладкой и свежей кожи! ✨\n\n"
        )
    elif prompt_lower in ("procedure", "discount"):
        body = (
            f"Прошло уже некоторое время с вашей последней процедуры — «{last_procedure}». 💆‍♀️\n\n"
            "Чтобы сохранить отличный эффект, упругость и здоровье кожи, рекомендуем повторить процедуру! 🥰\n\n"
            "У нас есть свободные окошки на этой неделе. Подберем для вас удобное время?\n\n"
        )
    else:
        body = (
            "Специальное предложение! 🔥\n\n"
            "🍀 Скидка 15% на комплексный уход за кожей лица при записи в этом месяце! 🌸\n"
            "🍀 Подбор домашнего ухода и консультация в ПОДАРОК! 🎁\n"
            "🍀 При записи вдвоем — дополнительный бонус для каждой! 👯‍♀️\n\n"
        )
    return (base_greeting + body + deposit_reminder + contact_footer).strip()


def _substitute_salon_template_vars(
    user_text: str,
    client: dict,
    name: str,
    balance: str,
    last_cream: str,
    suggested_cream: str,
    last_procedure: str,
    prev_service: str,
) -> str:
    client_name_val = name if name else ""
    vars_map = {
        "{имя}": client_name_val,
        "{Имя}": client_name_val,
        "{name}": client_name_val,
        "{Name}": client_name_val,
        "{NAME}": client_name_val,
        "{{имя}}": client_name_val,
        "{{name}}": client_name_val,
        "{клиент}": client_name_val or "дорогой клиент",
        "{client}": client_name_val or "клиент",
        "{баланс}": balance,
        "{Баланс}": balance,
        "{balance}": balance,
        "{процедура}": last_procedure or prev_service or "процедура",
        "{procedure}": last_procedure or prev_service or "процедура",
        "{услуга}": last_procedure or prev_service or "процедура",
        "{service}": last_procedure or prev_service or "процедура",
        "{крем}": suggested_cream or last_cream or "домашний уход",
        "{cream}": suggested_cream or last_cream or "домашний уход",
        "{рекомендованный_крем}": suggested_cream or "крем для домашнего ухода",
        "{прошлый_крем}": last_cream or "домашний уход",
        "{last_cream}": last_cream or "домашний уход",
        "{телефон}": client.get("phone", ""),
        "{phone}": client.get("phone", ""),
    }

    text = user_text
    for tag, val in vars_map.items():
        if tag in text:
            if tag in ("{имя}", "{Имя}", "{name}", "{Name}", "{NAME}", "{{имя}}", "{{name}}") and not val:
                text = text.replace(f", {tag}", "").replace(f",{tag}", "").replace(f" {tag}", "").replace(tag, "")
            else:
                text = text.replace(tag, str(val))
    return text


def _apply_salon_greeting_and_extras(
    text: str,
    user_text: str,
    name: str,
    balance: str,
    include_footer: bool,
    contact_footer: str,
    b_type: str = "gladkaya",
) -> str:
    has_explicit_name = any(tag in user_text for tag in ("{имя}", "{Имя}", "{name}", "{Name}", "{NAME}", "{{имя}}", "{{name}}"))
    if not has_explicit_name:
        greeting_pattern = r"^(здравствуйте|добрый день|добрый вечер|доброе утро|привет|доброго времени суток)[!.,\s]*"
        match = re.match(greeting_pattern, text, flags=re.IGNORECASE)
        if match:
            orig_greet = match.group(1)
            punct = "!" if "!" in match.group(0) else "."
            if name:
                text = re.sub(greeting_pattern, f"{orig_greet}, {name}{punct} ", text, count=1, flags=re.IGNORECASE)
            else:
                text = re.sub(greeting_pattern, f"{orig_greet}{punct} ", text, count=1, flags=re.IGNORECASE)
        elif not text.lower().startswith(("уважаем", "дорог", "здравствуй", "привет", "добр")):
            text = (f"Здравствуйте, {name}! 🌸\n\n" if name else "Здравствуйте! 🌸\n\n") + text

    if has_deposit(balance) and "{баланс}" not in user_text and "{balance}" not in user_text:
        if "баланс" not in text.lower() and "депозит" not in text.lower():
            text += f"\n\n💡 Кстати! У вас на балансе есть {balance}. Вы можете использовать их при оплате услуг или косметики! 🥰"

    if include_footer:
        text = _append_missing_footer_parts(text, b_type)

    return text.strip()


def generate_personalized_message_salon(
    client: dict,
    prompt: str = "",
    business_type: str = "gladkaya",
    raw_mode: bool = False,
    include_footer: bool = True,
    include_name: bool = True,
) -> str:
    """Генерирует персональное сообщение для рассылки на основе тенанта."""
    b_type = (business_type or "gladkaya").lower()
    raw_extracted_name = extract_first_name(client.get("name", ""))
    if isinstance(client, dict):
        client["first_name"] = raw_extracted_name
    name = raw_extracted_name if include_name else ""
    balance = client.get("balance", "Депозит: 0,00 р.")
    last_cream, suggested_cream, last_procedure = get_client_cosmetic_data(client)
    prev_service = client.get("previous_service") or last_procedure

    contact_footer = _get_tenant_contact_footer(b_type)
    effective_footer = contact_footer if (include_footer and not raw_mode) else ""
    user_text = (prompt or "").strip()

    if not user_text:
        return _generate_default_salon_message(b_type, name, balance, effective_footer, client.get("message"))

    prompt_lower = user_text.lower()
    if prompt_lower in ("promo", "cream", "procedure", "july", "deposit", "discount"):
        return _generate_legacy_code_salon_message(
            prompt_lower, name, balance, last_cream, suggested_cream, last_procedure, effective_footer
        )

    text = _substitute_salon_template_vars(
        user_text, client, name, balance, last_cream, suggested_cream, last_procedure, prev_service
    )

    if raw_mode:
        return text.strip()

    return _apply_salon_greeting_and_extras(text, user_text, name, balance, include_footer, contact_footer, b_type=b_type)
