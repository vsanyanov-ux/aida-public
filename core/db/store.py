import os
import json
import logging
import time
from typing import Optional, Dict, Any, List

from core.db.base import DatabaseConnection
from core.db.repositories.clients import ClientsRepository
from core.db.repositories.bookings import BookingsRepository
from core.db.repositories.orders import OrdersRepository
from core.db.repositories.cosmetics import CosmeticsRepository
from core.db.repositories.services import ServicesRepository
from core.db.repositories.sessions import SessionsRepository
from core.db.repositories.analytics import AnalyticsRepository
from core.db.repositories.telephony import TelephonyRepository
from core.db.repositories.users import UsersRepository
from core.db.repositories.feedback import FeedbackRepository
from core.db.repositories.few_shot import FewShotRepository
from core.db.repositories.rsi import RSIRepository
from core.db.repositories.regulations import RegulationsRepository
from core.db.repositories.skills import SkillsRepository
from core.db.repositories.audit import AuditRepository

logger = logging.getLogger(__name__)

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./crm.db")
REDIS_URL = os.getenv("REDIS_URL", "")


class SQLiteStore:
    """
    Фасад хранилища SQLite (ADK Bounded Context).
    Объединяет репозитории клиентов, записей, заказов, косметики, услуг, сессий, аналитики, телефонии, фидбека, few-shot и rsi.
    """

    def __init__(self, db_path: str):
        self.db_path = db_path
        self.db = DatabaseConnection(db_path)
        
        # Инициализация репозиториев
        self.clients = ClientsRepository(self.db)
        self.bookings = BookingsRepository(self.db)
        self.cosmetics = CosmeticsRepository(self.db)
        self.services = ServicesRepository(self.db)
        self.orders = OrdersRepository(self.db, self.clients, self.bookings, self.cosmetics)
        self.sessions = SessionsRepository(self.db)
        self.analytics = AnalyticsRepository(self.db)
        self.telephony = TelephonyRepository(self.db)
        self.users = UsersRepository(self.db)
        self.feedback = FeedbackRepository(self.db)
        self.few_shot = FewShotRepository(self.db)
        self.rsi = RSIRepository(self.db)
        self.regulations = RegulationsRepository(self.db)
        self.skills = SkillsRepository(self.db)
        self.audit = AuditRepository(self.db)

    def _get_conn(self):
        """Прямой доступ к соединению для обратной совместимости."""
        return self.db.get_connection()

    # --- Делегирование методов Sessions ---
    def get_session_messages(self, session_id: str) -> list:
        return self.sessions.get_session_messages(session_id)

    def save_session_messages(self, session_id: str, messages: list):
        return self.sessions.save_session_messages(session_id, messages)

    def get_session_state(self, session_id: str) -> dict:
        return self.sessions.get_session_state(session_id)

    def save_session_state(self, session_id: str, state: dict):
        return self.sessions.save_session_state(session_id, state)

    def log_dialog_message(self, session_id: str, role: str, text: str, client_phone: str = "", channel: str = "", business_type: str = ""):
        return self.sessions.log_dialog_message(session_id, role, text, client_phone, channel, business_type)

    def get_dialog_logs(self, session_id: str = None, client_phone: str = None, limit: int = 100) -> list:
        return self.sessions.get_dialog_logs(session_id, client_phone, limit)

    def append_session_message(self, session_id: str, role: str, text: str, client_phone: str = "", channel: str = "", business_type: str = ""):
        return self.sessions.append_session_message(session_id, role, text, client_phone, channel, business_type)

    def clear_session(self, session_id: str):
        return self.sessions.clear_session(session_id)

    def clear_session_by_phone(self, phone: str):
        return self.sessions.clear_session_by_phone(phone)

    def get_all_sessions(self, tenant_id: int = None) -> dict:
        return self.sessions.get_all_sessions(tenant_id)

    def get_all_session_states(self, tenant_id: int = None) -> dict:
        return self.sessions.get_all_session_states(tenant_id)

    # --- Делегирование методов Users ---
    def create_user(self, username: str, password_hash: str, full_name: str = "", phone: str = "", salon_address: str = "", role: str = "master") -> int:
        return self.users.create_user(username, password_hash, full_name, phone, salon_address, role)

    def get_user_by_username(self, username: str) -> dict:
        return self.users.get_user_by_username(username)

    def get_user_by_id(self, user_id: int) -> dict:
        return self.users.get_user_by_id(user_id)

    def get_all_users(self) -> list:
        return self.users.get_all_users()

    # --- Делегирование методов Orders ---
    def add_order(self, order: dict, tenant_id: int = 1) -> int:
        return self.orders.add_order(order, tenant_id)

    def add_or_update_order(self, order: dict, tenant_id: int = 1, session_order_id: int = None) -> tuple[int, bool]:
        return self.orders.add_or_update_order(order, tenant_id, session_order_id)

    def get_all_orders(self, tenant_id: int = None) -> list:
        return self.orders.get_all_orders(tenant_id)

    def clear_orders(self):
        return self.orders.clear_orders()

    def delete_order(self, order_id: int) -> bool:
        return self.orders.delete_order(order_id)

    def delete_orders_by_phone(self, phone: str):
        return self.orders.delete_orders_by_phone(phone)

    @staticmethod
    def format_booking_notes(address: str = "", descr: str = "", service_name: str = "") -> str:
        return OrdersRepository.format_booking_notes(address, descr, service_name)

    # --- Делегирование методов Clients ---
    def add_client(
        self,
        name: str,
        phone: str,
        balance: str = "0.00",
        source: str = "direct",
        skin_profile: str = "",
        home_care: str = "",
        birth_date: str = "",
        notes: str = "",
        photos_json: str = "[]",
        tenant_id: int = 1
    ) -> int:
        return self.clients.add_client(
            name=name,
            phone=phone,
            balance=balance,
            source=source,
            skin_profile=skin_profile,
            home_care=home_care,
            birth_date=birth_date,
            notes=notes,
            photos_json=photos_json,
            tenant_id=tenant_id
        )

    def get_client_by_phone(self, phone: str, tenant_id: int = None) -> dict:
        return self.clients.get_client_by_phone(phone, tenant_id)

    def get_all_clients(self, tenant_id: int = None) -> list:
        return self.clients.get_all_clients(tenant_id)

    def update_client(
        self,
        client_id: int,
        name: str = None,
        phone: str = None,
        balance: str = None,
        source: str = None,
        skin_profile: str = None,
        home_care: str = None,
        birth_date: str = None,
        notes: str = None,
        photos_json: str = None,
    ) -> bool:
        return self.clients.update_client(
            client_id,
            name=name,
            phone=phone,
            balance=balance,
            source=source,
            skin_profile=skin_profile,
            home_care=home_care,
            birth_date=birth_date,
            notes=notes,
            photos_json=photos_json,
        )

    def delete_client(self, client_id: int) -> bool:
        return self.clients.delete_client(client_id)

    # --- Делегирование методов Bookings ---
    def add_booking(self, client_name: str, client_phone: str, service_name: str, booking_date: str, booking_time: str, client_id: int = None, status: str = "new", notes: str = "", tenant_id: int = 1, amount: float = 0.0, source: str = "ai_assistant") -> int:
        return self.bookings.add_booking(client_name, client_phone, service_name, booking_date, booking_time, client_id, status, notes, tenant_id, amount, source)

    def get_all_bookings(self, tenant_id: int = None) -> list:
        return self.bookings.get_all_bookings(tenant_id)

    def get_booking_by_id(self, booking_id: int):
        return self.bookings.get_booking_by_id(booking_id)

    def get_client_bookings(self, phone: str = None, name: str = None, tenant_id: int = None) -> list:
        return self.bookings.get_client_bookings(phone, name, tenant_id)

    def get_client_bookings_summary(self, phone: str = None, name: str = None, tenant_id: int = None) -> dict:
        return self.bookings.get_client_bookings_summary(phone, name, tenant_id)

    def update_booking_status(self, booking_id: int, status: str, amount: float = None) -> bool:
        return self.bookings.update_booking_status(booking_id, status, amount)

    def update_booking_amount(self, booking_id: int, amount: float) -> bool:
        return self.bookings.update_booking_amount(booking_id, amount)

    def update_booking(self, booking_id: int, **kwargs) -> bool:
        return self.bookings.update_booking(booking_id, **kwargs)

    def mark_reminder_sent_24h(self, booking_id: int) -> bool:
        return self.bookings.mark_reminder_sent_24h(booking_id)

    def mark_reminder_sent_2h(self, booking_id: int) -> bool:
        return self.bookings.mark_reminder_sent_2h(booking_id)

    def mark_booking_reminder_sent(self, booking_id: int, reminder_type: str = "24h") -> bool:
        return self.bookings.mark_booking_reminder_sent(booking_id, reminder_type)

    def delete_booking(self, booking_id: int) -> bool:
        return self.bookings.delete_booking(booking_id)

    def delete_bookings_by_phone(self, phone: str) -> bool:
        return self.bookings.delete_bookings_by_phone(phone)


    # --- Делегирование методов Cosmetics ---
    def add_cosmetic_purchase(self, client_name: str, client_phone: str, product_name: str, product_type: str = "cream", purchase_date: str = None, lifecycle_days: int = None, client_id: int = None, notes: str = "", tenant_id: int = 1) -> int:
        return self.cosmetics.add_cosmetic_purchase(client_name, client_phone, product_name, product_type, purchase_date, lifecycle_days, client_id, notes, tenant_id=tenant_id)

    def get_due_cosmetic_purchases(self, target_date: str = None, tenant_id: int = None) -> list:
        return self.cosmetics.get_due_cosmetic_purchases(target_date, tenant_id)

    def mark_cosmetic_reminder_sent(self, purchase_id: int) -> bool:
        return self.cosmetics.mark_cosmetic_reminder_sent(purchase_id)

    def has_recent_cosmetic_reminder(self, client_phone: str, days: int = 30) -> bool:
        return self.cosmetics.has_recent_cosmetic_reminder(client_phone, days)

    def get_all_cosmetic_purchases(self, client_phone: str = None, tenant_id: int = None) -> list:
        return self.cosmetics.get_all_cosmetic_purchases(client_phone, tenant_id)

    def delete_cosmetic_purchase(self, purchase_id: int) -> bool:
        return self.cosmetics.delete_cosmetic_purchase(purchase_id)

    # --- Делегирование методов Analytics ---
    def get_roi_analytics(self, month: str = None, tenant_id: int = None) -> dict:
        return self.analytics.get_roi_analytics(month, tenant_id)

    def record_journey_event(self, session_id: str, stage: str, previous_stage: str = None, business_type: str = "gladkaya", client_phone: str = "", turn_count: int = 1, tenant_id: int = 1) -> bool:
        return self.analytics.record_journey_event(session_id, stage, previous_stage, business_type, client_phone, turn_count, tenant_id)

    def get_journey_analytics(self, month: str = None, tenant_id: int = None, business_type: str = None) -> dict:
        return self.analytics.get_journey_analytics(month, tenant_id, business_type)

    # --- Делегирование методов Telephony ---
    def get_call_bridge_settings(self, business_type: str = "gladkaya") -> dict:
        return self.telephony.get_call_bridge_settings(business_type)

    def update_call_bridge_settings(self, business_type: str, settings: dict) -> dict:
        return self.telephony.update_call_bridge_settings(business_type, settings)

    def log_call_bridge_event(self, caller_phone: str, raw_phone: str = "", provider: str = "generic", call_type: str = "missed", status: str = "pending", channel_used: str = "", message_sent: str = "", business_type: str = "gladkaya", tenant_id: int = 1) -> int:
        return self.telephony.log_call_bridge_event(caller_phone, raw_phone, provider, call_type, status, channel_used, message_sent, business_type, tenant_id)

    def get_recent_call_event_by_phone(self, caller_phone: str, minutes: int = 15, business_type: str = "gladkaya") -> Optional[dict]:
        return self.telephony.get_recent_call_event_by_phone(caller_phone, minutes, business_type)

    def get_call_bridge_events(self, business_type: str = "gladkaya", limit: int = 50) -> list:
        return self.telephony.get_call_bridge_events(business_type, limit)

    def get_call_bridge_stats(self, business_type: str = "gladkaya") -> dict:
        return self.telephony.get_call_bridge_stats(business_type)

    # --- Системные настройки (System Settings) ---
    def get_setting(self, key: str, default: Optional[str] = None) -> Optional[str]:
        """Возвращает значение системной настройки по ключу."""
        try:
            with self.db.connect() as conn:
                row = conn.execute(
                    "SELECT setting_value FROM system_settings WHERE setting_key = ?",
                    (key,)
                ).fetchone()
                if row is not None and row["setting_value"] is not None:
                    return str(row["setting_value"])
                return default
        except Exception as e:
            logger.error(f"[SQLiteStore] get_setting({key}) failed: {e}")
            return default

    def set_setting(self, key: str, value: str) -> bool:
        """Сохраняет или обновляет значение системной настройки по ключу."""
        try:
            with self.db.connect() as conn:
                conn.execute(
                    """
                    INSERT INTO system_settings (setting_key, setting_value, updated_at)
                    VALUES (?, ?, CURRENT_TIMESTAMP)
                    ON CONFLICT(setting_key) DO UPDATE SET
                        setting_value=excluded.setting_value,
                        updated_at=CURRENT_TIMESTAMP
                    """,
                    (key, str(value))
                )
                conn.commit()
                return True
        except Exception as e:
            logger.error(f"[SQLiteStore] set_setting({key}) failed: {e}")
            return False


