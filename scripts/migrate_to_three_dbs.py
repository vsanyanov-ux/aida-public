"""
Migration script to split crm.db into 3 isolated SQLite databases:
1. gladkaya.db   - ИП Гладкая (Косметология / Трихология / Уход)
2. forma.db      - Центр «Форма» (Подология / Салон красоты)
3. it_school.db  - IT-школа «Новое поколение» (Курсы / AlfaCRM)
"""

import os
import sys
import io
import shutil
import sqlite3
import json

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

SOURCE_DB = "crm.db"
BACKUP_DB = "crm.db.backup"

DBS = {
    "gladkaya": {
        "path": "gladkaya.db",
        "tenant_id": 1,
        "name": "ИП Гладкая (Косметология)"
    },
    "forma": {
        "path": "forma.db",
        "tenant_id": 3,
        "name": "Центр «Форма» (Подология/Салон)"
    },
    "it_school": {
        "path": "it_school.db",
        "tenant_id": 2,
        "name": "IT-школа «Новое поколение»"
    }
}

DDL_STATEMENTS = [
    """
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
    """,
    """
    CREATE TABLE IF NOT EXISTS sessions (
        session_id TEXT PRIMARY KEY,
        messages_json TEXT,
        session_state_json TEXT,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        business_type TEXT,
        name TEXT,
        phone TEXT,
        address TEXT,
        products_json TEXT,
        descr TEXT,
        status TEXT,
        tenant_id INTEGER DEFAULT 1
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS clients (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT,
        phone TEXT UNIQUE,
        balance TEXT DEFAULT '0.00',
        source TEXT DEFAULT 'direct',
        tenant_id INTEGER DEFAULT 1,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        notes TEXT
    )
    """,
    """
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
        reminder_sent_24h INTEGER DEFAULT 0,
        reminder_sent_2h INTEGER DEFAULT 0,
        tenant_id INTEGER DEFAULT 1,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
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
    """
]


def init_target_db(db_path: str):
    if os.path.exists(db_path):
        os.remove(db_path)
    conn = sqlite3.connect(db_path)
    for ddl in DDL_STATEMENTS:
        conn.execute(ddl)
    conn.commit()
    conn.close()


