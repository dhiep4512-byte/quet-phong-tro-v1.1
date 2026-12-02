import sqlite3
import json
import os

conn = sqlite3.connect('data/phongtro.db')
c = conn.cursor()

c.execute("SELECT id, address, price, raw_message_id, images_json FROM rooms WHERE id >= 650 AND id <= 665")
for row in c.fetchall():
    imgs = json.loads(row[4]) if row[4] else []
    print(f"Room {row[0]}: addr={row[1]}, price={row[2]}, raw_id={row[3]}, num_imgs={len(imgs)}")
    for i, im in enumerate(imgs):
        print(f"   [{i}] {im.get('path')}")
