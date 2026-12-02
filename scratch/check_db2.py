import sqlite3
from pathlib import Path

db_path = Path(r"c:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db")
conn = sqlite3.connect(db_path)
conn.row_factory = sqlite3.Row
cur = conn.cursor()

print("--- PENDING / IGNORED MESSAGES ---")
for r in cur.execute("SELECT id, group_name, raw_text, status, is_ignorable FROM raw_messages WHERE group_name LIKE '%LAN GẤU%' ORDER BY id DESC LIMIT 20"):
    print(f"ID={r['id']} | Status={r['status']} | Ignorable={r['is_ignorable']}")
    print(f"Text: {r['raw_text']!r}\n")
