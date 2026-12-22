import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from database import SQLiteStore

DB_PATH = str(PROJECT_ROOT / "crm.db")

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

def seed_demo_bookings():
    store = SQLiteStore(DB_PATH)
    clients = store.get_all_clients()
    
    if not clients:
        print("[ERR] Klientov net")
        return

    today_str = datetime.now().strftime("%Y-%m-%d")
    tomorrow_str = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")

    # Добавляем демо-записи для первых двух клиентов из импортированного списка
    c1 = clients[0]  # Наташа Аксенова
    c2 = clients[1]  # Виктория Акне

    b1_id = store.add_booking(
        client_name=c1['name'],
        client_phone=c1['phone'],
        service_name="Маникюр + Покрытие гель-лак",
        booking_date=today_str,
        booking_time="14:00",
        client_id=c1['id'],
        status="confirmed",
        notes="Запись через Telegram-бота. Постоянный клиент."
    )

    b2_id = store.add_booking(
        client_name=c2['name'],
        client_phone=c2['phone'],
        service_name="Педикюр смарт",
        booking_date=tomorrow_str,
        booking_time="11:30",
        client_id=c2['id'],
        status="new",
        notes="Первичная запись. Уточнить снятие."
    )

    print(f"[OK] Sozdany demo zapisi ID: {b1_id}, {b2_id}")

if __name__ == "__main__":
    seed_demo_bookings()
