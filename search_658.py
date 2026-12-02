import sqlite3

conn = sqlite3.connect('data/phongtro.db')
c = conn.cursor()

hashes = ['a7d1e641', 'd697f8f5', '2906f0d3', '47b116fe', '6b5447c5', '98e7ed04']

for h in hashes:
    print(f"=== HASH: {h} ===")
    c.execute(f"SELECT id, address FROM rooms WHERE images_json LIKE '%{h}%'")
    print(f"  rooms: {c.fetchall()}")
    c.execute(f"SELECT id, raw_text FROM raw_messages WHERE images_json LIKE '%{h}%'")
    print(f"  raw_messages: {[(r[0], (r[1] or '')[:30].replace(chr(10), ' ')) for r in c.fetchall()]}")
    c.execute(f"SELECT id, raw_text FROM pending_room_images WHERE images_json LIKE '%{h}%'")
    print(f"  pending: {[(r[0], (r[1] or '')[:30].replace(chr(10), ' ')) for r in c.fetchall()]}")
