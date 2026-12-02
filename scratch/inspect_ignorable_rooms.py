import sqlite3

db = sqlite3.connect(r'C:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db')
db.row_factory = sqlite3.Row

rows = db.execute('''
    SELECT r.id as room_id, r.raw_message_id, r.title, r.status, rm.is_ignorable, 
           json_array_length(r.images_json) as img_count,
           rm.raw_text
    FROM rooms r
    JOIN raw_messages rm ON r.raw_message_id = rm.id
    WHERE rm.is_ignorable = 1
    ORDER BY r.id
''').fetchall()

print(f"Total rooms with rm.is_ignorable=1: {len(rows)}")
by_status = {}
for r in rows:
    by_status[r['status']] = by_status.get(r['status'], 0) + 1

print("By status:", by_status)
print("\nFirst 10:")
for r in rows[:10]:
    txt = (r['raw_text'] or '').replace('\n', ' ')[:60]
    print(f"Room {r['room_id']}: status={r['status']}, imgs={r['img_count']}, text={repr(txt)}")

print("\nLast 10:")
for r in rows[-10:]:
    txt = (r['raw_text'] or '').replace('\n', ' ')[:60]
    print(f"Room {r['room_id']}: status={r['status']}, imgs={r['img_count']}, text={repr(txt)}")

db.close()