def migrate_data():
    if not os.path.exists(SOURCE_DB):
        print(f"Error: {SOURCE_DB} not found!")
        return

    # Create safety backup
    shutil.copyfile(SOURCE_DB, BACKUP_DB)
    print(f"Safety backup created at: {BACKUP_DB}")

    src_conn = sqlite3.connect(SOURCE_DB)
    src_conn.row_factory = sqlite3.Row
    src_cur = src_conn.cursor()

    for key, cfg in DBS.items():
        db_path = cfg["path"]
        t_id = cfg["tenant_id"]
        print(f"\n==========================================")
        print(f"Migrating: {cfg['name']} -> {db_path} (tenant_id={t_id})")
        print(f"==========================================")

        init_target_db(db_path)
        dest_conn = sqlite3.connect(db_path)
        dest_cur = dest_conn.cursor()

        # 1. Users
        if key == "gladkaya":
            src_cur.execute("SELECT * FROM users WHERE username = 'gladkaya' OR role = 'admin'")
        elif key == "forma":
            src_cur.execute("SELECT * FROM users WHERE username LIKE '%potapova%' OR id = 3")
        else:
            src_cur.execute("SELECT * FROM users WHERE role = 'master' AND id = 2")
        users = src_cur.fetchall()
        for u in users:
            cols = [k for k in u.keys() if k != 'id']
            placeholders = ', '.join(['?'] * len(cols))
            sql = f"INSERT OR REPLACE INTO users ({', '.join(cols)}) VALUES ({placeholders})"
            dest_cur.execute(sql, [u[c] for c in cols])
        print(f"Users migrated: {len(users)}")

        # 2. Clients
        if key == "gladkaya":
            src_cur.execute("SELECT * FROM clients WHERE tenant_id = 1")
        elif key == "forma":
            src_cur.execute("SELECT * FROM clients WHERE tenant_id = 3 OR source = 'forma_potapova_csv'")
        else:
            src_cur.execute("SELECT * FROM clients WHERE tenant_id = 2 OR source LIKE '%cyberschool%'")
        clients = src_cur.fetchall()
        for c in clients:
            cols = [k for k in c.keys() if k != 'id']
            placeholders = ', '.join(['?'] * len(cols))
            sql = f"INSERT OR REPLACE INTO clients ({', '.join(cols)}) VALUES ({placeholders})"
            dest_cur.execute(sql, [c[col] for col in cols])
        print(f"Clients migrated: {len(clients)}")

        # 3. Bookings
        if key == "gladkaya":
            src_cur.execute("SELECT * FROM bookings WHERE tenant_id = 1")
        elif key == "forma":
            src_cur.execute("SELECT * FROM bookings WHERE tenant_id = 3")
        else:
            src_cur.execute("SELECT * FROM bookings WHERE tenant_id = 2 OR service_name LIKE '%урок%'")
        bookings = src_cur.fetchall()
        for b in bookings:
            cols = [k for k in b.keys() if k != 'id']
            placeholders = ', '.join(['?'] * len(cols))
            sql = f"INSERT OR REPLACE INTO bookings ({', '.join(cols)}) VALUES ({placeholders})"
            dest_cur.execute(sql, [b[col] for col in cols])
        print(f"Bookings migrated: {len(bookings)}")

        # 4. Cosmetic purchases
        if key == "gladkaya":
            src_cur.execute("SELECT * FROM cosmetic_purchases WHERE tenant_id = 1")
        elif key == "forma":
            src_cur.execute("SELECT * FROM cosmetic_purchases WHERE tenant_id = 3")
        else:
            src_cur.execute("SELECT * FROM cosmetic_purchases WHERE tenant_id = 2")
        cosmetics = src_cur.fetchall()
        for cp in cosmetics:
            cols = [k for k in cp.keys() if k != 'id']
            placeholders = ', '.join(['?'] * len(cols))
            sql = f"INSERT OR REPLACE INTO cosmetic_purchases ({', '.join(cols)}) VALUES ({placeholders})"
            dest_cur.execute(sql, [cp[col] for col in cols])
        print(f"Cosmetic purchases migrated: {len(cosmetics)}")

        # 5. Orders
        if key == "gladkaya":
            src_cur.execute("SELECT * FROM orders WHERE tenant_id = 1 OR business_type = 'gladkaya'")
        elif key == "forma":
            src_cur.execute("SELECT * FROM orders WHERE tenant_id = 3 OR business_type = 'forma'")
        else:
            src_cur.execute("SELECT * FROM orders WHERE tenant_id = 2 OR business_type IN ('new_generation', 'cyberschool')")
        orders = src_cur.fetchall()
        for o in orders:
            cols = [k for k in o.keys() if k != 'id']
            placeholders = ', '.join(['?'] * len(cols))
            sql = f"INSERT OR REPLACE INTO orders ({', '.join(cols)}) VALUES ({placeholders})"
            dest_cur.execute(sql, [o[col] for col in cols])
        print(f"Orders migrated: {len(orders)}")

        # 6. Sessions
        src_cur.execute("SELECT * FROM sessions")
        all_sessions = src_cur.fetchall()
        migrated_sessions = 0
        for s in all_sessions:
            sid = s['session_id'] or ''
            st = s['session_state_json'] or ''
            
            is_forma = ('Форма' in st or 'forma' in sid.lower() or 'Потапова' in st)
            is_it = ('кибер' in st.lower() or 'школ' in st.lower() or 'cyberschool' in sid.lower() or 'new_generation' in sid.lower())
            
            should_include = False
            if key == "forma" and is_forma:
                should_include = True
            elif key == "it_school" and is_it:
                should_include = True
            elif key == "gladkaya" and not is_forma and not is_it:
                should_include = True

            if should_include:
                dest_cur.execute(
                    "INSERT OR REPLACE INTO sessions (session_id, messages_json, session_state_json, updated_at) VALUES (?, ?, ?, ?)",
                    (s['session_id'], s['messages_json'], s['session_state_json'], s['updated_at'])
                )
                migrated_sessions += 1

        print(f"Sessions migrated: {migrated_sessions}")

        dest_conn.commit()
        dest_conn.close()

    src_conn.close()
    print("\nMigration completed successfully!")


if __name__ == '__main__':
    migrate_data()
