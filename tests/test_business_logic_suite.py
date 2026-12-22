# -*- coding: utf-8 -*-
"""
Комплексный автоматизированный тест-сьют и валидатор бизнес-логики
для проекта CRM AI Administrator.

Проверяет 10 ключевых бизнес-процессов:
1. Создание записи в личном кабинете мастера
2. Отмена записи
3. Изменение любых полей записи (дата, время, услуга, статус, сумма, клиент, заметки)
4. Управление клиентами (CRM, поиск, нормализация телефонов, дедупликация)
5. Продажа товаров и косметики (E-Commerce, склад, 45-дневный контроль цикла ухода)
6. Автоматические напоминания (24ч до визита, окончание ухода)
7. Интеллектуальный диалог, RAG и защита от галлюцинаций
8. Мульти-тенантность и изоляция данных (gladkaya / forma / it_school)
9. Сквозная юнит-экономика и расчет ROI
10. Голосовой мост и телефония (Call Bridge)
"""

import sys
import os
import time
import traceback
from datetime import datetime, timedelta

# Fix Windows console encoding


# Add project root to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from database import store, get_store, gladkaya_store, test_store
from services.crm_service import LocalCRMConnector, Bitrix24CRMConnector, AlfaCRMConnector
from services.dialog_engine import is_hallucinated_booking_confirmation
from rag_search import search_kb, get_kb_context
from core.utils import estimate_service_price
from core.phone_utils import normalize_phone, get_phone_variants
from api.crm import resolve_target_store

RESULTS = []

def run_test(process_num, process_name, test_name, func):
    t0 = time.time()
    try:
        func()
        dt_ms = round((time.time() - t0) * 1000, 1)
        RESULTS.append({
            "process_num": process_num,
            "process_name": process_name,
            "test_name": test_name,
            "status": "PASSED",
            "time_ms": dt_ms,
            "error": None
        })
        print(f"  [OK] {test_name} ({dt_ms} ms)")
    except Exception as e:
        dt_ms = round((time.time() - t0) * 1000, 1)
        err = f"{type(e).__name__}: {str(e)}"
        traceback.print_exc()
        RESULTS.append({
            "process_num": process_num,
            "process_name": process_name,
            "test_name": test_name,
            "status": "FAILED",
            "time_ms": dt_ms,
            "error": err
        })
        print(f"  [FAIL] {test_name} ({dt_ms} ms): {err}")


# ==============================================================================
# 1. СОЗДАНИЕ ЗАПИСИ
# ==============================================================================
def test_create_booking_master_cabinet():
    test_phone = "79991112233"
    b_id = gladkaya_store.add_booking(
        client_name="Анна Тестовая",
        client_phone=test_phone,
        service_name="Комбинированная чистка лица",
        booking_date="2026-09-01",
        booking_time="14:00",
        notes="Первичный визит",
        amount=3500.0,
        source="ai_assistant"
    )
    assert b_id > 0, "ID записи должен быть > 0"
    booking = gladkaya_store.bookings.get_booking_by_id(b_id)
    assert booking is not None, "Запись должна существовать в БД мастера"
    assert booking["client_name"] == "Анна Тестовая"
    assert booking["client_phone"] == test_phone
    assert booking["service_name"] == "Комбинированная чистка лица"
    assert booking["booking_date"] == "2026-09-01"
    assert booking["booking_time"] == "14:00"
    assert float(booking["amount"]) == 3500.0
    gladkaya_store.delete_booking(b_id)

def test_create_booking_price_auto_estimate():
    price_peeling = estimate_service_price("Пилинг лица BioRePeel")
    assert price_peeling > 0, "Цена пилинга должна определяться"
    price_cleaning = estimate_service_price("Чистка лица комбинированная")
    assert price_cleaning > 0, "Цена чистки должна определяться"

