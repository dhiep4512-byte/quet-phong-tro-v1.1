import sqlite3, json

conn = sqlite3.connect(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db')
c = conn.cursor()

# Check all raw messages and pending for 3M home
print("=== 3M HOME RAWS ===")
c.execute("SELECT id, raw_text, created_at FROM raw_messages WHERE group_name LIKE '%3m home%' ORDER BY id DESC LIMIT 5")
for r in c.fetchall():
    print(r[0], r[2], repr(r[1][:80]))

print("\n=== 3M HOME PENDINGS ===")
c.execute("SELECT id, raw_text, images_json, created_at FROM pending_room_images WHERE group_name LIKE '%3m home%' ORDER BY id DESC LIMIT 5")
for r in c.fetchall():
    imgs = json.loads(r[2])
    print(r[0], len(imgs), r[3], repr(r[1][:80]))
