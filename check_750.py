import sqlite3

conn = sqlite3.connect('data/phongtro.db')
c = conn.cursor()
c.execute('SELECT id, address, price, raw_message_id, images_json FROM rooms WHERE address LIKE "%750%"')
rows = c.fetchall()
print("Rooms matching 750 in address:", rows)

c.execute('SELECT id, address, price, raw_message_id FROM rooms WHERE id IN (657, 658, 659, 660, 661)')
print("Rooms 657-661:", c.fetchall())

c.execute('SELECT id, raw_text, images_json FROM raw_messages WHERE raw_text LIKE "%750%"')
print("Raw messages matching 750:", c.fetchall())
