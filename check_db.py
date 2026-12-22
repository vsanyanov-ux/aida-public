import sqlite3
import os

db_paths = [
    r"C:\Users\vanya\Antigravity Projects\Corporate\AI Admin\crm.db",
    r"C:\Users\vanya\Antigravity Projects\Corporate\AI Admin\database\gladkaya\crm.db",
    r"C:\Users\vanya\Antigravity Projects\Corporate\AI Admin\gladkaya.db",
    r"C:\Users\vanya\Antigravity Projects\Corporate\AI Admin\tenants\alexandra_tmp.db",
    r"C:\Users\vanya\Antigravity Projects\Corporate\AI Admin\test.db",
]

for db_path in db_paths:
    if not os.path.exists(db_path):
        print(f"{db_path}: NOT FOUND")
        continue
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
    tables = cursor.fetchall()
    cursor.execute("SELECT * FROM sqlite_master WHERE type='index'")
    indexes = cursor.fetchall()
    # Check for alembic_version table
    cursor.execute("SELECT * FROM alembic_version" if "alembic_version" in [t[0] for t in tables] else "NO ALEMBIC_VERSION TABLE")
    try:
        version = cursor.execute("SELECT * FROM alembic_version").fetchone()
    except:
        version = "NO ALEMBIC_VERSION TABLE"
    
    print(f"\n=== {os.path.relpath(db_path, r'C:\\Users\\vanya\\Antigravity Projects\\Corporate\\AI Admin')} ===")
    print(f"Tables: {[t[0] for t in tables]}")
    print(f"Alembic version: {version}")
    conn.close()