import sqlite3
import json

conn = sqlite3.connect('data/phongtro.db')
c = conn.cursor()

c.execute("SELECT id, raw_text, images_json, status, created_at FROM pending_room_images ORDER BY id DESC")
rows = c.fetchall()
print(f"Total pending_room_images rows: {len(rows)}")

# Check any pending row that has raw_text mentioning Kim Giang, 806, 201, Thu Hà, or created around 09:26..09:28
for r in rows:
    txt = (r[1] or "").replace('\n', ' ')
    imgs = json.loads(r[2]) if r[2] else []
    if 'kim giang' in txt.lower() or '806' in txt or '201' in txt or 'thu hà' in txt.lower() or 'hà' in txt.lower():
        print(f"Match txt ID {r[0]}: {r[4]} | count={len(imgs)} | {txt[:50]}")
    elif r[4] >= '2026-11-19 09:26:00' and r[4] <= '2026-11-19 09:28:00':
        if len(imgs) > 0:
            print(f"Window ID {r[0]}: {r[4]} | count={len(imgs)} | {txt[:40]}")
