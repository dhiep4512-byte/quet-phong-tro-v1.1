import sqlite3

conn = sqlite3.connect('data/phongtro.db')
c = conn.cursor()
c.execute('SELECT id, room_id, status, count FROM (SELECT id, room_id, status, length(images_json) as count FROM pending_room_images)')
print("All pending_room_images:", c.fetchall())
