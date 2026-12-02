import sqlite3, pathlib, json

proj = pathlib.Path(r"C:/Users/Admin/Documents/quét phòng trọ v1.1")
conn = sqlite3.connect(str(proj / 'data' / 'phongtro.db'))
conn.row_factory = sqlite3.Row
cur = conn.cursor()

print("--- ROOM 769 ---")
cur.execute("SELECT id, raw_message_id, address, original_text, images_json FROM rooms WHERE id = 769")
room = cur.fetchone()
if room:
    print("Room ID:", room['id'])
    print("Raw message ID:", room['raw_message_id'])
    print("Address:", room['address'])
    print("Images count in room:", len(json.loads(room['images_json'] or '[]')))
    for img in json.loads(room['images_json'] or '[]'):
        print("  ", img)

print("\n--- PENDING ROOM IMAGES MATCHING GROUP OR TIME ---")
cur.execute("SELECT id, fingerprint, group_name, raw_text, images_json, room_id, created_at FROM pending_room_images WHERE group_name = 'NGUỒN PHÒNG NV HOME'")
rows = cur.fetchall()
print(f"Total pending in NGUỒN PHÒNG NV HOME: {len(rows)}")
for r in rows:
    imgs = json.loads(r['images_json'] or '[]')
    print(r['id'], "imgs:", len(imgs), "room_id:", r['room_id'], "created:", r['created_at'], repr(r['raw_text'][:50]))

print("\n--- ALL PENDING ROOM IMAGES WHERE room_id IS NULL OR room_id = 769 ---")
cur.execute("SELECT id, fingerprint, group_name, raw_text, images_json, room_id, created_at FROM pending_room_images WHERE room_id = 769")
for r in cur.fetchall():
    print(dict(r))

conn.close()
