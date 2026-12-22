#!/usr/bin/env python3
"""
Скрипт ротации внутренних секретов AIDA (Фаза 0):
- ADMIN_API_KEY (64 hex)
- SESSION_SECRET_KEY (64 hex)
- Пароль пользователя gladkaya (CRM_PASSWORD) в .env и всех базах SQLite
"""
import glob
import hashlib
import os
import re
import secrets
import sqlite3
import string
import sys

def generate_safe_password(length=22) -> str:
    chars = string.ascii_letters + string.digits + "-_+"
    while True:
        pwd = "".join(secrets.choice(chars) for _ in range(length))
        if (any(c.islower() for c in pwd) and
            any(c.isupper() for c in pwd) and
            any(c.isdigit() for c in pwd) and
            any(c in "-_+" for c in pwd)):
            return pwd

def hash_password(password: str) -> str:
    salt = os.urandom(16)
    key = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 100000)
    return f"pbkdf2_sha256$100000${salt.hex()}${key.hex()}"

def update_env_file(env_path: str, updates: dict[str, str]):
    if not os.path.exists(env_path):
        lines = []
    else:
        with open(env_path, "r", encoding="utf-8") as f:
            lines = f.readlines()

    updated_keys = set()
    new_lines = []
    for line in lines:
        stripped = line.strip()
        matched = False
        for k, v in updates.items():
            if re.match(rf"^{k}\s*=", stripped):
                new_lines.append(f"{k}={v}\n")
                updated_keys.add(k)
                matched = True
                break
        if not matched:
            new_lines.append(line)

    for k, v in updates.items():
        if k not in updated_keys:
            new_lines.append(f"{k}={v}\n")

    with open(env_path, "w", encoding="utf-8") as f:
        f.writelines(new_lines)

def update_sqlite_passwords(base_dir: str, username: str, password_hash: str):
    updated_dbs = []
    db_paths = glob.glob(os.path.join(base_dir, "*.db")) + glob.glob(os.path.join(base_dir, "tenants", "*.db"))
    for db_path in db_paths:
        try:
            conn = sqlite3.connect(db_path)
            cur = conn.cursor()
            cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='users'")
            if cur.fetchone():
                cur.execute("SELECT id FROM users WHERE username = ?", (username,))
                rows = cur.fetchall()
                if rows:
                    cur.execute("UPDATE users SET password_hash = ? WHERE username = ?", (password_hash, username))
                    conn.commit()
                    updated_dbs.append(db_path)
            conn.close()
        except Exception as e:
            print(f"[!] Ошибка при обновлении {db_path}: {e}", file=sys.stderr)
    return updated_dbs

def main():
    base_dir = sys.argv[1] if len(sys.argv) > 1 else "."
    base_dir = os.path.abspath(base_dir)
    env_path = os.path.join(base_dir, ".env")

    print(f"[*] Ротация секретов в каталоге: {base_dir}")

    new_admin_key = secrets.token_hex(32)
    new_session_secret = secrets.token_hex(32)
    new_crm_password = generate_safe_password(22)
    new_pwd_hash = hash_password(new_crm_password)

    # 1. Обновляем SQLite
    updated_dbs = update_sqlite_passwords(base_dir, "gladkaya", new_pwd_hash)
    print(f"[+] Обновлен хеш пользователя gladkaya в базах ({len(updated_dbs)}):")
    for db in updated_dbs:
        print(f"    - {db}")

    # 2. Обновляем .env
    env_updates = {
        "ADMIN_API_KEY": new_admin_key,
        "SESSION_SECRET_KEY": new_session_secret,
        "CRM_PASSWORD": new_crm_password,
    }
    update_env_file(env_path, env_updates)
    print(f"[+] Файл .env обновлен: {env_path}")

    print("\n" + "="*60)
    print("НОВЫЕ СЕКРЕТЫ (СОХРАНИТЕ В БЕЗОПАСНОМ МЕСТЕ):")
    print(f"ADMIN_API_KEY={new_admin_key}")
    print(f"SESSION_SECRET_KEY={new_session_secret}")
    print(f"CRM_PASSWORD={new_crm_password}")
    print("="*60 + "\n")

if __name__ == "__main__":
    main()
