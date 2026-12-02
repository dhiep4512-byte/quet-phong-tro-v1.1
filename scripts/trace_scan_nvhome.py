# Let's see what messages were scanned for NV HOME in this scan session
# Room 464 (if any) and Room 465
import sqlite3, json
conn = sqlite3.connect(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db')
conn.row_factory = sqlite3.Row
c = conn.cursor()

c.execute("SELECT id, raw_text, images_json, created_at FROM raw_messages WHERE group_name = 'NGUỒN PHÒNG NV HOME' AND created_at >= '2026-11-17 08:00:00'")
raws = c.fetchall()
print("Raw messages in this scan:")
for r in raws:
    print(f"ID {r['id']} | {r['created_at']}")
    print(repr(r['raw_text'][:100]))

c.execute("SELECT id, group_name, raw_text, images_json, status, created_at FROM pending_room_images WHERE group_name = 'NGUỒN PHÒNG NV HOME' AND created_at >= '2026-11-17 08:00:00'")
pendings = c.fetchall()
print("\nPending images in this scan:")
for p in pendings:
    imgs = json.loads(p['images_json'] or '[]')
    print(f"Pending ID {p['id']} | Status: {p['status']} | Count: {len(imgs)} | {p['created_at']}")
    print(repr(p['raw_text']))