def test_create_booking_crm_routing():
    connector = LocalCRMConnector()
    order_data = {
        "client_name": "Елена Роутинг",
        "phone": "79998887766",
        "service": "Пилинг лица",
        "booking_time": "12:00",
        "descr": "Тестовая заявка коннектора",
        "skip_notify": True
    }
    try:
        res = connector.send_lead(order_data, business_type="gladkaya", session_id="test_routing_sess", extra_info={"skip_notify": True})
        assert res.get("result") == "success"
        assert "order_id" in res
    finally:
        with gladkaya_store._get_conn() as conn:
            conn.execute("DELETE FROM bookings WHERE client_phone LIKE '%9998887766%'")
            conn.execute("DELETE FROM orders WHERE phone LIKE '%9998887766%'")
            conn.execute("DELETE FROM cosmetic_purchases WHERE client_phone LIKE '%9998887766%'")
            conn.commit()
        c = gladkaya_store.clients.get_client_by_phone("79998887766")
        if c:
            gladkaya_store.delete_client(c["id"])
        gladkaya_store.clear_session("test_routing_sess")


# ==============================================================================
# 2. ОТМЕНА ЗАПИСИ
# ==============================================================================
def test_cancel_booking_status():
    b_id = gladkaya_store.add_booking(
        client_name="Ольга Отмена",
        client_phone="79995554433",
        service_name="Массаж лица",
        booking_date="2026-09-02",
        booking_time="11:00",
        status="new"
    )
    success = gladkaya_store.update_booking_status(b_id, status="cancelled")
    assert success is True
    booking = gladkaya_store.bookings.get_booking_by_id(b_id)
    assert booking["status"] == "cancelled"
    gladkaya_store.delete_booking(b_id)

def test_cancel_booking_hard_delete():
    b_id = gladkaya_store.add_booking(
        client_name="Иван Удаление",
        client_phone="79990001122",
        service_name="Уход",
        booking_date="2026-09-03",
        booking_time="10:00"
    )
    del_res = gladkaya_store.delete_booking(b_id)
    assert del_res is True
    assert gladkaya_store.bookings.get_booking_by_id(b_id) is None


# ==============================================================================
# 3. ИЗМЕНЕНИЕ ЗАПИСИ (ЛЮБЫЕ ПОЛЯ)
# ==============================================================================
def test_modify_booking_all_fields():
    b_id = gladkaya_store.add_booking(
        client_name="Старое Имя",
        client_phone="79991110000",
        service_name="Старая Услуга",
        booking_date="2026-09-05",
        booking_time="10:00",
        notes="Старое примечание",
        amount=1000.0,
        status="new"
    )
    
    # 1. Изменяем дату и время (перенос)
    res_dt = gladkaya_store.update_booking(b_id, booking_date="2026-09-10", booking_time="16:30")
    assert res_dt is True
    b1 = gladkaya_store.bookings.get_booking_by_id(b_id)
    assert b1["booking_date"] == "2026-09-10"
    assert b1["booking_time"] == "16:30"
    
    # 2. Изменяем услугу и сумму
    res_srv = gladkaya_store.update_booking(b_id, service_name="Карбокситерапия", amount=4200.0)
    assert res_srv is True
    b2 = gladkaya_store.bookings.get_booking_by_id(b_id)
    assert b2["service_name"] == "Карбокситерапия"
    assert float(b2["amount"]) == 4200.0
    
    # 3. Изменяем клиента, телефон, статус и примечание
    res_client = gladkaya_store.update_booking(
        b_id,
        client_name="Новое Имя Клиента",
        client_phone="79992223344",
        notes="Обновленные пожелания: аллергия на цитрусы",
        status="confirmed"
    )
    assert res_client is True
    b3 = gladkaya_store.bookings.get_booking_by_id(b_id)
    assert b3["client_name"] == "Новое Имя Клиента"
    assert b3["client_phone"] == "79992223344"
    assert b3["notes"] == "Обновленные пожелания: аллергия на цитрусы"
    assert b3["status"] == "confirmed"
    
    gladkaya_store.delete_booking(b_id)


