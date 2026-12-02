import sqlite3
import json
from pathlib import Path

conn = sqlite3.connect('data/phongtro.db')
c = conn.cursor()

c.execute('SELECT id, images_json FROM pending_room_images WHERE status = "pending"')
rows = c.fetchall()

pending_files = []
for pid, img_json in rows:
    try:
        items = json.loads(img_json or '[]')
        for it in items:
            p = it.get('path')
            if p:
                pending_files.append((pid, Path(p).name))
    except Exception as e:
        pass

print(f"Total pending image references: {len(pending_files)}")
unique_pending = list(set([f[1] for f in pending_files]))
print(f"Unique files in pending: {len(unique_pending)}")
for f in unique_pending[:20]:
    print("  ", f)
