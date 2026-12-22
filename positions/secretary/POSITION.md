# 📝 Должность: Личный Секретарь Руководителя (Executive Secretary)

> **Статус**: Активная производственная должность  
> **Исполнитель**: Платформа АИДА (AI Dynamic Administrator)  
> **Среда исполнения (Runtime)**: ☁️ Cloud / Внутренний сервисный контур  
> **Рабочие каналы**: Telegram Staff Bot, MAX Notifier (`se15084870_1_bot`), SMS/Push-уведомления

---

## 🎯 1. Цель должности и миссия
Обеспечение операционного комфорта мастера или руководителя кабинета. Мгновенная доставка сводок о новых записях, утренний брифинг пациентов дня, эскалация нестандартных ситуаций (Handover) и пульт управления ИИ.

---

## 📋 2. Должностные инструкции (Скилы Личного Секретаря)

Каждая обязанность Секретаря регламентирована отдельным стандартизированным скилом:

| Скилл | Назначение и триггер | Файл должностной инструкции |
| :--- | :--- | :--- |
| **⚡ Новая запись / заказ** | Мгновенный операционный пуш мастеру о новой брони, переносе или покупке косметики ($\le 1$ сек). | [`skills/instant-booking-alert/SKILL.md`](file:///c:/Users/vanya/Antigravity%20Projects/Corporate/AI%20Admin/positions/secretary/skills/instant-booking-alert/SKILL.md) |
| **🚨 Клиническая эскалация (SOS)** | Срочная передача диалога мастеру при жалобах/аллергиях/осложнениях с автоматической заморозкой ИИ. | [`skills/clinical-handover-alert/SKILL.md`](file:///c:/Users/vanya/Antigravity%20Projects/Corporate/AI%20Admin/positions/secretary/skills/clinical-handover-alert/SKILL.md) |
| **☀️ Утренний брифинг (08:30)** | Автоматическая доставка расписания дня, карт пациентов, заметок из анамнеза и свободных окон. | [`skills/morning-briefing/SKILL.md`](file:///c:/Users/vanya/Antigravity%20Projects/Corporate/AI%20Admin/positions/secretary/skills/morning-briefing/SKILL.md) |
| **▶️ Пульт управления ИИ** | Снятие с паузы по кнопке `[▶️ Включить Аиду]` или команде `/unpause` после ручного общения мастера. | [`skills/ai-unpause-control/SKILL.md`](file:///c:/Users/vanya/Antigravity%20Projects/Corporate/AI%20Admin/positions/secretary/skills/ai-unpause-control/SKILL.md) |
| **🌙 Итоги смены (21:00)** | Вечерний финансово-операционный отчет: выручка (услуги + косметика), статистика визитов и план на завтра. | [`skills/shift-closing-report/SKILL.md`](file:///c:/Users/vanya/Antigravity%20Projects/Corporate/AI%20Admin/positions/secretary/skills/shift-closing-report/SKILL.md) |

---

## 🛠️ 3. Используемые скилы и инструменты (Tool Contracts)
* `notify_admins_telegram` / `notify_admins_max` — мгновенная омниканальная доставка форматированных алертов.
* `request_human_handover` — протокол передачи управления и заморозки бота (`ai_paused = True`).
* `set_channel_pause` / `/unpause` — командный пульт снятия с паузы и возврата в автоматический режим.
* `morning_digest_builder` — агрегация записей дня и заметок пациентов из базы данных кабинета.
* `shift_summary_calculator` — расчет дневной выручки (услуги + ритейл косметики).

---

## 📊 4. KPI и метрики качества работы
* **Задержка доставки уведомления о новой записи:** $\le 1$ сек.
* **Надежность доставки эскалаций:** $100\%$.
* **Экономия времени руководителя/мастера:** от $1.5$ часов в день на рутинных проверках CRM.
