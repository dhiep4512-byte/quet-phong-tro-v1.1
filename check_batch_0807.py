import sqlite3

conn = sqlite3.connect('data/phongtro.db')
c = conn.cursor()

batch = [
    '84f14209', 'd4f60330', '077d2556', 'c8a6cb6a', 'eb366d3d', 'b4b32338', 'da7e8929'
]

for h in batch:
    c.execute('SELECT id, address, price, raw_message_id FROM rooms WHERE images_json LIKE ?', (f'%{h}%',))
    print(f"Room for {h}: {c.fetchall()}")
    c.execute('SELECT id, sender, created_at FROM raw_messages WHERE images_json LIKE ?', (f'%{h}%',))
    print(f"Raw for {h}: {c.fetchall()}")
