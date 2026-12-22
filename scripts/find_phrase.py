import glob
import sqlite3

phrases = ['биоплазм', 'самую дешевую процедуру', 'среду 25 ноября', '18:00']

for path in glob.glob('*.db') + glob.glob('*/*.db') + glob.glob('*/*/*.db'):
    try:
        con = sqlite3.connect(path)
        tables = [t[0] for t in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        if 'dialog_logs' in tables:
            for phrase in phrases:
                count = con.execute("SELECT count(*) FROM dialog_logs WHERE text LIKE ?", (f"%{phrase}%",)).fetchone()[0]
                if count > 0:
                    print(f"[{path}] has {count} entries for phrase '{phrase}'")
                    row = con.execute("SELECT id, session_id, role, text, created_at FROM dialog_logs WHERE text LIKE ? ORDER BY id DESC LIMIT 1", (f"%{phrase}%",)).fetchone()
                    print(f"   Latest: id={row[0]}, session={row[1]}, time={row[4]}, text={row[3][:80]}...")
    except Exception as e:
        pass
