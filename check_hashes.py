import sqlite3

conn = sqlite3.connect('data/phongtro.db')
c = conn.cursor()
for hash_prefix in ['2906f0d3', '47b116fe', '6b5447c5', '3d8e2f13', '98e7ed04', '451aebe8', '720ccbd8']:
    c.execute('SELECT id, address, price, raw_message_id FROM rooms WHERE images_json LIKE ?', (f'%{hash_prefix}%',))
    print(f"{hash_prefix}: {c.fetchall()}")
