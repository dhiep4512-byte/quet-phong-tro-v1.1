import sqlite3, json

conn = sqlite3.connect('data/phongtro.db')
conn.row_factory = sqlite3.Row

# Xem toàn bộ thông tin room 612
r = conn.execute('SELECT * FROM rooms WHERE id = 612').fetchone()
print('=== ROOM 612 - ALL FIELDS ===')
for key in r.keys():
    val = r[key]
    if key == 'images_json':
        imgs = json.loads(val) if val else []
        print(f'{key}: [{len(imgs)} images]')
    elif key == 'listing_details':
        print(f'{key}: {str(val)[:300]}')
    else:
        print(f'{key}: {val}')

# Xem raw_message tương ứng
rmid = r['raw_message_id']
rm = conn.execute('SELECT * FROM raw_messages WHERE id = ?', (rmid,)).fetchone()
print(f'\n=== RAW_MESSAGE id={rmid} ===')
for key in rm.keys():
    val = rm[key]
    if key == 'images_json':
        imgs = json.loads(val) if val else []
        print(f'{key}: [{len(imgs)} images]')
    elif key in ('raw_text',):
        print(f'{key}: {str(val)[:500]}')
    else:
        print(f'{key}: {val}')

conn.close()
