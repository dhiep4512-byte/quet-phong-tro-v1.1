import sqlite3
import json

db = sqlite3.connect(r'C:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db')
db.row_factory = sqlite3.Row

rows = db.execute('''
    SELECT id, group_name, raw_text, 
           json_array_length(images_json) as img_count, 
           is_ignorable, created_at, status
    FROM raw_messages
    WHERE id BETWEEN 750 AND 762
    ORDER BY id
''').fetchall()

print('=== RAW MESSAGES 750 - 762 ===')
for r in rows:
    txt = (r['raw_text'] or '').replace('\n', ' ')[:80]
    print(f"ID {r['id']}: imgs={r['img_count']}, ignorable={r['is_ignorable']}, status={r['status']}")
    print(f"   text: {txt}")

rm756 = db.execute('SELECT images_json FROM raw_messages WHERE id = 756').fetchone()
imgs = json.loads(rm756['images_json']) if rm756['images_json'] else []
print(f"\nRaw message 756 has {len(imgs)} images:")
for i, img in enumerate(imgs[:10]):
    print(f"  {i}: {img}")
if len(imgs) > 10:
    print(f"  ... and {len(imgs)-10} more")

# Check rooms around 754
rooms = db.execute('''
    SELECT id, raw_message_id, title, status, json_array_length(images_json) as img_count, original_text
    FROM rooms
    WHERE id BETWEEN 750 AND 760
    ORDER BY id
''').fetchall()
print('\n=== ROOMS 750 - 760 ===')
for r in rooms:
    print(f"Room {r['id']} (raw {r['raw_message_id']}): status={r['status']}, imgs={r['img_count']}, title={r['title']}")

db.close()
