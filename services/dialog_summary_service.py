# -*- coding: utf-8 -*-
"""
services/dialog_summary_service.py — Генерация краткой и детальной AI-выжимки диалога для администраторов и мастеров через DeepSeek.

Используется при эскалации/переводе диалога на человека:
- Извлекает историю переписки с клиентом
- Генерирует конкретную выжимку (процедуры, страхи, цены, записи) через DeepSeek (deepseek-chat)
- Форматирует цитаты последних сообщений для контекста
- Имеет многоуровневый безопасный парсинг без падений на NoneType
"""

import logging
import os
import requests
from typing import List, Dict, Any, Tuple
from llm import clean_response_text

logger = logging.getLogger("ai_admin.summary")

def format_recent_dialog_context(
    history: List[Dict[str, Any]],
    current_user_msg: str = "",
    current_ai_reply: str = "",
    max_turns: int = 4
) -> str:
    """
    Форматирует последние несколько реплик диалога в компактный список для уведомления.
    Автоматически устраняет дублирование реплик, парных ходов и вырезает служебные теги.
    """
    all_turns: List[Tuple[str, str]] = []
    
    from llm import clean_response_text

    # 1. Собираем реплики из истории
    if history:
        for msg in history:
            role = msg.get("role", "")
            raw_t = msg.get("text") or msg.get("content") or ""
            txt = clean_response_text(str(raw_t)).strip() if raw_t is not None else ""
            if not txt or txt.startswith("<system_feedback>"):
                continue
            role_label = "Клиент" if role == "user" else "ИИ"
            all_turns.append((role_label, txt))
            
    # 2. Добавляем текущую пару (только если их еще нет в хвосте истории)
    c_user = clean_response_text(str(current_user_msg or "")).strip()
    c_ai = clean_response_text(str(current_ai_reply or "")).strip()

    tail_user_texts = [t[1] for t in all_turns[-2:] if t[0] == "Клиент"]
    if c_user and c_user not in tail_user_texts:
        all_turns.append(("Клиент", c_user))

    tail_ai_texts = [t[1] for t in all_turns[-2:] if t[0] == "ИИ"]
    if c_ai and c_ai not in tail_ai_texts:
        all_turns.append(("ИИ", c_ai))
        
    if not all_turns:
        return ""

    # 3. Дедупликация подряд идущих одинаковых сообщений
    deduped_turns: List[Tuple[str, str]] = []
    for r, t in all_turns:
        if deduped_turns and deduped_turns[-1] == (r, t):
            continue
        deduped_turns.append((r, t))
    all_turns = deduped_turns

    # 4. Дедупликация зацикленных пар ходов (Клиент + ИИ, Клиент + ИИ)
    if len(all_turns) >= 4 and all_turns[-4:-2] == all_turns[-2:]:
        all_turns = all_turns[:-2]
        
    # 5. Берем последние max_turns реплик
    recent = all_turns[-max_turns:]
    lines = []
    for role, text in recent:
        # Укорачиваем длинные реплики до 180 символов
        short_txt = text if len(text) <= 180 else (text[:177] + "...")
        lines.append(f"— <b>{role}:</b> «{short_txt}»")
        
    return "\n".join(lines)


