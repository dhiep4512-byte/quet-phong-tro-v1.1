import sqlite3, json

conn = sqlite3.connect(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db')
conn.row_factory = sqlite3.Row
c = conn.cursor()

# Check room 475 and 476
c.execute("SELECT id, raw_message_id, group_name, title, address, price, images_json, created_at FROM rooms WHERE id IN (475, 476) ORDER BY id")
rooms = c.fetchall()
print("=== ROOMS 475, 476 ===")
for r in rooms:
    print(dict(r))

# Check raw_messages for those IDs
raw_ids = [r['raw_message_id'] for r in rooms]
if raw_ids:
    placeholders = ','.join('?' * len(raw_ids))
    c.execute(f"SELECT id, group_name, raw_text, images_json, created_at FROM raw_messages WHERE id IN ({placeholders})", raw_ids)
    print("\n=== RAW MESSAGES ===")
    for raw in c.fetchall():
        imgs = json.loads(raw['images_json'] or '[]')
        print(f"ID {raw['id']} | Group: {raw['group_name']} | Imgs: {len(imgs)} | {raw['created_at']}")
        print("Text snippet:\n", repr(raw['raw_text'][:200]))

# Check raw_messages around those raw_ids
min_id = min(raw_ids) - 5 if raw_ids else 0
max_id = max(raw_ids) + 5 if raw_ids else 0
c.execute("SELECT id, group_name, raw_text, images_json, created_at FROM raw_messages WHERE id BETWEEN ? AND ? ORDER BY id", (min_id, max_id))
print("\n=== RAW MESSAGES AROUND ===")
for raw in c.fetchall():
    imgs = json.loads(raw['images_json'] or '[]')
    print(f"ID {raw['id']} | Group: {raw['group_name']} | Imgs: {len(imgs)} | {raw['created_at']}")
    print("  ", repr(raw['raw_text'][:80]))

# Check recent pending_room_images
c.execute("SELECT id, group_name, raw_text, images_json, status, created_at FROM pending_room_images ORDER BY id DESC LIMIT 15")
print("\n=== LATEST PENDING IMAGES ===")
for p in c.fetchall():
    imgs = json.loads(p['images_json'] or '[]')
    print(f"Pending #{p['id']} | Group: {p['group_name']} | Imgs: {len(imgs)} | Status: {p['status']} | {p['created_at']}")
    print("  Text:", repr(p['raw_text'][:80]))
