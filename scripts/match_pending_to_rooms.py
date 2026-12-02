# Let's inspect all pending images for NV HOME (1391-1399) and see how they match Room 464 and 465
import sqlite3, json

conn = sqlite3.connect(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db')
conn.row_factory = sqlite3.Row
c = conn.cursor()

c.execute("SELECT id, raw_message_id, title, address, images_json FROM rooms WHERE id IN (464, 465)")
rooms = c.fetchall()
for rm in rooms:
    print(f"Room #{rm['id']} | Address: {rm['address']} | Raw ID: {rm['raw_message_id']}")

c.execute("SELECT id, raw_text, images_json FROM pending_room_images WHERE group_name = 'NGUỒN PHÒNG NV HOME' AND status = 'pending'")
pendings = c.fetchall()
print(f"\nTotal pending groups for NV HOME: {len(pendings)}")
for p in pendings:
    imgs = json.loads(p['images_json'] or '[]')
    print(f"Pending #{p['id']} | Count: {len(imgs)} | Text: {repr(p['raw_text'][:50])}")
