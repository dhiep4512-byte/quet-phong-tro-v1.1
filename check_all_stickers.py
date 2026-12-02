import sqlite3
import json

conn = sqlite3.connect('data/phongtro.db')
c = conn.cursor()

c.execute('SELECT id, images_json FROM rooms WHERE images_json LIKE "%.gif%" OR images_json LIKE "%sticker%"')
print("Rooms with gif/sticker:", c.fetchall())

c.execute('SELECT id, images_json FROM raw_messages WHERE images_json LIKE "%.gif%" OR images_json LIKE "%sticker%"')
print("Raw messages with gif/sticker:", [(r[0], len(json.loads(r[1] or '[]'))) for r in c.fetchall()])
