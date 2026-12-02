import sqlite3, json

conn = sqlite3.connect(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db')
c = conn.cursor()

c.execute("SELECT id, raw_text, images_json, status, created_at FROM pending_room_images WHERE id IN (1351, 1352)")
for r in c.fetchall():
    imgs = json.loads(r[2])
    print(f"Pending #{r[0]} | Count: {len(imgs)} | Status: {r[3]} | Created: {r[4]}")
    print("  Text:", repr(r[1][:80]))
    if imgs:
        print("  Sample image:", imgs[0])
