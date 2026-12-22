# -*- coding: utf-8 -*-
"""
tests/test_protocolist.py — Тесты должности «Протоколист» платформы АИДА.
========================================================================
Проверяет извлечение поручений, генерацию протокола, экспорт в Markdown/Docx
и строгую изоляцию локального контура.
"""

import json
import os
import shutil
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from services.protocolist_service import (
    ActionItem,
    MeetingProtocol,
    export_protocol_to_file,
    export_protocol_to_markdown,
    generate_protocol_prompt,
    parse_protocol_json_from_llm,
    process_protocol_local,
)


class TestProtocolistService(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp(prefix="aida_protocol_test_")

    def tearDown(self):
        if os.path.exists(self.test_dir):
            shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_parse_protocol_json_with_code_fences(self):
        raw_output = """
Вот готовый протокол встречи:
```json
{
  "title": "Стратегическая планерка Q1",
  "date": "2026-11-28",
  "attendees": ["Иван Петров", "Анна Сергеева"],
  "agenda": ["Запуск AIDA Enterprise", "Аренда серверов"],
  "summary": "Обсудили масштабирование платформы.",
  "key_decisions": ["Утвердить запуск Протоколиста"],
  "action_items": [
    {
      "task": "Настроить локальный сервер Ollama",
      "assignee": "Иван",
      "deadline": "2026-12-01",
      "priority": "Высокий"
    }
  ],
  "next_meeting": "2026-12-05"
}
```
С уважением, АИДА.
"""
        parsed = parse_protocol_json_from_llm(raw_output)
        self.assertEqual(parsed["title"], "Стратегическая планерка Q1")
        self.assertEqual(len(parsed["action_items"]), 1)
        self.assertEqual(parsed["action_items"][0]["assignee"], "Иван")

        protocol = MeetingProtocol(**parsed)
        self.assertEqual(protocol.title, "Стратегическая планерка Q1")
        self.assertEqual(protocol.action_items[0].priority, "Высокий")

    def test_export_protocol_to_markdown(self):
        protocol = MeetingProtocol(
            title="Совет директоров",
            date="2026-11-28",
            attendees=["Генеральный директор", "Финансовый директор"],
            agenda=["Бюджет на ИИ-автоматизацию"],
            summary="Согласован годовой бюджет.",
            key_decisions=["Выделить средства на локальные сервера"],
            action_items=[
                ActionItem(
                    task="Закупить GPU RTX 4090 для локального Whisper",
                    assignee="IT-директор",
                    deadline="до 10.12.2026",
                    priority="Высокий",
                )
            ],
            next_meeting="2026-12-15 11:00",
        )

        md = export_protocol_to_markdown(protocol)
        self.assertIn("# 🏛️ ПРОТОКОЛ СОВЕЩАНИЯ: СОВЕТ ДИРЕКТОРОВ", md)
        self.assertIn("Закупить GPU RTX 4090", md)
        self.assertIn("IT-директор", md)
        self.assertIn("до 10.12.2026", md)

    def test_export_protocol_to_file(self):
        protocol = MeetingProtocol(
            title="Тестовая встреча",
            action_items=[
                ActionItem(task="Проверить экспорт файлов", assignee="Тестировщик")
            ],
        )

        paths = export_protocol_to_file(protocol, target_dir=self.test_dir)
        self.assertIn("markdown", paths)
        self.assertTrue(os.path.exists(paths["markdown"]))
        with open(paths["markdown"], "r", encoding="utf-8") as f:
            content = f.read()
            self.assertIn("Проверить экспорт файлов", content)

    def test_generate_protocol_prompt(self):
        prompt = generate_protocol_prompt(
            transcript="Иван: Нам нужно сдать проект вовремя. Анна: Я беру документацию.",
            meeting_title="Синхронизация разработки",
            attendees=["Иван", "Анна"],
        )
        self.assertIn("Синхронизация разработки", prompt)
        self.assertIn("Иван, Анна", prompt)
        self.assertIn("СТРОГО в формате JSON", prompt)

    @patch("httpx.Client.post")
    def test_process_protocol_local_mocked(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "title": "Локальное совещание",
                                "date": "2026-11-28",
                                "attendees": ["Директор"],
                                "agenda": ["Безопасность"],
                                "summary": "Обсудили 152-ФЗ.",
                                "key_decisions": ["Все локально"],
                                "action_items": [
                                    {
                                        "task": "Отключить облачные API",
                                        "assignee": "DevOps",
                                        "deadline": "сегодня",
                                        "priority": "Высокий",
                                    }
                                ],
                                "next_meeting": None,
                            }
                        )
                    }
                }
            ]
        }
        mock_post.return_value = mock_resp

        protocol = process_protocol_local(
            transcript="Стенограмма секретной встречи...",
            meeting_title="Локальное совещание",
            base_url="http://127.0.0.1:11434/v1",
            model="qwen2.5:14b-instruct",
        )

        self.assertEqual(protocol.title, "Локальное совещание")
        self.assertEqual(protocol.action_items[0].task, "Отключить облачные API")
        mock_post.assert_called_once()
        called_url = mock_post.call_args[0][0]
        self.assertEqual(called_url, "http://127.0.0.1:11434/v1/chat/completions")


if __name__ == "__main__":
    unittest.main()
