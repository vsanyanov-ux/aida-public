import os
import sys
import sqlite3
from pathlib import Path

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

PROJECT_ROOT = Path(r"c:\Users\vanya\Antigravity Projects\Corporate\AI Admin")
GLADKAYA_DB = PROJECT_ROOT / "gladkaya.db"
CRM_DB = PROJECT_ROOT / "crm.db"

def fix_databases():
    print("🛠️ Применение исправлений в базы данных...")
    
    for db_path in [GLADKAYA_DB, CRM_DB]:
        if not db_path.exists():
            continue
        print(f"\n📂 Обработка базы: {db_path.name}")
        conn = sqlite3.connect(db_path)
        cur = conn.cursor()
        
        # 1. Update Vladimir to full name "Владимир Аньянов"
        cur.execute("UPDATE clients SET name = 'Владимир Аньянов' WHERE phone = '79001312982' OR (name = 'Владимир' AND phone LIKE '%9001312982%')")
        print("  ✅ Обновлено ФИО: Владимир -> Владимир Аньянов (79001312982)")
        
        # 2. Fix ID 25 (typo phone 8901312982 -> duplicate of Vladimir, remove or mark)
        cur.execute("DELETE FROM clients WHERE phone = '8901312982'")
        print("  ✅ Удален битый дубликат номера 8901312982")
        
        # 3. Fix ID 15 Сестренка phone typo (796044888899 -> 79604488889)
        cur.execute("UPDATE clients SET phone = '79604488889' WHERE phone = '796044888899'")
        print("  ✅ Исправлен номер Сестренка: 796044888899 -> 79604488889")
        
        # 4. Clean up test records if needed
        cur.execute("DELETE FROM clients WHERE name = 'Без имени' AND phone = '79001311111'")
        print("  ✅ Очищена тестовая запись 'Без имени'")

        conn.commit()
        conn.close()
        
    print("\n✨ Все исправления успешно применены!")

if __name__ == "__main__":
    fix_databases()
