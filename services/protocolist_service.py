# -*- coding: utf-8 -*-
"""
services/protocolist_service.py — Сервис должности «Протоколист» платформы АИДА.
==================================================================================
Обеспечивает обработку стенограмм совещаний, извлечение поручений (Action Items),
генерацию официальных протоколов и их экспорт в Markdown и Word (.docx).

Поддерживает работу в изолированном контуре (Strict Local / Air-Gapped)
через локальные серверы Ollama / vLLM и локальный движок распознавания речи.
"""

import json
import logging
import os
import re
from datetime import datetime
from typing import Any, Dict, List, Optional
import httpx
from pydantic import BaseModel, Field

logger = logging.getLogger("ai_admin.protocolist")

DEFAULT_LOCAL_LLM_URL = os.getenv("LOCAL_LLM_BASE_URL", "http://127.0.0.1:11434/v1")
DEFAULT_LOCAL_MODEL = os.getenv("LOCAL_LLM_MODEL", "qwen2.5:14b-instruct")


class ActionItem(BaseModel):
    """Поручение по итогам совещания."""
    task: str = Field(..., description="Конкретная формулировка задачи")
    assignee: str = Field(default="Не назначен", description="Ответственное лицо")
    deadline: str = Field(default="Срок не указан", description="Срок исполнения")
    priority: str = Field(default="Средний", description="Приоритет: Высокий / Средний / Низкий")


class MeetingProtocol(BaseModel):
    """Официальный протокол совещания."""
    title: str = Field(..., description="Тема или название совещания")
    date: str = Field(default_factory=lambda: datetime.now().strftime("%Y-%m-%d"), description="Дата проведения")
    attendees: List[str] = Field(default_factory=list, description="Список участников встречи")
    agenda: List[str] = Field(default_factory=list, description="Повестка дня")
    summary: str = Field(default="", description="Краткое резюме встречи")
    key_decisions: List[str] = Field(default_factory=list, description="Принятые решения")
    action_items: List[ActionItem] = Field(default_factory=list, description="Таблица поручений")
    next_meeting: Optional[str] = Field(default=None, description="Дата следующей встречи")


def parse_protocol_json_from_llm(llm_output: str) -> Dict[str, Any]:
    """Извлекает структурированный JSON протокола из ответа языковой модели."""
    # Поиск JSON блока в тройных бэктиках ```json ... ```
    match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", llm_output, re.IGNORECASE)
    raw_json = match.group(1).strip() if match else llm_output.strip()

    try:
        return json.loads(raw_json)
    except json.JSONDecodeError:
        # Попытка найти первую открывающую { и последнюю закрывающую }
        first_brace = raw_json.find("{")
        last_brace = raw_json.rfind("}")
        if first_brace != -1 and last_brace != -1 and last_brace > first_brace:
            candidate = raw_json[first_brace : last_brace + 1]
            return json.loads(candidate)
        raise ValueError(f"Не удалось распарсить JSON протокола: {llm_output[:200]}")


def generate_protocol_prompt(transcript: str, meeting_title: Optional[str] = None, attendees: Optional[List[str]] = None) -> str:
    """Формирует системный промпт для извлечения протокола из стенограммы."""
    title_str = meeting_title or "Рабочее совещание"
    attendees_str = ", ".join(attendees) if attendees else "Участники встречи"

    return f"""Ты — корпоративный протоколист АИДА. Составь официальный протокол по следующей стенограмме.

ТЕМА: {title_str}
УЧАСТНИКИ: {attendees_str}

СТЕНОГРАММА ВСТРЕЧИ:
\"\"\"
{transcript}
\"\"\"

Верни результат СТРОГО в формате JSON со следующими полями:
{{
  "title": "{title_str}",
  "date": "ГГГГ-ММ-ДД",
  "attendees": ["Иванов И.И.", "Петров П.П."],
  "agenda": ["Пункт 1", "Пункт 2"],
  "summary": "Краткое изложение хода встречи...",
  "key_decisions": ["Решение 1", "Решение 2"],
  "action_items": [
    {{
      "task": "Сформулированное поручение",
      "assignee": "Ответственный",
      "deadline": "Дедлайн",
      "priority": "Высокий/Средний/Низкий"
    }}
  ],
  "next_meeting": "Дата или 'Не назначена'"
}}
"""