def generate_handover_summary_deepseek(
    history: List[Dict[str, Any]],
    user_message: str = "",
    ai_reply: str = "",
    client_name: str = "Клиент",
    business_type: str = "gladkaya",
    timeout_sec: float = 9.0
) -> Tuple[str, str]:
    """
    Генерирует выжимку сути диалога через DeepSeek (2-3 конкретных предложения)
    с указанием процедур, цен, страхов и существующих записей.
    """
    u_msg = clean_response_text(str(user_message or "")).strip()
    a_reply = clean_response_text(str(ai_reply or "")).strip()
    c_name = str(client_name or "Клиент").strip()

    recent_dialog_formatted = format_recent_dialog_context(
        history=history,
        current_user_msg=u_msg,
        current_ai_reply=a_reply,
        max_turns=4
    )
    
    # 1. Если диалог совсем короткий (только 1 сообщение клиента типа "переведи на мастера")
    meaningful_user_messages = []
    for msg in (history or []):
        if msg.get("role") == "user":
            txt = str(msg.get("text") or msg.get("content") or "").strip()
            if txt and not txt.startswith("<system_feedback>"):
                meaningful_user_messages.append(txt)

    if u_msg and u_msg not in meaningful_user_messages:
        meaningful_user_messages.append(u_msg)
        
    if len(meaningful_user_messages) <= 1:
        single_msg = meaningful_user_messages[0] if meaningful_user_messages else u_msg
        return (
            f"Клиент сразу запросил живого специалиста/мастера: «{single_msg}». Диалог только начат.",
            recent_dialog_formatted
        )
        
    # 2. Формируем диалог для промпта DeepSeek (последние 14 реплик для полного контекста)
    dialog_turns_text = []
    for msg in (history or []):
        r = "Клиент" if msg.get("role") == "user" else "ИИ-ассистент"
        t = clean_response_text(str(msg.get("text") or msg.get("content") or "")).strip()
        if t and not t.startswith("<system_feedback>"):
            dialog_turns_text.append(f"{r}: {t}")
            
    if u_msg and (not dialog_turns_text or not dialog_turns_text[-1].endswith(u_msg)):
        dialog_turns_text.append(f"Клиент: {u_msg}")
    if a_reply and (not dialog_turns_text or not dialog_turns_text[-1].endswith(a_reply)):
        dialog_turns_text.append(f"ИИ-ассистент: {a_reply}")
        
    conversation_str = "\n".join(dialog_turns_text[-14:])
    
    # 3. Вызываем DeepSeek
    api_key = (os.getenv("DEEPSEEK_API_KEY", "") or os.getenv("AITUNNEL_API_KEY", "")).strip()
    api_url = os.getenv("DEEPSEEK_API_URL", "https://api.aitunnel.ru/v1/chat/completions").strip()
    
    # Для выжимки используем прямую chat-модель без потери токенов на reasoning
    model_name = os.getenv("DEEPSEEK_SUMMARY_MODEL", "deepseek-chat").strip()
    
    if not api_key or "your_" in api_key:
        logger.warning("[HandoverSummary] DEEPSEEK_API_KEY отсутствует, используем fallback-выжимку")
        return (
            f"Клиент обсуждает запись/консультацию. Последний запрос: «{u_msg}».",
            recent_dialog_formatted
        )
        
    system_prompt = (
        "Ты — старший администратор косметологической клиники / бьюти-сферы. "
        "Клиент общался с ботом и диалог передан мастеру/администратору. "
        "Составь конкретную и информативную выжимку для мастера (2-3 предложения): "
        "1. О каких конкретных процедурах, препаратах, страхах или вопросах цен шла речь (например: боится желтого пилинга, просит подешевле, аллергии)? "
        "2. Какие альтернативы и цены бот озвучил клиенту (например: Вакуумный RF 1600 ₽, BioRePeel 3000 ₽)? "
        "3. Есть ли уже оформленные записи на ближайшие дни и почему клиент захотел живого человека? "
        "ОБЯЗАТЕЛЬНО называй реальные названия процедур и цены! "
        "Пиши строго по фактам в третьем лице. Категорически запрещены пустые фразы типа 'клиент обсуждает услуги салона'."
    )
    
    user_prompt = (
        f"Имя клиента: {c_name}\n\n"
        f"История диалога:\n{conversation_str}\n\n"
        "Выжимка для мастера с указанием процедур, цен и причины перевода:"
    )
    
    payload = {
        "model": model_name,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ],
        "temperature": 0.2,
        "max_tokens": 400
    }
    
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json"
    }
    
    try:
        resp = requests.post(api_url, headers=headers, json=payload, timeout=timeout_sec)
        if resp.status_code == 200:
            data = resp.json()
            choices = data.get("choices", [])
            if choices:
                msg_dict = choices[0].get("message", {}) or {}
                raw_content = msg_dict.get("content")
                
                # Если content пуст (например, reasoning-модель), пробуем reasoning
                if not raw_content:
                    raw_content = msg_dict.get("reasoning") or msg_dict.get("reasoning_content")
                    
                if raw_content:
                    summary = str(raw_content).strip().strip("\"'«»")
                    if summary:
                        return summary, recent_dialog_formatted
        logger.warning(f"[HandoverSummary] DeepSeek API вернул {resp.status_code}: {resp.text[:150]}")
    except Exception as e:
        logger.warning(f"[HandoverSummary] Ошибка вызова DeepSeek для выжимки: {e}")
        
    # Детальный fallback, если сетевой запрос не удался
    fallback_summary = f"Клиент {c_name} запросил перевод на мастера. Последний вопрос: «{u_msg}»."
    return fallback_summary, recent_dialog_formatted
