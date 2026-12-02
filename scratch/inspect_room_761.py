import sqlite3, pathlib, json

proj = pathlib.Path(r"C:/Users/Admin/Documents/quét phòng trọ v1.1")
conn = sqlite3.connect(str(proj / 'data' / 'phongtro.db'))
conn.row_factory = sqlite3.Row
cur = conn.cursor()

# Check raw_messages around 763 (758 - 765)
print("--- RAW MESSAGES AROUND 763 ---")
cur.execute("SELECT id, raw_text, images_json, created_at FROM raw_messages WHERE id BETWEEN 758 AND 766")
for r in cur.fetchall():
    imgs = json.loads(r['images_json'] or '[]')
    print(f"RAW {r['id']} ({r['created_at']}) - {len(imgs)} imgs - text: {repr(r['raw_text'][:70])}")
    for img in imgs:
        print("  ", img.get('path'))

# Check pending_room_images created on 2026-11-21 02:44 - 02:46
print("\n--- PENDING ROOM IMAGES AROUND 2026-11-21 02:44:47 ---")
cur.execute("SELECT id, raw_text, images_json, room_id, created_at FROM pending_room_images WHERE created_at LIKE '2026-11-21 02:44%' OR created_at LIKE '2026-11-21 02:45%'")
for r in cur.fetchall():
    imgs = json.loads(r['images_json'] or '[]')
    if len(imgs) > 0:
        print(f"PENDING {r['id']} ({r['created_at']}) - room_id={r['room_id']} - {len(imgs)} imgs - text: {repr(r['raw_text'][:50])}")
        for img in imgs:
            print("  ", img.get('path'))

# Search across all pending_room_images for '508' or 'Đường láng'
cur.execute("SELECT id, raw_text, images_json, room_id, created_at FROM pending_room_images WHERE raw_text LIKE '%508%' OR raw_text LIKE '%Đường láng%'")
for r in cur.fetchall():
    imgs = json.loads(r['images_json'] or '[]')
    print(f"MATCHED PENDING {r['id']}: {len(imgs)} imgs")

conn.close()
