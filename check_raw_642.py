import sqlite3
import json

conn = sqlite3.connect('data/phongtro.db')
c = conn.cursor()

c.execute("SELECT id, raw_text, images_json FROM raw_messages WHERE id IN (641, 642, 655)")
rows = c.fetchall()

for r in rows:
    imgs = json.loads(r[2]) if r[2] else []
    print(f"Raw {r[0]}: {len(imgs)} imgs | text: {(r[1] or '')[:60].replace(chr(10), ' ')}")
    for idx, im in enumerate(imgs):
        print(f"   [{idx:02d}] {im.get('path')}")
