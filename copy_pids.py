import sqlite3
import json
import os
import shutil

conn = sqlite3.connect('data/phongtro.db')
c = conn.cursor()

pids = [1736, 1738, 1740]
artifact_dir = r'C:\Users\Admin\.gemini\antigravity\brain\bf1734bf-bdb1-4b1b-8b74-834fc7b4d4d7'
src_dir = r'data/zalo_images'

for pid in pids:
    c.execute('SELECT images_json FROM pending_room_images WHERE id = ?', (pid,))
    row = c.fetchone()
    if row and row[0]:
        imgs = json.loads(row[0])
        for idx, im in enumerate(imgs):
            fn = os.path.basename(im.get('path', ''))
            src = os.path.join(src_dir, fn)
            dst = os.path.join(artifact_dir, f"pend_{pid}_{idx}_{fn}")
            if os.path.exists(src):
                shutil.copy2(src, dst)
                print(f"Copied pend_{pid}_{idx}_{fn}")
