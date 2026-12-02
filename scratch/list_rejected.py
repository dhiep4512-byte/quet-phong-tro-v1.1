import sqlite3

db = sqlite3.connect(r'C:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db')
db.row_factory = sqlite3.Row

rows = db.execute("SELECT id, title, status FROM rooms WHERE status = 'rejected'").fetchall()
print(f"Total rejected rooms: {len(rows)}")
for r in rows:
    print(f"  Room {r['id']}: {r['title'][:50]}")

db.close()
