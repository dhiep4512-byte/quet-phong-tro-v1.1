import sqlite3

conn = sqlite3.connect('data/phongtro.db')
c = conn.cursor()

c.execute('SELECT id, images_json FROM raw_messages WHERE images_json LIKE "%243feb27%"')
print("raw_messages:", c.fetchall())

c.execute('SELECT id, images_json FROM rooms WHERE images_json LIKE "%243feb27%"')
print("rooms:", c.fetchall())

c.execute('SELECT id, room_id, images_json FROM pending_room_images WHERE images_json LIKE "%243feb27%" OR images_json LIKE "%cbcedc4d%"')
print("pending:", c.fetchall())
