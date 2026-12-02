import sqlite3, pathlib, sys, json
proj = pathlib.Path(r"C:/Users/Admin/Documents/quét phòng trọ v1.1")
sys.path.append(str(proj))
from src.local_processor import is_ignorable_message

DB = proj / 'data' / 'phongtro.db'
conn = sqlite3.connect(str(DB))
conn.row_factory = sqlite3.Row
cur = conn.cursor()

cur.execute('SELECT id, raw_message_id, images_json FROM rooms WHERE id = 774')
room = cur.fetchone()
print('Room 774:', dict(room) if room else None)
if room:
    raw_id = room['raw_message_id']
    cur.execute('SELECT id, raw_text FROM raw_messages WHERE id = ?', (raw_id,))
    raw = cur.fetchone()
    print('Raw message:', dict(raw) if raw else None)
    if raw:
        print('Ignorable?', is_ignorable_message(raw['raw_text']))
    cur.execute('SELECT * FROM pending_room_images WHERE room_id = 774')
    pending = cur.fetchall()
    print('Pending images count:', len(pending))
    for p in pending[:5]:
        print(dict(p))
conn.close()
