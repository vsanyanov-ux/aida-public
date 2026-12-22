# -*- coding: utf-8 -*-
import os
import sqlite3
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from core.security import hash_password

def seed_admin():
    admin_pwd = os.getenv("ADMIN_CRM_PASSWORD") or os.getenv("ADMIN_PASSWORD") or "admin"
    pwd_hash = hash_password(admin_pwd)

    db_paths = [
        os.path.join(PROJECT_ROOT, "gladkaya.db"),
        os.path.join(PROJECT_ROOT, "test.db"),
        os.path.join(PROJECT_ROOT, "crm.db"),
        r"c:\Users\vanya\Antigravity Projects\Corporate\CRM\test.db",
    ]
    for full_path in db_paths:
        if not os.path.exists(full_path):
            continue
        conn = sqlite3.connect(full_path)
        cursor = conn.cursor()
        # 1. Обновляем роль gladkaya до master (косметолог), чтобы кокпит был скрыт
        cursor.execute("UPDATE users SET role = 'master' WHERE username = 'gladkaya'")
        # 2. Гарантируем учетку admin с ролью admin
        existing = cursor.execute("SELECT id FROM users WHERE username = 'admin'").fetchone()
        if existing:
            cursor.execute("UPDATE users SET role = 'admin', password_hash = ? WHERE username = 'admin'", (pwd_hash,))
            user_id = existing[0]
        else:
            cursor.execute(
                """
                INSERT INTO users (username, password_hash, full_name, phone, salon_address, role)
                VALUES ('admin', ?, 'Главный Администратор', '', '', 'admin')
                """,
                (pwd_hash,)
            )
            user_id = cursor.lastrowid
        conn.commit()
        users = cursor.execute("SELECT id, username, role FROM users").fetchall()
        print(f"[{os.path.basename(full_path)}] users: {users}")
        conn.close()

if __name__ == "__main__":
    seed_admin()
