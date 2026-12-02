import sqlite3

conn = sqlite3.connect('data/phongtro.db')
c = conn.cursor()

mints = [
    '8def808f', '25883672', '9823edb9', 'ed1b71c5', '83d906b8', '36215f17', 'b5d00684'
]

for h in mints:
    c.execute('SELECT id, address, price, raw_message_id FROM rooms WHERE images_json LIKE ?', (f'%{h}%',))
    print(f"Room for {h}: {c.fetchall()}")
