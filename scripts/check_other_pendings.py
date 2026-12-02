import sqlite3, json
conn = sqlite3.connect(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db')
c = conn.cursor()
c.execute("SELECT id, raw_text, images_json FROM pending_room_images WHERE id BETWEEN 1391 AND 1398")
for r in c.fetchall():
    imgs = json.loads(r[2])
    print(f"ID {r[0]} | text: {repr(r[1])} | imgs: {len(imgs)}")
    for img in imgs:
        print("   ", img.get('source_url', '')[:80])
