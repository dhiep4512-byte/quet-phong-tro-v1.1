import sqlite3
import json

conn = sqlite3.connect('data/phongtro.db')
c = conn.cursor()

c.execute("SELECT id, address, price, raw_message_id, images_json, original_text FROM rooms WHERE address LIKE '%806%' OR address LIKE '%Kim Giang%' OR original_text LIKE '%806%' OR original_text LIKE '%36 ngõ 806%'")
rows = c.fetchall()
print(f"Found {len(rows)} rooms matching 806 / Kim Giang:")
for r in rows:
    imgs = json.loads(r[4]) if r[4] else []
    print(f"Room ID {r[0]}: addr={r[1]}, price={r[2]}, raw_id={r[3]}, imgs_count={len(imgs)}")
    for i, im in enumerate(imgs):
        print(f"   [{i}] {im.get('path')}")

print("\n--- Also searching raw_messages for 806 ---")
c.execute("SELECT id, raw_text, images_json, created_at FROM raw_messages WHERE raw_text LIKE '%806%'")
raw_rows = c.fetchall()
print(f"Found {len(raw_rows)} raw_messages matching 806:")
for r in raw_rows:
    imgs = json.loads(r[2]) if r[2] else []
    print(f"Raw ID {r[0]}: time={r[3]}, imgs_count={len(imgs)}")
    for i, im in enumerate(imgs):
        print(f"   [{i}] {im.get('path')}")
