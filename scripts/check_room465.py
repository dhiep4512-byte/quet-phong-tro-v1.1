import sqlite3, json
from pathlib import Path

BASE_DIR = Path(r'c:\Users\Admin\Documents\quét phòng trọ v1.1')
conn = sqlite3.connect(str(BASE_DIR / 'data' / 'phongtro.db'))
conn.row_factory = sqlite3.Row
c = conn.cursor()

# Check room 465
c.execute('SELECT id, raw_message_id, group_name, title, address, price, images_json, created_at FROM rooms WHERE id = 465')
r = c.fetchone()
if r:
    r_dict = dict(r)
    print("=== ROOM 465 ===")
    print("ID:", r_dict['id'])
    print("raw_message_id:", r_dict['raw_message_id'])
    print("group_name:", r_dict['group_name'])
    print("title:", r_dict['title'])
    print("address:", r_dict['address'])
    print("price:", r_dict['price'])
    print("created_at:", r_dict['created_at'])
    print("images_json:", r_dict['images_json'])
    
    # Check corresponding raw_message
    c.execute('SELECT id, group_name, raw_text, images_json, created_at FROM raw_messages WHERE id = ?', (r_dict['raw_message_id'],))
    raw = c.fetchone()
    if raw:
        raw_dict = dict(raw)
        print("\n=== RAW MESSAGE", raw_dict['id'], "===")
        print("created_at:", raw_dict['created_at'])
        print("images_json:", raw_dict['images_json'])
        print("raw_text:\n", raw_dict['raw_text'])
    
    # Check adjacent raw messages
    c.execute('SELECT id, group_name, images_json, raw_text, created_at FROM raw_messages WHERE id BETWEEN ? AND ? ORDER BY id', 
              (r_dict['raw_message_id'] - 3, r_dict['raw_message_id'] + 5))
    print("\n=== RAW MESSAGES AROUND", r_dict['raw_message_id'], "===")
    for row in c.fetchall():
        imgs = json.loads(row['images_json'] or '[]')
        marker = " <--- ROOM 465" if row['id'] == r_dict['raw_message_id'] else ""
        print(f"ID: {row['id']} | Group: {row['group_name']} | Imgs: {len(imgs)} | {row['created_at']}{marker}")
        print("  Text snippet:", (row['raw_text'] or '').replace('\n', ' ')[:100])
else:
    print("Room 465 not found!")
    # Show max room ID
    c.execute('SELECT MAX(id) FROM rooms')
    print("Max room id:", c.fetchone()[0])
    c.execute('SELECT id, group_name, title, created_at FROM rooms ORDER BY id DESC LIMIT 5')
    for row in c.fetchall():
        print(dict(row))

# Check pending_room_images as well
c.execute('SELECT id, group_name, raw_text, images_json, status, created_at FROM pending_room_images ORDER BY id DESC LIMIT 5')
pending = c.fetchall()
print("\n=== RECENT PENDING IMAGES ===")
for p in pending:
    imgs = json.loads(p['images_json'] or '[]')
    print(f"Pending ID: {p['id']} | Group: {p['group_name']} | Status: {p['status']} | Imgs: {len(imgs)} | {p['created_at']}")
    print("  Text:", (p['raw_text'] or '').replace('\n', ' ')[:80])
