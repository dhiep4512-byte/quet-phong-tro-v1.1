import sqlite3, json

conn = sqlite3.connect('data/phongtro.db')
conn.row_factory = sqlite3.Row

# Lấy listing_details của Room 612 (bảng giá)
r612 = conn.execute('SELECT listing_details_json, original_text FROM rooms WHERE id = 612').fetchone()
details_612 = json.loads(r612['listing_details_json'])
print('=== Room 612 listing_details (bang gia) ===')
for k, v in details_612.items():
    if v or v == 0:
        print(f'  {k}: {v}')

# Lấy listing_details của Room 613 (phong 405/403)
r613 = conn.execute('SELECT listing_details_json, title, price, address FROM rooms WHERE id = 613').fetchone()
details_613 = json.loads(r613['listing_details_json'])
print('\n=== Room 613 listing_details (hien tai) ===')
print(f'title: {r613["title"]}')
print(f'price: {r613["price"]}')
print(f'address: {r613["address"]}')
for k, v in details_613.items():
    if v or v == 0:
        print(f'  {k}: {v}')

conn.close()
