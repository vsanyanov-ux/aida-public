# 💼 Должность: Менеджер Заботы и LTV (Care Manager)

> **Статус**: Активная производственная должность  
> **Исполнитель**: Платформа АИДА (AI Dynamic Administrator)  
> **Среда исполнения (Runtime)**: ☁️ Cloud (DeepSeek V4 Flash / Qwen Fallback через AI-Tunnel)  
> **Рабочие каналы**: MAX Personal (PyMax Web/MTProto к личному номеру мастера), WhatsApp Business

---

## 🎯 1. Цель должности и миссия
Построение долгосрочных доверительных отношений с постоянной клиентской базой от лица мастера. Максимизация доходимости до визита, контроль постпроцедурного ухода, продажа домашней косметики и реактивация уснувших клиентов.

---

## 📋 2. Должностные инструкции (Скилы Менеджера Заботы)

Каждая обязанность Менеджера Заботы регламентирована отдельным стандартизированным скилом:

| Скилл | Назначение и триггер | Файл должностной инструкции |
| :--- | :--- | :--- |
| **⏰ Подтверждение визита ($T-24h$)** | Напоминание за сутки, подтверждение слота, перенос или отмена записи. | [`skills/reminder-t24/SKILL.md`](file:///c:/Users/vanya/Antigravity%20Projects/Corporate/AI%20Admin/positions/care_manager/skills/reminder-t24/SKILL.md) |
| **⭐ Сбор отзывов и NPS ($T+3h$)** | Оценка визита через 3 часа, привлечение 5★ отзывов на Яндекс/2ГИС, гашение негатива. | [`skills/nps-review-t3h/SKILL.md`](file:///c:/Users/vanya/Antigravity%20Projects/Corporate/AI%20Admin/positions/care_manager/skills/nps-review-t3h/SKILL.md) |
| **💆‍♀️ Контроль ухода ($T+48h$)** | Опрос о самочувствии кожи после чисток/пилингов, памятка восстановления, эскалация при осложнениях. | [`skills/postcare-t48/SKILL.md`](file:///c:/Users/vanya/Antigravity%20Projects/Corporate/AI%20Admin/positions/care_manager/skills/postcare-t48/SKILL.md) |
| **🔄 Запись по циклу ($T+21..28d$)** | Приглашение на плановый визит по циклу процедуры (маникюр, депиляция) до ухода в отток. | [`skills/cycle-rebook-t21d/SKILL.md`](file:///c:/Users/vanya/Antigravity%20Projects/Corporate/AI%20Admin/positions/care_manager/skills/cycle-rebook-t21d/SKILL.md) |
| **🧴 Расход косметики ($T+45d$)** | Заботливый контроль эффекта домашнего ухода, предложение дозаказа баночки к концу расчетного срока. | [`skills/refill-t45/SKILL.md`](file:///c:/Users/vanya/Antigravity%20Projects/Corporate/AI%20Admin/positions/care_manager/skills/refill-t45/SKILL.md) |
| **🎂 День рождения (Birthday)** | Персональное поздравление за 3–5 дней до ДР с подарочным бонусом от мастера. | [`skills/birthday-care/SKILL.md`](file:///c:/Users/vanya/Antigravity%20Projects/Corporate/AI%20Admin/positions/care_manager/skills/birthday-care/SKILL.md) |
| **💌 Реактивация базы (Win-back)** | Мягкое возвращение клиентов, не посещавших салон 45–90 дней, без шаблонного спама. | [`skills/winback-reactivation/SKILL.md`](file:///c:/Users/vanya/Antigravity%20Projects/Corporate/AI%20Admin/positions/care_manager/skills/winback-reactivation/SKILL.md) |
| **🛑 Автопауза & Handover** | Мгновенное отключение ИИ (`ai_paused = True`) при ручном перехвате мастером или запросе человека. | [`skills/human-autopause/SKILL.md`](file:///c:/Users/vanya/Antigravity%20Projects/Corporate/AI%20Admin/positions/care_manager/skills/human-autopause/SKILL.md) |

---

## 🛠️ 3. Используемые инструменты платформы (Tool Contracts)
* `tool_create_cosmetic_order` — оформление заказа на косметику и постановка на 45-дневный контроль.
* `tool_book_appointment` / `tool_check_schedule_slots` — проверка свободных окон и бронирование слота.
* `tool_cancel_appointment` — корректная отмена записи с освобождением слота в календаре.
* `tool_request_human_handover` — передача диалога мастеру со срочным пушем в служебный Telegram.
* `client_dossier_lookup` — чтение истории визитов, противопоказаний и предпочтений клиента.

---

## 📊 4. KPI и метрики качества работы
* **Доходимость подтвержденных клиентов (Show-up rate):** $\ge 95\%$.
* **Open Rate исходящих сообщений:** $\ge 90\%$.
* **Возврат уснувших клиентов из базы (Reactivation):** $\ge 25\%$.
* **Безопасность мастера:** $0$ спам-блокировок благодаря отправке только по подтвержденной базе.
