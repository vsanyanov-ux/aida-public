"""
Модульный фасад базы данных (ADK Bounded Contexts).
Предоставляет 100% обратную совместимость для всех существующих сервисов, роутеров и скриптов.
Архитектурная реализация вынесена в core.db и паттерн Repository.
"""

from core.db.base import DatabaseConnection
from core.db.store import (
    SQLiteStore,
    get_store,
    gladkaya_store,
    test_store,
    ensure_test_tenant_user,
    store,
    _STORES_CACHE,
    DATABASE_URL,
    REDIS_URL,
)
from core.db.repositories import (
    ClientsRepository,
    BookingsRepository,
    OrdersRepository,
    CosmeticsRepository,
    ServicesRepository,
    SessionsRepository,
    AnalyticsRepository,
    TelephonyRepository,
    UsersRepository,
)

__all__ = [
    "DatabaseConnection",
    "SQLiteStore",
    "get_store",
    "gladkaya_store",
    "test_store",
    "ensure_test_tenant_user",
    "store",
    "ClientsRepository",
    "BookingsRepository",
    "OrdersRepository",
    "CosmeticsRepository",
    "ServicesRepository",
    "SessionsRepository",
    "AnalyticsRepository",
    "TelephonyRepository",
    "UsersRepository",
    "_STORES_CACHE",
    "DATABASE_URL",
    "REDIS_URL",
]
