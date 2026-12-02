import sqlite3
import json

conn = sqlite3.connect('data/phongtro.db')
c = conn.cursor()

c.execute('SELECT id, address, price, raw_message_id, images_json FROM rooms WHERE id = 657')
r = c.fetchone()
print(f"Room 657: id={r[0]}, addr={r[1]}, price={r[2]}, raw={r[3]}")
imgs = json.loads(r[4] or '[]')
print(f"Room 657 image count: {len(imgs)}")
for im in imgs:
    print("  ", im.get('path'))
