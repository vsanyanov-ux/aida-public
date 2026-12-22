import sqlite3
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
db_path = "/app/crm.db" if os.path.exists("/app/crm.db") else str(PROJECT_ROOT / "crm.db")

conn = sqlite3.connect(db_path)
cursor = conn.cursor()
cursor.execute("SELECT session_id, messages_json FROM sessions WHERE session_id LIKE '%79281518795%'")
rows = cursor.fetchall()
print("ROWS FOR 79281518795:", rows)
conn.close()
