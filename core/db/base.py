import os
import sqlite3
import logging
from contextlib import contextmanager

logger = logging.getLogger(__name__)


class DatabaseConnection:
    """Управление низкоуровневым подключением к SQLite с WAL-режимом и таймаутами."""

    def __init__(self, db_path: str):
        self.db_path = db_path
        parent_dir = os.path.dirname(db_path) if db_path and db_path != ":memory:" else ""
        if parent_dir:
            os.makedirs(parent_dir, exist_ok=True)
        self._init_db()

    def get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.create_function("lower", 1, lambda s: s.lower() if isinstance(s, str) else s)
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA busy_timeout=5000;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
        except Exception as e:
            logger.debug(f"[DatabaseConnection] PRAGMA config exception on {self.db_path}: {e}")
        return conn

    @contextmanager
    def connect(self):
        conn = self.get_connection()
        try:
            yield conn
        finally:
            conn.close()

    def _init_db(self):
        """Инициализация схемы таблиц и безопасные миграции колонок."""
        with self.connect() as conn:
            # 1. Users
            conn.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    full_name TEXT,
                    phone TEXT,
                    salon_address TEXT,
                    role TEXT DEFAULT 'master',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

            # 2. Sessions
            conn.execute("""
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    messages_json TEXT,
                    session_state_json TEXT,
                    tenant_id INTEGER DEFAULT 1,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_updated_at ON sessions(updated_at)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_tenant ON sessions(tenant_id)")

            # 3. Orders
            conn.execute("""
                CREATE TABLE IF NOT EXISTS orders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    business_type TEXT,
                    name TEXT,
                    phone TEXT,
                    address TEXT,
                    products_json TEXT,
                    descr TEXT,
                    status TEXT,
                    amount REAL DEFAULT 0.0,
                    source TEXT DEFAULT 'ai_assistant',
                    tenant_id INTEGER DEFAULT 1,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("INSERT OR IGNORE INTO sqlite_sequence (name, seq) VALUES ('orders', 1000)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_orders_phone ON orders(phone)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_orders_tenant ON orders(tenant_id)")

            # 4. Clients
            conn.execute("""
                CREATE TABLE IF NOT EXISTS clients (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT,
                    phone TEXT UNIQUE,
                    balance TEXT,
                    source TEXT DEFAULT 'direct',
                    tenant_id INTEGER DEFAULT 1,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_clients_phone ON clients(phone)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_clients_tenant ON clients(tenant_id)")

            # 5. Bookings
            conn.execute("""
                CREATE TABLE IF NOT EXISTS bookings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    client_id INTEGER,
                    client_name TEXT,
                    client_phone TEXT,
                    service_name TEXT,
                    booking_date TEXT,
                    booking_time TEXT,
                    status TEXT DEFAULT 'new',
                    notes TEXT,
                    amount REAL DEFAULT 0.0,
                    source TEXT DEFAULT 'ai_assistant',
                    reminder_sent_24h INTEGER DEFAULT 0,
                    reminder_sent_2h INTEGER DEFAULT 0,
                    reminder_sent_noshow INTEGER DEFAULT 0,
                    tenant_id INTEGER DEFAULT 1,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_bookings_phone ON bookings(client_phone)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_bookings_date ON bookings(booking_date)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_bookings_status ON bookings(status)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_bookings_tenant ON bookings(tenant_id)")

            # 6. Cosmetic Purchases
            conn.execute("""
                CREATE TABLE IF NOT EXISTS cosmetic_purchases (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    client_id INTEGER,
                    client_name TEXT,
                    client_phone TEXT,
                    product_name TEXT,
                    product_type TEXT DEFAULT 'cream',
                    purchase_date TEXT,
                    lifecycle_days INTEGER DEFAULT 45,
                    reminder_date TEXT,
                    reminder_sent INTEGER DEFAULT 0,
                    reminder_sent_at TIMESTAMP,
                    status TEXT DEFAULT 'active',
                    notes TEXT,
                    tenant_id INTEGER DEFAULT 1,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_cosmetics_phone ON cosmetic_purchases(client_phone)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_cosmetics_reminder ON cosmetic_purchases(reminder_date)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_cosmetics_status ON cosmetic_purchases(status)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_cosmetics_tenant ON cosmetic_purchases(tenant_id)")

            # 7. Dialog Logs (несгораемый лог реплик)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS dialog_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT,
                    client_phone TEXT,
                    role TEXT,
                    text TEXT,
                    channel TEXT DEFAULT 'unknown',
                    business_type TEXT DEFAULT 'general',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_dialog_logs_session ON dialog_logs(session_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_dialog_logs_phone ON dialog_logs(client_phone)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_dialog_logs_created_at ON dialog_logs(created_at)")

            # 8. Journey Events (воронка CJM)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS journey_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    previous_stage TEXT,
                    business_type TEXT DEFAULT 'gladkaya',
                    client_phone TEXT,
                    turn_count INTEGER DEFAULT 1,
                    tenant_id INTEGER DEFAULT 1,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_journey_events_session ON journey_events(session_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_journey_events_stage ON journey_events(stage)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_journey_events_created_at ON journey_events(created_at)")

            # 9. Call Bridge Events
            conn.execute("""
                CREATE TABLE IF NOT EXISTS call_bridge_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    caller_phone TEXT NOT NULL,
                    raw_phone TEXT,
                    provider TEXT DEFAULT 'generic',
                    call_type TEXT DEFAULT 'missed',
                    status TEXT DEFAULT 'pending',
                    channel_used TEXT,
                    message_sent TEXT,
                    business_type TEXT DEFAULT 'gladkaya',
                    tenant_id INTEGER DEFAULT 1,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_call_bridge_phone ON call_bridge_events(caller_phone)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_call_bridge_created ON call_bridge_events(created_at)")

            # 10. Call Bridge Settings
            conn.execute("""
                CREATE TABLE IF NOT EXISTS call_bridge_settings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    business_type TEXT UNIQUE NOT NULL,
                    enabled INTEGER DEFAULT 1,
                    preferred_channel TEXT DEFAULT 'whatsapp_first',
                    sms_provider TEXT DEFAULT 'mock',
                    sms_api_key TEXT DEFAULT '',
                    message_template TEXT DEFAULT 'Здравствуйте! Не успела ответить на звонок — сейчас на процедуре. Наш ИИ-администратор на связи 24/7, готов ответить на любые вопросы и записать вас онлайн: {link}',
                    telegram_bot_username TEXT DEFAULT 'GladkayaBeautyBot',
                    whatsapp_phone TEXT DEFAULT '',
                    rate_limit_minutes INTEGER DEFAULT 15,
                    tenant_id INTEGER DEFAULT 1,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

            # 11. Quality Flywheel: Feedback & Operator Corrections
            conn.execute("""
                CREATE TABLE IF NOT EXISTS dialog_feedback (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT,
                    message_id TEXT,
                    user_query TEXT,
                    dialog_context TEXT,
                    bot_response TEXT,
                    feedback_type TEXT DEFAULT 'positive',
                    score REAL DEFAULT 1.0,
                    correction_text TEXT,
                    comment TEXT,
                    operator_id TEXT,
                    business_type TEXT DEFAULT 'gladkaya',
                    channel TEXT DEFAULT 'web',
                    is_promoted_to_few_shot INTEGER DEFAULT 0,
                    tenant_id INTEGER DEFAULT 1,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_dialog_feedback_session ON dialog_feedback(session_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_dialog_feedback_type ON dialog_feedback(feedback_type)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_dialog_feedback_created ON dialog_feedback(created_at)")

            # 12. Quality Flywheel: Dynamic Few-Shot Examples
            conn.execute("""
                CREATE TABLE IF NOT EXISTS few_shot_examples (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    business_type TEXT NOT NULL,
                    category TEXT DEFAULT 'general',
                    user_query TEXT NOT NULL,
                    ideal_response TEXT NOT NULL,
                    tool_calls_json TEXT DEFAULT '[]',
                    quality_score REAL DEFAULT 1.0,
                    is_verified INTEGER DEFAULT 1,
                    source TEXT DEFAULT 'manual',
                    tenant_id INTEGER DEFAULT 1,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_few_shot_biz ON few_shot_examples(business_type)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_few_shot_category ON few_shot_examples(category)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_few_shot_verified ON few_shot_examples(is_verified)")

            # 13. Services Catalog (Номенклатура услуг и процедур)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS services (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    business_type TEXT DEFAULT 'gladkaya',
                    category TEXT DEFAULT 'Услуги',
                    name TEXT NOT NULL,
                    price REAL NOT NULL,
                    price_max REAL,
                    duration_min INTEGER DEFAULT 60,
                    description TEXT DEFAULT '',
                    indications TEXT DEFAULT '',
                    contraindications TEXT DEFAULT '',
                    is_active INTEGER DEFAULT 1,
                    tenant_id INTEGER DEFAULT 1,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_services_biz ON services(business_type)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_services_category ON services(category)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_services_active ON services(is_active)")

            # 14. Cosmetics Catalog (Витрина косметики и профессиональных средств)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS cosmetics_catalog (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    business_type TEXT DEFAULT 'gladkaya',
                    brand TEXT NOT NULL,
                    name TEXT NOT NULL,
                    product_type TEXT DEFAULT 'cream',
                    volume TEXT DEFAULT '',
                    price REAL NOT NULL,
                    skin_types TEXT DEFAULT '',
                    active_ingredients TEXT DEFAULT '',
                    description TEXT DEFAULT '',
                    usage_protocol TEXT DEFAULT '',
                    lifecycle_days INTEGER DEFAULT 45,
                    image_url TEXT DEFAULT '',
                    in_stock INTEGER DEFAULT 1,
                    tenant_id INTEGER DEFAULT 1,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_cosmetics_catalog_biz ON cosmetics_catalog(business_type)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_cosmetics_catalog_brand ON cosmetics_catalog(brand)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_cosmetics_catalog_type ON cosmetics_catalog(product_type)")

            # 15. Quality Flywheel: Recursive Self-Improvement (RSI) Iterations
            conn.execute("""
                CREATE TABLE IF NOT EXISTS rsi_iterations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    business_type TEXT NOT NULL,
                    iteration_number INTEGER DEFAULT 1,
                    status TEXT DEFAULT 'pending',
                    baseline_score REAL DEFAULT 0.0,
                    candidate_score REAL DEFAULT 0.0,
                    regressions_count INTEGER DEFAULT 0,
                    hypothesis TEXT DEFAULT '',
                    mutation_summary TEXT DEFAULT '',
                    prompt_diff TEXT DEFAULT '',
                    previous_prompt_path TEXT DEFAULT '',
                    active_prompt_path TEXT DEFAULT '',
                    eval_results_json TEXT DEFAULT '{}',
                    tenant_id INTEGER DEFAULT 1,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_rsi_biz ON rsi_iterations(business_type)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_rsi_status ON rsi_iterations(status)")

            # 16. System Settings (Глобальные настройки системы и уведомлений)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS system_settings (
                    setting_key TEXT PRIMARY KEY,
                    setting_value TEXT,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

            # 17. Security Audit Log (152-ФЗ: учёт доступа к ПДн и критических действий)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS audit_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tenant_slug TEXT DEFAULT 'gladkaya',
                    actor_user_id INTEGER,
                    actor_username TEXT DEFAULT '',
                    actor_role TEXT DEFAULT '',
                    action TEXT NOT NULL,
                    target_type TEXT DEFAULT '',
                    target_id TEXT DEFAULT '',
                    ip_address TEXT DEFAULT '',
                    status_code INTEGER DEFAULT 200,
                    details TEXT DEFAULT '',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_logs_created ON audit_logs(created_at)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_logs_action ON audit_logs(action)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_logs_tenant ON audit_logs(tenant_slug)")

            # Миграции отсутствующих колонок (если база старой версии)
            for migration in (
                "ALTER TABLE cosmetics_catalog ADD COLUMN image_url TEXT DEFAULT ''",
                "ALTER TABLE sessions ADD COLUMN session_state_json TEXT",
                "ALTER TABLE bookings ADD COLUMN reminder_sent_24h INTEGER DEFAULT 0",
                "ALTER TABLE bookings ADD COLUMN reminder_sent_2h INTEGER DEFAULT 0",
                "ALTER TABLE bookings ADD COLUMN reminder_sent_noshow INTEGER DEFAULT 0",
                "ALTER TABLE bookings ADD COLUMN amount REAL DEFAULT 0.0",
                "ALTER TABLE bookings ADD COLUMN source TEXT DEFAULT 'ai_assistant'",
                "ALTER TABLE orders ADD COLUMN amount REAL DEFAULT 0.0",
                "ALTER TABLE orders ADD COLUMN source TEXT DEFAULT 'ai_assistant'",
                "ALTER TABLE orders ADD COLUMN created_at TIMESTAMP",
                "ALTER TABLE sessions ADD COLUMN tenant_id INTEGER DEFAULT 1",
                "ALTER TABLE orders ADD COLUMN tenant_id INTEGER DEFAULT 1",
                "ALTER TABLE clients ADD COLUMN tenant_id INTEGER DEFAULT 1",
                "ALTER TABLE clients ADD COLUMN skin_profile TEXT DEFAULT ''",
                "ALTER TABLE clients ADD COLUMN home_care TEXT DEFAULT ''",
                "ALTER TABLE clients ADD COLUMN birth_date TEXT DEFAULT ''",
                "ALTER TABLE clients ADD COLUMN notes TEXT DEFAULT ''",
                "ALTER TABLE clients ADD COLUMN photos_json TEXT DEFAULT '[]'",
                "ALTER TABLE bookings ADD COLUMN tenant_id INTEGER DEFAULT 1",
                "ALTER TABLE cosmetic_purchases ADD COLUMN tenant_id INTEGER DEFAULT 1",
                "ALTER TABLE cosmetic_purchases ADD COLUMN price REAL DEFAULT 0.0",
                "ALTER TABLE dialog_feedback ADD COLUMN tenant_id INTEGER DEFAULT 1",
                "ALTER TABLE dialog_feedback ADD COLUMN dialog_context TEXT",
                "ALTER TABLE few_shot_examples ADD COLUMN tenant_id INTEGER DEFAULT 1",
                "ALTER TABLE services ADD COLUMN price_max REAL"
            ):
                try:
                    conn.execute(migration)
                except sqlite3.OperationalError:
                    pass

            # Создаем системного администратора по умолчанию только если явно задан CRM_PASSWORD
            user_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            if user_count == 0:
                from core.security import hash_password, CRM_PASSWORD
                if CRM_PASSWORD:
                    default_hash = hash_password(CRM_PASSWORD)
                    conn.execute(
                        "INSERT INTO users (username, password_hash, full_name, salon_address, role) VALUES (?, ?, ?, ?, ?)",
                        ("gladkaya", default_hash, "Татьяна Гладкая", "г. Волгодонск, проспект Строителей, 8 (салон «Мята»)", "admin")
                    )
                else:
                    logger.warning("[DB] Таблица users пуста, но CRM_PASSWORD не задан — дефолтный admin не создан.")

            conn.commit()