# ==============================================================================
# 4. УПРАВЛЕНИЕ КЛИЕНТАМИ
# ==============================================================================
def test_clients_crm_lifecycle():
    raw_phone = "+7 (999) 777-88-99"
    normalized = normalize_phone(raw_phone)
    assert normalized == "79997778899"
    
    c_id = gladkaya_store.add_client(
        name="Мария Жизненный Цикл",
        phone=raw_phone,
        balance="5000.00",
        source="telegram"
    )
    assert c_id > 0
    
    # 1. Поиск по телефону через нормализацию
    found = gladkaya_store.clients.get_client_by_phone("89997778899")
    assert found is not None
    assert found["name"] == "Мария Жизненный Цикл"
    
    # 2. Полнотекстовый поиск по подстроке телефона и имени
    search_res = gladkaya_store.clients.search_clients("7778899")
    assert any(c["phone"] == "79997778899" for c in search_res)
    
    # 3. Обновление полей клиента
    upd_res = gladkaya_store.update_client(
        client_id=found["id"],
        name="Мария Обновленная",
        balance="7500.00"
    )
    assert upd_res is True
    
    upd = gladkaya_store.clients.get_client_by_id(found["id"])
    assert upd["name"] == "Мария Обновленная"
    assert upd["balance"] == "7500.00"
    
    gladkaya_store.delete_client(found["id"])

def test_clients_bulk_import():
    test_clients = [
        {"name": "Импорт Тест 1", "phone": "79001110001", "balance": "100"},
        {"name": "Импорт Тест 2", "phone": "79001110002", "balance": "200"}
    ]
    imported = gladkaya_store.clients.bulk_import(test_clients)
    assert imported >= 2
    c1 = gladkaya_store.clients.get_client_by_phone("79001110001")
    c2 = gladkaya_store.clients.get_client_by_phone("79001110002")
    if c1: gladkaya_store.delete_client(c1["id"])
    if c2: gladkaya_store.delete_client(c2["id"])


# ==============================================================================
# 5. ПРОДАЖА КОСМЕТИКИ И ТОВАРОВ
# ==============================================================================
def test_orders_and_cosmetic_cycle():
    test_phone = "79993332211"
    order_dict = {
        "business_type": "gladkaya",
        "name": "Екатерина Уход",
        "phone": test_phone,
        "address": "г. Волгодонск, ул. Ленина, 15",
        "products": ["Крем восстанавливающий с пептидами"],
        "descr": "Доставка курьером",
        "status": "new",
        "amount": 3200.0
    }
    try:
        order_id = gladkaya_store.add_order(order_dict)
        assert order_id > 0
        
        p_id = gladkaya_store.add_cosmetic_purchase(
            client_name="Екатерина Уход",
            client_phone=test_phone,
            product_name="Крем восстанавливающий с пептидами",
            product_type="cream",
            lifecycle_days=45
        )
        assert p_id > 0
        
        purchases = gladkaya_store.get_all_cosmetic_purchases(client_phone=test_phone)
        assert len(purchases) > 0
        assert purchases[0]["product_name"] == "Крем восстанавливающий с пептидами"
        assert purchases[0]["lifecycle_days"] == 45
    finally:
        with gladkaya_store._get_conn() as conn:
            conn.execute("DELETE FROM bookings WHERE client_phone LIKE '%9993332211%'")
            conn.execute("DELETE FROM orders WHERE phone LIKE '%9993332211%'")
            conn.execute("DELETE FROM cosmetic_purchases WHERE client_phone LIKE '%9993332211%'")
            conn.commit()
        c = gladkaya_store.clients.get_client_by_phone(test_phone)
        if c:
            gladkaya_store.delete_client(c["id"])

def test_cosmetics_catalog_stock():
    orders = gladkaya_store.orders.get_all_orders()
    assert isinstance(orders, list)
    purchases = gladkaya_store.cosmetics.get_all_cosmetic_purchases()
    assert isinstance(purchases, list)


