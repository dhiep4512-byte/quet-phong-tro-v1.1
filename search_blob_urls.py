import sqlite3
import json

conn = sqlite3.connect('data/phongtro.db')
c = conn.cursor()

c.execute("SELECT id, images_json FROM pending_room_images WHERE images_json LIKE '%blob:https://chat.zalo.me%'")
rows = c.fetchall()
print(f"Pending rows with blob url: {len(rows)}")
for r in rows:
    imgs = json.loads(r[1]) if r[1] else []
    print(f"Pending {r[0]}: count={len(imgs)}")
    for i, im in enumerate(imgs):
        print(f"   [{i}] {im.get('path')} | {im.get('source_url')}")

c.execute("SELECT id, images_json FROM raw_messages WHERE images_json LIKE '%blob:https://chat.zalo.me%'")
rows2 = c.fetchall()
print(f"Raw rows with blob url: {len(rows2)}")
for r in rows2:
    imgs = json.loads(r[1]) if r[1] else []
    print(f"Raw {r[0]}: count={len(imgs)}")
    for i, im in enumerate(imgs):
        print(f"   [{i}] {im.get('path')} | {im.get('source_url')}")
