# -*- coding: utf-8 -*-
"""
Универсальный канальный адаптер форматирования сообщений (Omnichannel Message Formatter).
Преобразует канонический Markdown от LLM в нативный формат каждого мессенджера:
- MAX: HTML-разметка (<b>жирный</b>, <i>курсив</i>, <code>код</code>) с экранированием.
- Telegram: HTML-разметка (<b>жирный</b>, <i>курсив</i>, <code>код</code>, <a>ссылки</a>).
- WhatsApp: Нативный WhatsApp-синтаксис (*жирный*, _курсив_, ~зачеркнутый~, ```код```) с зачисткой HTML-тегов.
"""

import re
from typing import Optional

_MASKED_PHONE_DISPLAY_RE = re.compile(
    r"(?<!\d)(?:\+?7|8)[\s\-\(]*(?:\d{3}[\s\-\)]*)?(?:\([*•]{2,}\)|[*•]{2,})(?:[\s\-\(\)]*[*•]{2,})*[\s\-]*(?:[xXхХ\d]{2,4}(?:[\s\-]*[xXхХ\d]{2})?|\*{2}(?:[\s\-]+\*{2})?)"
)


def markdown_to_html(text: str) -> str:
    """
    Преобразует Markdown в валидный HTML для Telegram Bot API и MAX Bot API.
    Сохраняет существующие безопасные HTML-теги, экранирует прочие символы <, > и &.
    """
    if not text:
        return ""

    tag_pattern = re.compile(
        r"<\/?(?:b|strong|i|em|u|ins|s|strike|del|span|tg-spoiler|a|code|pre|blockquote)(?:\s+[^>]+)?/?>",
        re.IGNORECASE
    )

    placeholders = []
    def tag_replacer(match):
        placeholders.append(match.group(0))
        return f"HTMLTAGPLACEHOLDER{len(placeholders) - 1}XYZ"

    # Сохраняем уже существующие валидные HTML-теги
    text_with_placeholders = tag_pattern.sub(tag_replacer, text)

    # Экранируем спецсимволы в оставшемся тексте
    escaped_text = text_with_placeholders.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    # Преобразуем Markdown разметку в HTML
    # Блоки кода (```) и инлайн-код (`code`) защищаем первыми
    code_placeholders = []
    def _save_code_or_link(html_fragment: str) -> str:
        code_placeholders.append(html_fragment)
        return f"HTMLFRAGPLACEHOLDER{len(code_placeholders) - 1}XYZ"

    escaped_text = re.compile(r"```(?:[a-zA-Z]*\n)?(.*?)```", re.DOTALL).sub(
        lambda m: _save_code_or_link(f"<pre>{m.group(1)}</pre>"),
        escaped_text,
    )
    escaped_text = re.compile(r"`([^`\n]+)`").sub(
        lambda m: _save_code_or_link(f"<code>{m.group(1)}</code>"),
        escaped_text,
    )
    # Ссылки ([text](url)) и голые URL защищаем ДО замены *, __, ~~, чтобы URL с snake_case/тильдами не бились!
    escaped_text = re.compile(r"\[([^\]\n]+)\]\(([^)\n]+)\)").sub(
        lambda m: _save_code_or_link(f'<a href="{m.group(2)}">{m.group(1)}</a>'),
        escaped_text,
    )
    escaped_text = re.compile(r"https?://[^\s<>()]+").sub(
        lambda m: _save_code_or_link(m.group(0)),
        escaped_text,
    )
    # Защищаем замаскированные номера телефонов (+7 (***) ***-29-82, +7******2982), чтобы звездочки маски не превращались в <b>/<i>
    escaped_text = _MASKED_PHONE_DISPLAY_RE.sub(
        lambda m: _save_code_or_link(m.group(0)),
        escaped_text,
    )
    # Жирный (**text**)
    escaped_text = re.compile(r"\*\*(?=\S)([^\n*]+?)(?<=\S)\*\*").sub(r"<b>\1</b>", escaped_text)
    # Курсив (*text*)
    escaped_text = re.compile(r"\*(?=\S)([^\n*]+?)(?<=\S)\*").sub(r"<i>\1</i>", escaped_text)
    # Подчеркивание (__text__)
    escaped_text = re.compile(r"__(?=\S)([^\n_]+?)(?<=\S)__").sub(r"<u>\1</u>", escaped_text)
    # Зачеркивание (~~text~~)
    escaped_text = re.compile(r"~~(?=\S)([^\n~]+?)(?<=\S)~~").sub(r"<s>\1</s>", escaped_text)

    for i, frag in enumerate(code_placeholders):
        escaped_text = escaped_text.replace(f"HTMLFRAGPLACEHOLDER{i}XYZ", frag)

    # Восстанавливаем оригинальные HTML-теги из плейсхолдеров
    for i, original_tag in enumerate(placeholders):
        escaped_text = escaped_text.replace(f"HTMLTAGPLACEHOLDER{i}XYZ", original_tag)

    return escaped_text


