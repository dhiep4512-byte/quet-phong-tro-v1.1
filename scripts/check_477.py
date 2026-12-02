import sqlite3, json

conn = sqlite3.connect(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db')
conn.row_factory = sqlite3.Row
c = conn.cursor()

# Check room 477
c.execute("SELECT id, raw_message_id, group_name, title, address, price, images_json, created_at FROM rooms WHERE id = 477")
r = c.fetchone()
if r:
    r_dict = dict(r)
    print("=== ROOM 477 ===")
    for k, v in r_dict.items():
        print(f"{k}: {v}")
    
    # Check corresponding raw_message
    c.execute("SELECT id, group_name, raw_text, images_json, created_at FROM raw_messages WHERE id = ?", (r_dict['raw_message_id'],))
    raw = c.fetchone()
    if raw:
        raw_dict = dict(raw)
        print("\n=== RAW MESSAGE ===")
        print(f"ID: {raw_dict['id']} | Group: {raw_dict['group_name']} | Created: {raw_dict['created_at']}")
        print("Images:", raw_dict['images_json'])
        print("Text:\n", raw_dict['raw_text'])
    
    # Check raw_messages around
    c.execute("SELECT id, group_name, images_json, raw_text, created_at FROM raw_messages WHERE id BETWEEN ? AND ? ORDER BY id", 
              (r_dict['raw_message_id'] - 3, r_dict['raw_message_id'] + 3))
    print("\n=== RAW MESSAGES AROUND ===")
    for row in c.fetchall():
        imgs = json.loads(row['images_json'] or '[]')
        marker = " <--- ROOM 477" if row['id'] == r_dict['raw_message_id'] else ""
        print(f"ID: {row['id']} | Group: {row['group_name']} | Imgs: {len(imgs)} | {row['created_at']}{marker}")
        print("  ", repr((row['raw_text'] or '')[:70]))
else:
    print("Room 477 not found!")
    c.execute("SELECT MAX(id) FROM rooms")
    print("Max room id:", c.fetchone()[0])

# Check pending_room_images created around the same time
c.execute("SELECT id, group_name, raw_text, images_json, status, created_at FROM pending_room_images WHERE created_at >= '2026-11-17 08:45:00' ORDER BY id DESC LIMIT 15")
print("\n=== PENDING IMAGES AROUND THAT TIME ===")
for p in c.fetchall():
    imgs = json.loads(p['images_json'] or '[]')
    print(f"Pending #{p['id']} | Group: {p['group_name']} | Imgs: {len(imgs)} | Status: {p['status']} | {p['created_at']}")
    print("  Text:", repr((p['raw_text'] or '')[:70]))
