import sqlite3, json
from pathlib import Path

BASE_DIR = Path(r'c:\Users\Admin\Documents\quét phòng trọ v1.1')
conn = sqlite3.connect(str(BASE_DIR / 'data' / 'phongtro.db'))
conn.row_factory = sqlite3.Row
c = conn.cursor()

# Check raw_messages for NGUỒN PHÒNG NV HOME around 08:08
c.execute("SELECT id, group_name, raw_text, images_json, created_at FROM raw_messages WHERE group_name LIKE '%NV HOME%' ORDER BY id DESC LIMIT 10")
print("=== RECENT NV HOME RAW MESSAGES ===")
for r in c.fetchall():
    imgs = json.loads(r['images_json'] or '[]')
    print(f"ID: {r['id']} | Imgs: {len(imgs)} | {r['created_at']}")
    print("  Text:\n", repr(r['raw_text']))

# Check pending_room_images for NGUỒN PHÒNG NV HOME
c.execute("SELECT id, group_name, raw_text, images_json, status, created_at FROM pending_room_images WHERE group_name LIKE '%NV HOME%' ORDER BY id DESC LIMIT 10")
print("\n=== RECENT NV HOME PENDING IMAGES ===")
for r in c.fetchall():
    imgs = json.loads(r['images_json'] or '[]')
    print(f"Pending ID: {r['id']} | Status: {r['status']} | Imgs: {len(imgs)} | {r['created_at']}")
    print("  Text:\n", repr(r['raw_text']))
