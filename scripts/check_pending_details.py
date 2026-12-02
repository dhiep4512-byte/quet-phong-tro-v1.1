import sqlite3, json
from pathlib import Path

BASE_DIR = Path(r'c:\Users\Admin\Documents\quét phòng trọ v1.1')
conn = sqlite3.connect(str(BASE_DIR / 'data' / 'phongtro.db'))
conn.row_factory = sqlite3.Row
c = conn.cursor()

c.execute("SELECT id, group_name, raw_text, images_json, created_at FROM pending_room_images WHERE id BETWEEN 1390 AND 1410 ORDER BY id")
for r in c.fetchall():
    imgs = json.loads(r['images_json'] or '[]')
    print(f"ID {r['id']} | Group: {r['group_name']} | Count: {len(imgs)}")
    print("  Text:", repr(r['raw_text']))
    if imgs:
        print("  Sample img path:", imgs[0].get('path'))
