import sqlite3, json

conn = sqlite3.connect(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db')
c = conn.cursor()

c.execute("SELECT rooms.id, rooms.title, rooms.address, rooms.images_json, rooms.created_at, raw_messages.raw_text FROM rooms JOIN raw_messages ON rooms.raw_message_id = raw_messages.id WHERE raw_messages.raw_text LIKE '%ST293%'")
for r in c.fetchall():
    imgs = json.loads(r[3] or '[]')
    print(f"Room #{r[0]} | imgs: {len(imgs)} | {r[4]}")
    print("  Address:", r[2])
    print("  Title:", r[1])