def markdown_to_whatsapp(text: str) -> str:
    """
    Конвертирует стандартный Markdown в нативную разметку WhatsApp:
    - **жирный** -> *жирный*
    - ~~зачеркнутый~~ -> ~зачеркнутый~
    - Зачищает случайные HTML-теги (<b>, </b>, <i> и т.д.), которые WhatsApp не умеет отображать.
    """
    if not text:
        return ""

    # Защищаем замаскированные номера телефонов (+7 (***) ***-29-82 и т.д.) от преобразования ** -> *
    masked_phones = []
    def _save_masked_phone(match: re.Match) -> str:
        masked_phones.append(match.group(0))
        return f"WAMASKEDPHONE{len(masked_phones) - 1}XYZ"

    # Сначала преобразуем HTML-теги (если они есть) в нативный WhatsApp
    clean = re.sub(r"<\/?(?:b|strong)>", "*", text)
    clean = re.sub(r"<\/?(?:i|em)>", "_", clean)
    clean = re.sub(r"<\/?(?:s|strike|del)>", "~", clean)
    # Удаляем прочие неподдерживаемые HTML-теги
    clean = re.sub(r"<[^>]+>", "", clean)

    clean = _MASKED_PHONE_DISPLAY_RE.sub(_save_masked_phone, clean)

    # Преобразуем двойные звездочки Markdown в одинарные для WhatsApp
    clean = re.sub(r"\*\*(?=\S)([^\n*]+?)(?<=\S)\*\*", r"*\1*", clean)
    # Зачеркивание Markdown (~~text~~ -> ~text~)
    clean = re.sub(r"~~(?=\S)([^\n~]+?)(?<=\S)~~", r"~\1~", clean)

    for i, mp in enumerate(masked_phones):
        clean = clean.replace(f"WAMASKEDPHONE{i}XYZ", mp)

    return clean


def strip_all_formatting(text: str) -> str:
    """
    Полностью удаляет все теги разметки (HTML и Markdown), возвращая чистый текст.
    Используется для fallback-отправки при ошибках разметки.
    """
    if not text:
        return ""
    masked_phones = []
    def _save_masked_phone(match: re.Match) -> str:
        masked_phones.append(match.group(0))
        return f"STRIPMASKEDPHONE{len(masked_phones) - 1}XYZ"

    # Удаляем HTML-теги
    clean = re.sub(r"<[^>]+>", "", text)
    clean = _MASKED_PHONE_DISPLAY_RE.sub(_save_masked_phone, clean)
    # Удаляем звёздочки Markdown
    clean = re.sub(r"\*{1,3}([^*\n]+?)\*{1,3}", r"\1", clean)
    # Удаляем подчеркивания и зачеркивания
    clean = re.sub(r"__(?=\S)([^\n_]+?)(?<=\S)__", r"\1", clean)
    clean = re.sub(r"~~(?=\S)([^\n~]+?)(?<=\S)~~", r"\1", clean)
    # Удаляем бэктики кода
    clean = re.sub(r"`{1,3}([^`\n]+?)`{1,3}", r"\1", clean)
    for i, mp in enumerate(masked_phones):
        clean = clean.replace(f"STRIPMASKEDPHONE{i}XYZ", mp)
    return clean.strip()
