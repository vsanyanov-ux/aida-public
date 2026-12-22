import sqlite3
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
db_path = PROJECT_ROOT / "crm.db"

conn = sqlite3.connect(str(db_path))
conn.row_factory = sqlite3.Row

# Check all salon WhatsApp orders
rows = conn.execute('SELECT * FROM orders WHERE business_type="salon" ORDER BY id DESC').fetchall()
print(f"Salon orders: {len(rows)}")
for r in rows:
    print(dict(r))

conn.close()