import sqlite3

conn = sqlite3.connect('data/phongtro.db')
c = conn.cursor()

candidates = [
    '8920a340', 'a70c38b9', 'efa5bada', 'b3c8bdcb', '3babec65',
    'd87d006f', 'd4f55dbd', '295ffd25', 'b66148e4', 'd05a26bc',
    '775dacdd', '60de0d9f', 'b242f0b2', '7440cf6f', '730da742'
]

for h in candidates:
    c.execute('SELECT id, address, price, raw_message_id FROM rooms WHERE images_json LIKE ?', (f'%{h}%',))
    rooms = c.fetchall()
    c.execute('SELECT id, sender, created_at FROM raw_messages WHERE images_json LIKE ?', (f'%{h}%',))
    raws = c.fetchall()
    print(f"{h}: rooms={rooms}, raws={raws}")
