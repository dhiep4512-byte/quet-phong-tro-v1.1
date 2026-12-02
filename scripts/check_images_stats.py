import sqlite3, json
from pathlib import Path

BASE_DIR = Path(r'c:\Users\Admin\Documents\quét phòng trọ v1.1')
conn = sqlite3.connect(str(BASE_DIR / 'data' / 'phongtro.db'))
conn.row_factory = sqlite3.Row
c = conn.cursor()

# Thống kê tổng quan raw_messages
c.execute('SELECT count(*) FROM raw_messages')
total = c.fetchone()[0]
c.execute("SELECT count(*) FROM raw_messages WHERE images_json != '[]' AND images_json IS NOT NULL")
with_images = c.fetchone()[0]
print(f'Tổng raw_messages: {total}')
print(f'Tin có ảnh: {with_images}')
print(f'Tin không có ảnh: {total - with_images}')
print()

# Rooms có ảnh vs không
c.execute('SELECT count(*) FROM rooms')
total_rooms = c.fetchone()[0]
c.execute("SELECT count(*) FROM rooms WHERE images_json != '[]' AND images_json IS NOT NULL")
rooms_with_images = c.fetchone()[0]
print(f'Tổng rooms: {total_rooms}')
print(f'Rooms có ảnh: {rooms_with_images}')
print(f'Rooms không có ảnh: {total_rooms - rooms_with_images}')
print()

# Sample rooms có ảnh
c.execute("SELECT id, group_name, images_json FROM rooms WHERE images_json != '[]' ORDER BY id DESC LIMIT 5")
print('=== 5 Rooms mới nhất có ảnh ===')
for r in c.fetchall():
    imgs = json.loads(r['images_json'])
    print(f"id={r['id']} group={r['group_name']} so_anh={len(imgs)}")
