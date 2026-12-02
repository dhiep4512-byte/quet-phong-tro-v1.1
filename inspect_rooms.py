import sqlite3
import json

conn = sqlite3.connect('data/phongtro.db')
c = conn.cursor()

for rid in (658, 659, 660):
    c.execute('SELECT id, address, price, raw_message_id, images_json FROM rooms WHERE id = ?', (rid,))
    room = c.fetchone()
    print(f"=== Room {rid} ===")
    if room:
        print(f"Address: {room[1]}, Price: {room[2]}, raw_id: {room[3]}")
        imgs = json.loads(room[4] or '[]')
        print(f"Images count: {len(imgs)}")
        for img in imgs:
            print("  ", img)
    
    if room and room[3]:
        c.execute('SELECT id, sender, created_at, images_json, raw_text FROM raw_messages WHERE id = ?', (room[3],))
        raw = c.fetchone()
        print(f"Raw {room[3]}: sender={raw[1]}, created_at={raw[2]}")
        raw_imgs = json.loads(raw[3] or '[]')
        print(f"Raw images count: {len(raw_imgs)}")
        for img in raw_imgs:
            print("  raw:", img)
        print("Raw text snippet:\n", raw[4][:200])
