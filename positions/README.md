# 👔 Реестр Должностей Платформы АИДА (AIDA Positions Registry)

> **Архитектурная концепция**:  
> **Агент** всегда один — это универсальная платформа **АИДА (AI Dynamic Administrator)** с единым бэкендом, базой данных, памятью и протоколами безопасности.  
> Клиенту не продаются «10 разных ботов» — клиент нанимает **Аиду** на конкретные **Должности** под задачи своего бизнеса.

---

## 🏛️ Карта Должностей и их Профили

| Должность | Роль и назначение | Каналы коммуникации | Среда исполнения (Runtime) | Должностная инструкция |
| :--- | :--- | :--- | :--- | :--- |
| **🛎️ Ресепшионист** | Прием входящего трафика 24/7, меню, расписание, прайс, запись на слоты без риска блокировок. | MAX Bot API, WhatsApp, Сайт, Telegram | ☁️ Cloud (DeepSeek V4 Flash / Qwen Fallback) | [`positions/receptionist/POSITION.md`](file:///c:/Users/vanya/Antigravity%20Projects/Corporate/AI%20Admin/positions/receptionist/POSITION.md) |
| **💼 Менеджер Заботы** | Исходящие сообщения по базе, напоминания T-24h, контроль ухода T+48h, расход косметики T+45d, реактивация, автопауза. | MAX Personal (PyMax личный номер мастера), WhatsApp | ☁️ Cloud (DeepSeek V4 Flash / Qwen Fallback) | [`positions/care_manager/POSITION.md`](file:///c:/Users/vanya/Antigravity%20Projects/Corporate/AI%20Admin/positions/care_manager/POSITION.md) |
| **📝 Личный Секретарь** | Оперативный пульт мастера: пуши о бронях, утренние сводки, эскалация сложных вопросов (Handover). | Telegram Staff Bot, MAX Notifier | ☁️ Cloud / Сервисный контур | [`positions/secretary/POSITION.md`](file:///c:/Users/vanya/Antigravity%20Projects/Corporate/AI%20Admin/positions/secretary/POSITION.md) |
| **🎙️ Протоколист** | Локальная стенограмма планерок и встреч, извлечение поручений и дедлайнов, экспорт протокола в Word. | Локальный интерфейс, защищенный корпоративный бот | 🔒 Strict Local / Air-Gapped (Локальный Whisper + Ollama Qwen) | [`positions/protocolist/POSITION.md`](file:///c:/Users/vanya/Antigravity%20Projects/Corporate/AI%20Admin/positions/protocolist/POSITION.md) |

---

## 💎 Преимущества для B2B-клиентов
1. **Сквозная память:** Аида помнит клиента на всех должностях. Встретив человека как Ресепшионист, она через 2 дня пишет ему как Менеджер Заботы с учетом всех деталей визита.
2. **Гибкие тарифные сетки:** Клиент может нанять Аиду на одну должность (например, только Реактивация или только Протоколист) либо на полный штат 360°.
3. **Безопасность:** Публичные чаты обслуживаются облачным быстрым ризонером, а закрытые планерки (Протоколист) работают в изолированном локальном контуре предприятия.
