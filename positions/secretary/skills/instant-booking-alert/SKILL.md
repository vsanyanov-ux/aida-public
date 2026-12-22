---
name: instant-booking-alert
description: Регламент мгновенной доставки операционных карточек новых записей, броней и заказов косметики мастеру/администратору в Telegram Staff и MAX Notifier.
---

# ⚡ Скилл: Мгновенное операционное оповещение о записи / заказе (Instant Alert)

> **Должность**: Личный Секретарь Руководителя (`secretary`)  
> **Исполнитель**: Платформа АИДА  
> **Каналы коммуникации**: Telegram Staff Bot, MAX Notifier (`se15084870_1_bot`)  
> **Цель**: Мгновенное (задержка $\le 1$ сек) информирование мастера о новой брони, переносе или заказе косметики с полным контекстом.

---

## 🎯 1. Триггер активации (Event Trigger)

* **События CRM**:
  1. `appointment_created` — клиент успешно выбрал слот и забронировал процедуру.
  2. `appointment_rescheduled` — перенос времени или даты визита.
  3. `order_created` — клиент оформил заказ домашней косметики.
* **Тайминг отправки**: Мгновенно в момент фиксации транзакции в базе данных.
* **Требование 152-ФЗ**: Телефон клиента маскируется (`+7 999 ***-12-34`) для внешних систем, если не используется прямой шифрованный служебный бот владельца.

---

## 📥 2. Входной контекст (Context Schema)

```json
{
  "event_type": "appointment_created",
  "appointment_id": 1055,
  "client_name": "Елена",
  "client_phone": "+7 921 555-44-33",
  "service_name": "Атравматическая чистка Holy Land",
  "datetime": "2026-11-29 16:30",
  "duration_min": 90,
  "price": 4200,
  "source_channel": "MAX Bot",
  "client_notes": "Первый визит, чувствительная кожа"
}
```

---

## 💬 3. Формат служебного сообщения (Card Template)

```
🛍 НОВАЯ ЗАПИСЬ НА ПРОЦЕДУРУ!

👤 Клиент: Елена
📞 Телефон: +7 921 555-44-33
💆‍♀️ Процедура: Атравматическая чистка Holy Land
📅 Дата и время: 29 ноября (вс), 16:30 (90 мин)
💰 Стоимость: 4 200 ₽
📍 Источник: MAX Bot
📝 Заметка: Первый визит, чувствительная кожа

#запись #елена #29ноября
```

---

## 🧭 4. Сценарий доставки и отказоустойчивость (FSM Pipeline)

```mermaid
flowchart TD
    Trigger["Событие: appointment_created / order_created"] --> GenCard["Сборка карточки записи"]
    GenCard --> CheckTG{"Есть Telegram Staff Bot?"}
    
    CheckTG -- Да --> SendTG["Отправка в Telegram Staff Bot"]
    SendTG --> CheckMAX{"Настроен MAX Notifier?"}
    CheckTG -- Нет / Ошибка --> CheckMAX
    
    CheckMAX -- Да --> SendMAX["Дублирование в MAX Notifier"]
    CheckMAX -- Нет --> Finish["Лог доставки в audit_log"]
    SendMAX --> Finish
```

---

## 🛠️ 5. Используемые функции платформы
* `services.telegram_service.notify_admins_telegram(text, reply_markup, business_type)`
* `services.maxbot_service.notify_admins_max(text, reply_markup, business_type)`
* `core.db.audit.log_notification_event(event_type, status)`
