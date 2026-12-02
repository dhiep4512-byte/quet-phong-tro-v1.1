import sqlite3

conn = sqlite3.connect('data/phongtro.db')
c = conn.cursor()
for hash_prefix in ['2906f0d3', '47b116fe', '451aebe8', '720ccbd8', '26f93e64', 'bc600320']:
    c.execute('SELECT id, sender, created_at, images_json FROM raw_messages WHERE images_json LIKE ?', (f'%{hash_prefix}%',))
    print(f"{hash_prefix}: {c.fetchall()}")
