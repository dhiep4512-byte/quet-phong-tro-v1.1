import sqlite3, json, os
from pathlib import Path

BASE_DIR = Path(r'c:\Users\Admin\Documents\quét phòng trọ v1.1')
conn = sqlite3.connect(str(BASE_DIR / 'data' / 'phongtro.db'))
conn.row_factory = sqlite3.Row
c = conn.cursor()

# Room 453 info
c.execute('SELECT id, raw_message_id, group_name, images_json FROM rooms WHERE id = 453')
room = dict(c.fetchone())
print('=== ROOM 453 ===')
print('raw_message_id:', room['raw_message_id'])
print('images_json:', room['images_json'])
print()

# Raw messages around raw_message_id 455
raw_msg_id = room['raw_message_id']
c.execute('SELECT id, group_name, images_json, raw_text FROM raw_messages WHERE id BETWEEN ? AND ? ORDER BY id',
          (raw_msg_id - 3, raw_msg_id + 3))
rows = c.fetchall()
print('=== RAW MESSAGES quanh id', raw_msg_id, '===')
for r in rows:
    imgs = json.loads(r['images_json'] or '[]')
    marker = ' <-- ROOM 453' if r['id'] == raw_msg_id else ''
    print(f"id={r['id']} group={r['group_name']} images_count={len(imgs)}{marker}")
    print(f"  raw_text: {str(r['raw_text'])[:120]}")
    print()

# Check if images were in nearby messages (same group, same time)
c.execute('''
    SELECT id, images_json, raw_text FROM raw_messages
    WHERE group_name = ? AND images_json != "[]" AND id BETWEEN ? AND ?
    ORDER BY id
''', (room['group_name'], raw_msg_id - 5, raw_msg_id + 5))
nearby_with_images = c.fetchall()
print('=== Tin nhắn cùng nhóm có ảnh (quanh id 455) ===')
if nearby_with_images:
    for r in nearby_with_images:
        imgs = json.loads(r['images_json'] or '[]')
        print(f"id={r['id']} images_count={len(imgs)}")
        print(f"  raw_text: {str(r['raw_text'])[:120]}")
else:
    print('Không có tin nhắn nào có ảnh gần đó')
