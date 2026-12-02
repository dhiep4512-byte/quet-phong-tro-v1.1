import sqlite3, json

conn = sqlite3.connect(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db')
conn.row_factory = sqlite3.Row
c = conn.cursor()

c.execute("SELECT id, raw_message_id, title, address, price, images_json FROM rooms WHERE id IN (479, 480)")
for r in c.fetchall():
    print(f"Room #{r['id']} | Address: {r['address']} | Raw ID: {r['raw_message_id']} | Price: {r['price']}")

c.execute("SELECT id, raw_text, images_json FROM pending_room_images WHERE id IN (1483, 1485, 1486)")
for p in c.fetchall():
    imgs = json.loads(p['images_json'])
    print(f"Pending #{p['id']} | Count: {len(imgs)} | Text: {repr(p['raw_text'][:60])}")
