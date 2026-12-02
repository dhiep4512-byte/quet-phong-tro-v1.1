import sqlite3, json
conn = sqlite3.connect(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db')
conn.row_factory = sqlite3.Row
c = conn.cursor()

# Room 452 info
c.execute('SELECT id, raw_message_id, group_name, images_json FROM rooms WHERE id = 452')
room = dict(c.fetchone())
print('=== ROOM 452 ===')
print('raw_message_id:', room['raw_message_id'])
print('group_name:', room['group_name'])
print('images_json:', room['images_json'])
print()

raw_id = room['raw_message_id']

# Raw messages quanh id đó
c.execute('''SELECT id, group_name, images_json, raw_text
FROM raw_messages
WHERE id BETWEEN ? AND ?
ORDER BY id''', (raw_id - 4, raw_id + 4))

rows = c.fetchall()
print(f'=== Raw messages quanh id {raw_id} ===')
for r in rows:
    imgs = json.loads(r['images_json'] or '[]')
    marker = ' <-- ROOM 452' if r['id'] == raw_id else ''
    text_preview = str(r['raw_text'])[:100].replace('\n', ' ')
    print(f"id={r['id']} group={r['group_name']} imgs={len(imgs)}{marker}")
    print(f"  text: {text_preview}")
    print()
