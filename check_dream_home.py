import sqlite3

conn = sqlite3.connect('data/phongtro.db')
c = conn.cursor()

c.execute('SELECT id, sender, created_at, images_json, raw_text FROM raw_messages WHERE images_json LIKE "%83d906b8%" OR images_json LIKE "%e97086a7%" OR images_json LIKE "%58619360%"')
print("Raw messages:", c.fetchall())

c.execute('SELECT id, address, price, raw_message_id, images_json FROM rooms WHERE images_json LIKE "%83d906b8%" OR images_json LIKE "%e97086a7%" OR images_json LIKE "%58619360%"')
print("Rooms:", c.fetchall())

c.execute('SELECT id, sender, created_at, raw_text FROM raw_messages WHERE raw_text LIKE "%201%" AND (created_at LIKE "2026-11-19 02:%" OR created_at LIKE "2026-11-19 09:%")')
print("Raw 201 on 19th:", c.fetchall())