# Кэш экземпляров хранилищ для 3 изолированных баз данных (ADK Bounded Contexts)
_STORES_CACHE = {}


def get_store(business_type: str = None):
    """
    Фабрика хранилища по стандарту ADK (Domain Bounded Context).
    Возвращает изолированный экземпляр SQLiteStore для соответствующего тенанта
    (включая любые кастомные кабинеты из `config/tenants.yaml` и `tenants/registry.yaml`).
    """
    from core.tenant import get_tenant_db_path

    biz = (business_type or os.getenv("DEFAULT_BUSINESS_TYPE", "gladkaya")).lower().strip()
    target_db = get_tenant_db_path(biz)
    cache_key = os.path.normpath(target_db)

    if cache_key not in _STORES_CACHE:
        logger.info(f"[StoreFactory] Initializing modular SQLite store for '{biz}' at {target_db}")
        _STORES_CACHE[cache_key] = SQLiteStore(target_db)

    return _STORES_CACHE[cache_key]


def ensure_test_tenant_user() -> int:
    """
    Идемпотентно гарантирует наличие тестового пользователя 'test' (пароль 'test2026')
    в изолированной базе test.db для репетиции ЛК (личный MAX + отдельный Telegram-бот),
    а также очищает чужие записи и услуги из Гладкой.
    """
    from core.security import hash_password
    t_store = get_store("test")
    # Очищаем чужие данные Гладкой из тестовой базы
    try:
        with t_store.db.connect() as conn:
            conn.execute("DELETE FROM users WHERE username = 'gladkaya'")
            conn.execute(
                "DELETE FROM bookings WHERE service_name IN (SELECT name FROM services WHERE business_type = 'gladkaya')"
            )
            conn.execute("DELETE FROM services WHERE business_type = 'gladkaya'")
            conn.execute("DELETE FROM cosmetics_catalog WHERE business_type = 'gladkaya'")
            conn.commit()
    except Exception:
        pass

    existing = t_store.get_user_by_username("test")
    if existing:
        return int(existing["id"])
    pwd_hash = hash_password("test2026")
    user_id = t_store.create_user(
        username="test",
        password_hash=pwd_hash,
        full_name="Тестовый кабинет (Репетиция: Александра)",
        phone="",
        salon_address="Тестовый кабинет косметолога (MAX + Telegram)",
        role="master",
    )
    logger.info(f"[StoreFactory] Seeded isolated test user 'test' (ID: {user_id}) in test.db")
    return user_id


# Готовые именованные инстансы для прямого импорта
gladkaya_store = get_store("gladkaya")
test_store = get_store("test")

# Основной store по умолчанию
store = gladkaya_store