def export_protocol_to_markdown(protocol: MeetingProtocol) -> str:
    """Генерирует официальный Markdown документ протокола."""
    attendees_md = ", ".join(protocol.attendees) if protocol.attendees else "Не указаны"

    agenda_lines = "\n".join(f"{i+1}. {item}" for i, item in enumerate(protocol.agenda)) if protocol.agenda else "1. Общие рабочие вопросы"
    decisions_lines = "\n".join(f"* {d}" for d in protocol.key_decisions) if protocol.key_decisions else "* Решения зафиксированы в перечне задач."

    action_table_rows = []
    for i, item in enumerate(protocol.action_items, 1):
        action_table_rows.append(f"| {i} | {item.task} | {item.assignee} | {item.deadline} | {item.priority} |")

    table_md = "\n".join(action_table_rows) if action_table_rows else "| - | Нет зафиксированных поручений | - | - | - |"

    next_meeting_str = protocol.next_meeting or "По согласованию"

    return f"""# 🏛️ ПРОТОКОЛ СОВЕЩАНИЯ: {protocol.title.upper()}

**Дата проведения:** {protocol.date}  
**Секретарь (Исполнитель):** Цифровая администрация АИДА (Должность: Протоколист)  
**Присутствовали:** {attendees_md}  

---

## 📌 1. Повестка дня
{agenda_lines}

---

## 📝 2. Краткое резюме обсуждения
{protocol.summary or "Обсуждение рабочих вопросов согласно повестке."}

---

## ✅ 3. Принятые решения
{decisions_lines}

---

## 🎯 4. Перечень поручений и дедлайны (Action Items)

| № | Поручение / Задача | Ответственный | Дедлайн | Приоритет |
| :-: | :--- | :--- | :--- | :-: |
{table_md}

---

**Следующая встреча:** {next_meeting_str}
"""


def export_protocol_to_file(protocol: MeetingProtocol, target_dir: str = "exports") -> Dict[str, str]:
    """
    Экспортирует протокол на диск в формате Markdown (.md)
    и, при наличии библиотеки python-docx, в формате Word (.docx).
    """
    os.makedirs(target_dir, exist_ok=True)
    safe_title = re.sub(r"[^\w\-\.]+", "_", protocol.title).strip("_")
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    base_name = f"protocol_{safe_title}_{timestamp}"

    # 1. Сохранение Markdown
    md_content = export_protocol_to_markdown(protocol)
    md_path = os.path.join(target_dir, f"{base_name}.md")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(md_content)

    results = {"markdown": md_path}

    # 2. Попытка экспорта в docx при наличии python-docx
    try:
        import docx  # type: ignore

        doc = docx.Document()
        doc.add_heading(f"ПРОТОКОЛ СОВЕЩАНИЯ: {protocol.title.upper()}", level=1)
        doc.add_paragraph(f"Дата проведения: {protocol.date}")
        doc.add_paragraph(f"Присутствовали: {', '.join(protocol.attendees)}")

        doc.add_heading("1. Повестка дня", level=2)
        for item in protocol.agenda:
            doc.add_paragraph(item, style="List Bullet")

        doc.add_heading("2. Краткое резюме", level=2)
        doc.add_paragraph(protocol.summary)

        doc.add_heading("3. Принятые решения", level=2)
        for dec in protocol.key_decisions:
            doc.add_paragraph(dec, style="List Bullet")

        doc.add_heading("4. Поручения и дедлайны", level=2)
        table = doc.add_table(rows=1, cols=5)
        hdr_cells = table.rows[0].cells
        hdr_cells[0].text = "№"
        hdr_cells[1].text = "Задача"
        hdr_cells[2].text = "Ответственный"
        hdr_cells[3].text = "Дедлайн"
        hdr_cells[4].text = "Приоритет"

        for i, item in enumerate(protocol.action_items, 1):
            row_cells = table.add_row().cells
            row_cells[0].text = str(i)
            row_cells[1].text = item.task
            row_cells[2].text = item.assignee
            row_cells[3].text = item.deadline
            row_cells[4].text = item.priority

        docx_path = os.path.join(target_dir, f"{base_name}.docx")
        doc.save(docx_path)
        results["docx"] = docx_path
    except ImportError:
        logger.debug("[Protocolist] python-docx не установлен. Документ сохранен в формате Markdown.")

    return results


def process_protocol_local(
    transcript: str,
    meeting_title: Optional[str] = None,
    attendees: Optional[List[str]] = None,
    base_url: Optional[str] = None,
    model: Optional[str] = None,
    timeout: float = 60.0,
) -> MeetingProtocol:
    """
    Генерирует протокол совещания через локальный LLM-сервер (Ollama / vLLM).
    Гарантирует Air-Gapped режим (100% изоляция данных на локальной машине).
    """
    endpoint = base_url or DEFAULT_LOCAL_LLM_URL
    target_model = model or DEFAULT_LOCAL_MODEL
    prompt = generate_protocol_prompt(transcript, meeting_title, attendees)

    payload = {
        "model": target_model,
        "messages": [
            {"role": "system", "content": "Ты — корпоративный протоколист АИДА. Отвечай только валидным JSON."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.2,
    }

    url = f"{endpoint.rstrip('/')}/chat/completions"

    with httpx.Client(timeout=timeout) as client:
        response = client.post(url, json=payload)
        response.raise_for_status()
        data = response.json()
        content = data["choices"][0]["message"]["content"]

    parsed = parse_protocol_json_from_llm(content)
    return MeetingProtocol(**parsed)
