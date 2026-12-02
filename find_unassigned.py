import sqlite3
import json
import os
from PIL import Image

conn = sqlite3.connect('data/phongtro.db')
c = conn.cursor()

pending_ids = [1708, 1726, 1729, 1732, 1736, 1738, 1740, 1746, 1747, 1750, 1768]

all_imgs = []
for pid in pending_ids:
    c.execute('SELECT images_json FROM pending_room_images WHERE id = ?', (pid,))
    r = c.fetchone()
    if r and r[0]:
        imgs = json.loads(r[0])
        for idx, im in enumerate(imgs):
            all_imgs.append((pid, idx, im.get('path')))

print(f"Total pending images across major batches: {len(all_imgs)}")

# Let's check which images are NOT assigned to any room yet
unassigned = []
for pid, idx, p in all_imgs:
    if not p:
        continue
    h = os.path.basename(p).split('.')[0]
    c.execute(f"SELECT id, address FROM rooms WHERE images_json LIKE '%{h}%'")
    rms = c.fetchall()
    if not rms:
        unassigned.append((pid, idx, p))

print(f"Total unassigned images: {len(unassigned)}")
for pid, idx, p in unassigned:
    print(f"P{pid}[{idx}]: {p}")
