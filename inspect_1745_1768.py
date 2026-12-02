import sqlite3
import json
import os
import shutil

conn = sqlite3.connect('data/phongtro.db')
c = conn.cursor()

c.execute("SELECT id, raw_text, images_json, created_at FROM pending_room_images WHERE id >= 1745 AND id <= 1768")
rows = c.fetchall()

artifact_dir = r'C:\Users\Admin\.gemini\antigravity\brain\bf1734bf-bdb1-4b1b-8b74-834fc7b4d4d7'
src_dir = r'data/zalo_images'

print(f"Total rows in range: {len(rows)}")
for r in rows:
    imgs = json.loads(r[2]) if r[2] else []
    print(f"\n--- Pending ID {r[0]} ({len(imgs)} imgs) [time: {r[3]}] text: {(r[1] or '')[:30].replace(chr(10), ' ')} ---")
    for idx, im in enumerate(imgs):
        p = im.get('path', '')
        bn = os.path.basename(p)
        print(f"  [{idx}] {bn}")
