# 🛎️ Должность: Цифровой Ресепшионист (Digital Receptionist)

> **Статус**: Активная производственная должность  
> **Исполнитель**: Платформа АИДА (AI Dynamic Administrator)  
> **Среда исполнения (Runtime)**: ☁️ Cloud (DeepSeek V4 Flash / Qwen Fallback через AI-Tunnel)  
> **Рабочие каналы**: MAX Bot API (`platform-api.max.ru`), WhatsApp Webhooks, виджет сайта, Telegram Bot

---

## 🎯 1. Цель должности и миссия
Мгновенный перехват 100% входящего холодного трафика 24/7 с рекламы, карт и социальных сетей. Первичная консультация клиентов, демонстрация интерактивного меню и прайс-листа, проверка свободных окон и бесшовная запись в CRM без риска блокировки номеров и овербукинга.

---

## 📋 2. Должностные инструкции (Скилы Ресепшиониста)

Каждая обязанность Ресепшиониста регламентирована отдельным стандартизированным скилом:

| Скилл | Назначение и триггер | Файл должностной инструкции |
| :--- | :--- | :--- |
| **🛎️ Onboarding & FAQ (24/7)** | Мгновенный отклик $\le 3$ сек, интерактивное меню, прайс и ответы на частые вопросы. | [`skills/inbound-onboarding-faq/SKILL.md`](file:///c:/Users/vanya/Antigravity%20Projects/Corporate/AI%20Admin/positions/receptionist/skills/inbound-onboarding-faq/SKILL.md) |
| **📅 Первичная бронь слота** | Квалификация нового лида, подбор 2–3 удобных слотов и фиксация брони в CRM. | [`skills/lead-intake-booking/SKILL.md`](file:///c:/Users/vanya/Antigravity%20Projects/Corporate/AI%20Admin/positions/receptionist/skills/lead-intake-booking/SKILL.md) |
| **🔄 Перенос и отмена записи** | Входящие запросы на сдвиг даты/времени визита или отмену с освобождением слота. | [`skills/reschedule-cancel/SKILL.md`](file:///c:/Users/vanya/Antigravity%20Projects/Corporate/AI%20Admin/positions/receptionist/skills/reschedule-cancel/SKILL.md) |
| **🛡️ Защита от спама и циклов** | Отсечение внешних ботов-автоответчиков, разрыв бесконечных циклов вежливости и флуда. | [`skills/anti-loop-spam/SKILL.md`](file:///c:/Users/vanya/Antigravity%20Projects/Corporate/AI%20Admin/positions/receptionist/skills/anti-loop-spam/SKILL.md) |

---

## 🛠️ 3. Используемые инструменты платформы (Tool Contracts)
* `check_schedule_slots` — проверка свободных окон мастера в реальном времени.
* `book_cabinet_appointment` — фиксация брони в локальной CRM или отраслевой системе.
* `cancel_appointment` — корректная отмена записи с освобождением слота в календаре.
* `kb_query` — семантический поиск по утвержденному прайсу и регламентам процедур.
* `request_human_handover` — передача диалога человеку при сложных клинических вопросах.

---

## 📊 4. KPI и метрики качества работы
* **Time-to-first-response:** $\le 3$ сек.
* **Конверсия холодного диалога в начатую запись:** $\ge 35\%$.
* **Точность расписания (отсутствие овербукинга):** $100\%$.
* **Соблюдение 152-ФЗ:** $100\%$ маскирование персональных данных перед отправкой в LLM.
