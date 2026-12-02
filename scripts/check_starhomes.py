import sqlite3, json

conn = sqlite3.connect(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db')
c = conn.cursor()

print("=== RAW MESSAGES FOR STAR HOMES 3 ===")
c.execute("SELECT id, raw_text, images_json, created_at FROM raw_messages WHERE group_name LIKE '%STAR HOMES%' ORDER BY id DESC LIMIT 10")
for r in c.fetchall():
    imgs = json.loads(r[2] or '[]')
    print(f"ID {r[0]} | imgs: {len(imgs)} | {r[3]} | {repr(r[1][:60])}")

print("\n=== PENDING IMAGES FOR STAR HOMES 3 ===")
c.execute("SELECT id, raw_text, images_json, status, created_at FROM pending_room_images WHERE group_name LIKE '%STAR HOMES%' ORDER BY id DESC LIMIT 10")
for r in c.fetchall():
    imgs = json.loads(r[2] or '[]')
    print(f"Pending #{r[0]} | imgs: {len(imgs)} | status: {r[3]} | {r[4]} | {repr(r[1][:60])}")
