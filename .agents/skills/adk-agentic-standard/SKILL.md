---
name: adk-agentic-standard
description: >-
  Аудит, модернизация и приведение любого проекта ИИ-агентов к промышленному стандарту Google ADK (Agent Development Kit)
  и AEBOP™ (Agentic Engineering Body of Practices). Используйте этот навык, когда нужно "проверить проект на соответствие стандарту ADK",
  "провести прожарку архитектуры агента", "внедрить ADK Tool Contracts и Callbacks", "настроить Quality Flywheel эвалы" или "стандартизировать ИИ-агента".
---

# Skill: ADK & AEBOP™ Agentic Engineering Standard

Инструкция и руководство по аудиту, «прожарке» и приведению любого проекта ИИ-агента к промышленному стандарту **Google ADK** и **AEBOP™**.

---

## 🎯 Быстрый запуск аудита и прожарки

Когда нужно провести ревью или аудит проекта:
1. Оценить проект по 6 доменам стандарта (Таблица аудита).
2. Выявить слабые места (парсинг текста вместо Function Calling, отсутствие Callbacks/Guardrails, смешивание памяти).
3. Применить шаблоны `core/tools.py`, `core/adk_callbacks.py`, `core/adk_runtime.py`.
4. Прогнать автоматические тесты `tests/eval/` и зафиксировать рост соответствия в %.

---

## 🏛️ 6 столпов стандарта Agentic Engineering

| Домен | Что проверяется | Требование стандарта |
| :--- | :--- | :--- |
| **1. Cognition Loops** | Циклы рассуждений | Детерминированный цикл мышления агента (`ADKAgentRunner`) с контролем остановок. |
| **2. Guardrails & Callbacks** | Безопасность до/после действий | Хуки `before_tool_callback` (санация, нормализация, pre-flight) и Approval Gates. |
| **3. Tool Contracts** | Контракты инструментов | 100% типизация через Pydantic. Запрет на regex-парсинг действий из текста. |
| **4. State & Memory** | Память и контекст | Разделение истории (`Session`) и переменных состояния (`State`). |
| **5. Observability** | Наблюдаемость | Атомарные `Event` и OpenTelemetry/OpenInference трейсы для каждого вызова тула. |
| **6. Quality Flywheel** | Оценка качества | Golden Datasets + блокировка деплоя при регрессиях (Quality Gate >= 95%). |

---

## 🛠️ Готовые шаблоны файлов для копирования в новые проекты

* `core/tools.py` — типизированные Pydantic Function Declarations.
* `core/adk_callbacks.py` — хуки `before_tool_callback` и `after_tool_callback`.
* `core/adk_runtime.py` — исполнитель цикла мышления агента.
* `tests/test_adk_components.py` — юнит-тесты тулов и гардов.
* `tests/test_adk_integration.py` — интеграционные тесты диалогового пайплайна.