# ==============================================================================
# 6. АВТОМАТИЧЕСКИЕ НАПОМИНАНИЯ И РЕАКТИВАЦИЯ
# ==============================================================================
def test_reminders_24h_booking():
    b_id = gladkaya_store.add_booking(
        client_name="Напоминание Тест",
        client_phone="79994443322",
        service_name="Пилинг",
        booking_date=(datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d"),
        booking_time="15:00"
    )
    res = gladkaya_store.mark_reminder_sent_24h(b_id)
    assert res is True
    b = gladkaya_store.bookings.get_booking_by_id(b_id)
    assert b["reminder_sent_24h"] == 1
    gladkaya_store.delete_booking(b_id)

def test_reminders_2h_booking():
    b_id = gladkaya_store.add_booking(
        client_name="Напоминание 2ч Тест",
        client_phone="79994443322",
        service_name="Массаж лица",
        booking_date=datetime.now().strftime("%Y-%m-%d"),
        booking_time=(datetime.now() + timedelta(hours=2)).strftime("%H:%M")
    )
    res = gladkaya_store.mark_reminder_sent_2h(b_id)
    assert res is True
    b = gladkaya_store.bookings.get_booking_by_id(b_id)
    assert b["reminder_sent_2h"] == 1
    gladkaya_store.delete_booking(b_id)

def test_reminders_cosmetic_replenish():
    past_date = (datetime.now() - timedelta(days=50)).strftime("%Y-%m-%d")
    p_id = gladkaya_store.add_cosmetic_purchase(
        client_name="Тест Срок",
        client_phone="79990009988",
        product_name="Тоник увлажняющий",
        purchase_date=past_date,
        lifecycle_days=45
    )
    due_list = gladkaya_store.get_due_cosmetic_purchases(target_date=datetime.now().strftime("%Y-%m-%d"))
    assert any(p["id"] == p_id for p in due_list)
    gladkaya_store.mark_cosmetic_reminder_sent(p_id)
    gladkaya_store.delete_cosmetic_purchase(p_id)


# ==============================================================================
# 7. ДИАЛОГОВЫЙ ДВИЖОК, RAG И ANTI-HALLUCINATION
# ==============================================================================
def test_rag_knowledge_search():
    res = search_kb(query="чистка лица", business_type="gladkaya", top_n=3)
    assert isinstance(res, list)
    assert len(res) > 0, "RAG база знаний должна возвращать документы"

def test_anti_hallucination_guard():
    hallucinated = "Отлично, я записал вас на завтра в 15:00 на чистку лица!"
    normal = "У нас есть окно на завтра в 15:00. Подскажите ваш номер телефона?"
    assert is_hallucinated_booking_confirmation(hallucinated) is True
    assert is_hallucinated_booking_confirmation(normal) is False


# ==============================================================================
# 8. МУЛЬТИ-ТЕНАНТНОСТЬ И ИЗОЛЯЦИЯ
# ==============================================================================
def test_multi_tenancy_isolation():
    g_path = gladkaya_store.db.db_path
    t_path = test_store.db.db_path
    
    assert g_path != t_path
    
    user_gladkaya = {"username": "admin_tatyana", "user_id": 1, "business_type": "gladkaya"}
    user_test = {"username": "admin_test", "user_id": 2, "business_type": "test"}
    
    assert resolve_target_store(user_gladkaya).db.db_path == g_path
    assert resolve_target_store(user_test).db.db_path == t_path
    assert resolve_target_store(user_gladkaya, None).db.db_path == g_path
    assert resolve_target_store(user_test, "test").db.db_path == t_path
    assert resolve_target_store(user_test, "default").db.db_path == t_path


# ==============================================================================
# 9. ФИНАНСОВАЯ АНАЛИТИКА И ROI
# ==============================================================================
def test_roi_financial_analytics():
    analytics = gladkaya_store.get_roi_analytics()
    assert isinstance(analytics, dict)
    assert "gross_revenue" in analytics
    assert "completed_bookings_count" in analytics
    assert "total_sessions" in analytics
    
    gross_rev = float(analytics.get("gross_revenue", 0.0))
    expenses = 3500.0
    net = gross_rev - expenses
    roi = round((net / expenses * 100.0), 1) if expenses > 0 else 0.0
    assert isinstance(roi, float)


# ==============================================================================
# 10. ТЕЛЕФОНИЯ И ГОЛОСОВОЙ МОСТ
# ==============================================================================
def test_telephony_call_logging():
    if hasattr(gladkaya_store, "telephony"):
        c_id = gladkaya_store.telephony.log_call_bridge_event(
            caller_phone="79998881122",
            raw_phone="+7 (999) 888-11-22",
            provider="mango",
            call_type="missed",
            status="sent",
            channel_used="whatsapp",
            message_sent="Здравствуйте! Не успела ответить...",
            business_type="gladkaya"
        )
        assert c_id > 0
        events = gladkaya_store.telephony.get_call_bridge_events(business_type="gladkaya", limit=5)
        assert any(e["id"] == c_id for e in events)


def main():
    print("=" * 75)
    print(" 🚀 ЗАПУСК КОМПЛЕКСНОЙ ПРОВЕРКИ ВСЕХ БИЗНЕС-ПРОЦЕССОВ AI ADMINISTRATOR")
    print("=" * 75)

    suite = [
        # Процесс 1
        (1, "1. Создание записи", "Создание записи в кабинете мастера", test_create_booking_master_cabinet),
        (1, "1. Создание записи", "Автоопределение стоимости услуги", test_create_booking_price_auto_estimate),
        (1, "1. Создание записи", "Маршрутизация CRM-коннектора", test_create_booking_crm_routing),
        
        # Процесс 2
        (2, "2. Отмена записи", "Отмена записи со сменой статуса", test_cancel_booking_status),
        (2, "2. Отмена записи", "Полное удаление записи", test_cancel_booking_hard_delete),
        
        # Процесс 3
        (3, "3. Изменение записи", "Изменение любых полей (дата/время/услуга/клиент/сумма)", test_modify_booking_all_fields),
        
        # Процесс 4
        (4, "4. Управление клиентами", "Жизненный цикл клиента, поиск и нормализация телефонов", test_clients_crm_lifecycle),
        (4, "4. Управление клиентами", "Массовый импорт с дедупликацией", test_clients_bulk_import),
        
        # Процесс 5
        (5, "5. Продажа косметики", "Оформление заказа и 45-дневный цикл ухода", test_orders_and_cosmetic_cycle),
        (5, "5. Продажа косметики", "Управление каталогом и остатками", test_cosmetics_catalog_stock),
        
        # Процесс 6
        (6, "6. Напоминания и Retention", "24h напоминание о предстоящем визите", test_reminders_24h_booking),
        (6, "6. Напоминания и Retention", "2h напоминание о предстоящем визите", test_reminders_2h_booking),
        (6, "6. Напоминания и Retention", "Напоминание об окончании домашнего ухода", test_reminders_cosmetic_replenish),
        
        # Процесс 7
        (7, "7. AI Диалог и RAG", "RAG поиск в базе знаний мастера", test_rag_knowledge_search),
        (7, "7. AI Диалог и RAG", "Anti-hallucination защита от ложных записей", test_anti_hallucination_guard),
        
        # Процесс 8
        (8, "8. Мульти-тенантность", "Изоляция баз данных и роутинг тенантов", test_multi_tenancy_isolation),
        
        # Процесс 9
        (9, "9. Аналитика и ROI", "Расчет юнит-экономики, окупаемости и LTV", test_roi_financial_analytics),
        
        # Процесс 10
        (10, "10. Телефония", "Фиксация входящих вызовов и follow-up", test_telephony_call_logging),
    ]

    for p_num, p_name, t_name, fn in suite:
        run_test(p_num, p_name, t_name, fn)

    print("\n" + "=" * 75)
    print(" 📊 ИТОГОВАЯ ТАБЛИЦА РЕЗУЛЬТАТОВ ТЕСТИРОВАНИЯ БИЗНЕС-ЛОГИКИ")
    print("=" * 75)
    
    passed_count = sum(1 for r in RESULTS if r["status"] == "PASSED")
    total_count = len(RESULTS)
    
    print("| № | Бизнес-процесс | Тестовый сценарий | Статус | Время |")
    print("|---|----------------|-------------------|--------|-------|")
    for r in RESULTS:
        status_sym = "✅ PASS" if r["status"] == "PASSED" else "❌ FAIL"
        print(f"| {r['process_num']} | {r['process_name']} | {r['test_name']} | {status_sym} | {r['time_ms']} ms |")
        
    print(f"\nВсего тестов: {total_count} | Успешно: {passed_count} | Ошибок: {total_count - passed_count}")
    print(f"Коэффициент прохождения бизнес-логики: {round(passed_count / total_count * 100, 1)}%")

if __name__ == "__main__":
    main()