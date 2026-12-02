import sqlite3, pathlib, json, os, datetime

proj = pathlib.Path(r"C:/Users/Admin/Documents/quét phòng trọ v1.1")
db_path = proj / 'data' / 'phongtro.db'
conn = sqlite3.connect(str(db_path))
conn.row_factory = sqlite3.Row
cur = conn.cursor()

# Check room 769
cur.execute("SELECT * FROM rooms WHERE id = 769")
room = dict(cur.fetchone())
print("ROOM 769:")
print("  raw_message_id:", room['raw_message_id'])
print("  original_text:", repr(room['original_text'][:100]))
print("  images_json:", room['images_json'])
print("  created_at:", room['created_at'])

# Check raw_messages around raw_message_id 771
cur.execute("SELECT id, group_name, raw_text, images_json, created_at, status FROM raw_messages WHERE id BETWEEN 768 AND 775")
for r in cur.fetchall():
    imgs = json.loads(r['images_json'] or '[]')
    print(f"RAW {r['id']} ({r['created_at']}) - {len(imgs)} images:")
    print("   text:", repr(r['raw_text'][:70]))
    for img in imgs:
        print("      ", img.get('path'))

# Check pending_room_images around that timestamp or mentioning NVH74 or room 769
cur.execute("SELECT id, group_name, raw_text, images_json, room_id, created_at FROM pending_room_images WHERE created_at LIKE '2026-11-21%'")
rows = cur.fetchall()
print(f"\nPending images on 2026-11-21: {len(rows)}")
for r in rows:
    imgs = json.loads(r['images_json'] or '[]')
    print(f"Pending {r['id']} ({r['created_at']}) room_id={r['room_id']} imgs={len(imgs)}: {repr(r['raw_text'][:50])}")
    for img in imgs:
        print("      ", img.get('path'))

# Check files in data/zalo_images created around 2026-11-21 02:44 - 02:46
zalo_img_dir = proj / 'data' / 'zalo_images'
files = []
for f in zalo_img_dir.glob('*.jpg'):
    mtime = datetime.datetime.fromtimestamp(f.stat().st_mtime)
    files.append((mtime, f.name))

files.sort()
print(f"\nTotal image files in data/zalo_images: {len(files)}")
print("Files modified on 2026-11-21 morning:")
for mtime, name in files:
    if str(mtime).startswith("2026-11-21 02:44") or str(mtime).startswith("2026-11-21 02:45"):
        print(f"  {mtime} : {name}")

conn.close()
