import sqlite3

db = sqlite3.connect(r'C:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db')
db.row_factory = sqlite3.Row

rows = db.execute('''
    SELECT r.id, r.raw_message_id, r.title, r.status, r.address, r.price, rm.raw_text,
           json_array_length(r.images_json) as img_count
    FROM rooms r
    LEFT JOIN raw_messages rm ON r.raw_message_id = rm.id
    WHERE (r.address IS NULL OR r.address = '')
      AND (r.price IS NULL OR r.price = '')
      AND (r.district IS NULL OR r.district = '')
''').fetchall()

print(f"Total rooms with NO address, NO price, NO district: {len(rows)}")
for r in rows:
    txt = (r['raw_text'] or '').replace('\n', ' ')[:70]
    print(f"Room {r['id']}: status={r['status']}, imgs={r['img_count']}, title={r['title']}")
    print(f"   text: {txt}")

db.close()
