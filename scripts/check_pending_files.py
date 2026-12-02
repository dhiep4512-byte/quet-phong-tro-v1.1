import sqlite3, json, os

conn = sqlite3.connect(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db')
conn.row_factory = sqlite3.Row
c = conn.cursor()

c.execute("SELECT id, raw_text, images_json FROM pending_room_images WHERE id BETWEEN 1391 AND 1399")
for r in c.fetchall():
    imgs = json.loads(r['images_json'] or '[]')
    print(f"Pending ID {r['id']} | text: {repr(r['raw_text'])}")
    for img in imgs:
        p = img.get('path')
        print(f"   file: {p} (exists: {os.path.exists(p) if p else False})")
