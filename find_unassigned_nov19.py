import sqlite3
import json
from pathlib import Path
import datetime

conn = sqlite3.connect('data/phongtro.db')
c = conn.cursor()

c.execute('SELECT images_json FROM rooms')
assigned_images = set()
for r in c.fetchall():
    try:
        items = json.loads(r[0] or '[]')
        for it in items:
            p = it.get('path')
            if p:
                assigned_images.add(Path(p).name)
    except Exception:
        pass

print(f"Total assigned image filenames across all rooms: {len(assigned_images)}")

img_dir = Path("data/zalo_images")
unassigned = []
for p in img_dir.iterdir():
    if p.is_file() and p.suffix.lower() in ['.jpg', '.png']:
        if p.name not in assigned_images:
            mt = p.stat().st_mtime
            dt = datetime.datetime.fromtimestamp(mt, tz=datetime.timezone.utc)
            if dt.day == 19 and dt.month == 11:
                unassigned.append((mt, p.name, p.stat().st_size))

unassigned.sort()
print(f"Total unassigned images on Nov 19: {len(unassigned)}")
for mt, name, sz in unassigned:
    dt = datetime.datetime.fromtimestamp(mt, tz=datetime.timezone.utc)
    print(f"{dt.strftime('%H:%M:%S')} | {name} | size={sz}")
