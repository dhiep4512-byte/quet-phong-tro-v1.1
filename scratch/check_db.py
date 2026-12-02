import sqlite3
from pathlib import Path

db_path = Path(r"c:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db")
conn = sqlite3.connect(db_path)
conn.row_factory = sqlite3.Row
cur = conn.cursor()

print("--- RECENT RAW MESSAGES ---")
for r in cur.execute("SELECT id, group_name, raw_text, status, is_ignorable, created_at FROM raw_messages ORDER BY id DESC LIMIT 10"):
    print(f"ID={r['id']} | Group={r['group_name']} | Status={r['status']} | Date={r['created_at']}")
    print(f"Text: {r['raw_text']!r}\n")

print("--- SCAN TRACKING ---")
try:
    for r in cur.execute("SELECT * FROM scan_tracking"):
        print(dict(r))
except Exception as e:
    print("scan_tracking error:", e)
