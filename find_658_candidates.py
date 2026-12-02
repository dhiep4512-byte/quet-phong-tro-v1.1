import sqlite3
import json
import os
from PIL import Image

conn = sqlite3.connect('data/phongtro.db')
c = conn.cursor()

c.execute('SELECT id, group_name, raw_text, images_json, created_at, status FROM pending_room_images WHERE created_at >= "2026-11-19 09:26:00" AND created_at <= "2026-11-19 09:28:00"')
rows = c.fetchall()

print(f"Total pending rows in window: {len(rows)}")

all_pending_imgs = []
for row in rows:
    pid = row[0]
    imgs = json.loads(row[3]) if row[3] else []
    for idx, im in enumerate(imgs):
        all_pending_imgs.append((pid, idx, im.get('path', '')))

print(f"Total images across all pending in window: {len(all_pending_imgs)}")

# Check each image file
import shutil
artifact_dir = r'C:\Users\Admin\.gemini\antigravity\brain\bf1734bf-bdb1-4b1b-8b74-834fc7b4d4d7'

# Let's search all images in data/zalo_images with mtime between 1795080000 and 1795080500
folder = r'data/zalo_images'
import glob

recent_files = []
for f in glob.glob(os.path.join(folder, '*.*')):
    mt = os.path.getmtime(f)
    if 1795080000 <= mt <= 1795080500:
        recent_files.append((mt, f))

recent_files.sort(key=lambda x: x[0])
print(f"Total recent files in window (mtime 1795080000..1795080500): {len(recent_files)}")
for mt, f in recent_files:
    fn = os.path.basename(f)
    try:
        with Image.open(f) as im:
            dims = im.size
    except:
        dims = "err"
    print(f"{fn} | {mt:.1f} | {os.path.getsize(f)} | {dims}")
