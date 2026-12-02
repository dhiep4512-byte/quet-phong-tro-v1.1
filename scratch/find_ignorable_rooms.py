import sqlite3
import sys
sys.path.insert(0, r'C:\Users\Admin\Documents\quét phòng trọ v1.1')

db = sqlite3.connect(r'C:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db')
db.row_factory = sqlite3.Row

rows = db.execute('''
    SELECT r.id as room_id, r.title, r.status, rm.is_ignorable, 
           rm.raw_text,
           json_array_length(r.images_json) as num_images
    FROM rooms r
    JOIN raw_messages rm ON r.raw_message_id = rm.id
    WHERE rm.is_ignorable = 1
''').fetchall()

print(f"Rooms created from ignorable messages: {len(rows)}")
for row in rows:
    room_id = row["room_id"]
    status = row["status"]
    title = row["title"][:60] if row["title"] else "(no title)"
    num_img = row["num_images"]
    text = repr(row["raw_text"][:80]) if row["raw_text"] else "(empty)"
    print(f"\n  Room {room_id}: status={status}, images={num_img}")
    print(f"    title: {title}")
    print(f"    text:  {text}")

db.close()
