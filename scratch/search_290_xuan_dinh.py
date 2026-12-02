import sqlite3, pathlib, json

proj = pathlib.Path(r"C:/Users/Admin/Documents/quét phòng trọ v1.1")
db_path = proj / 'data' / 'phongtro.db'
conn = sqlite3.connect(str(db_path))
conn.row_factory = sqlite3.Row
cur = conn.cursor()

print("--- RAW MESSAGES MATCHING '290' OR 'xuân đỉnh' ---")
cur.execute("SELECT id, raw_text, images_json, created_at FROM raw_messages WHERE raw_text LIKE '%290%' OR raw_text LIKE '%xuân đỉnh%'")
for r in cur.fetchall():
    imgs = json.loads(r['images_json'] or '[]')
    print(f"RAW {r['id']} ({r['created_at']}) - {len(imgs)} imgs:")
    print("  ", repr(r['raw_text'][:120]))
    for img in imgs:
        print("     ", img.get('path'))

print("\n--- ALL ROOMS MATCHING '290' OR 'xuân đỉnh' ---")
cur.execute("SELECT id, raw_message_id, address, price, images_json FROM rooms WHERE address LIKE '%290%' OR address LIKE '%xuân đỉnh%'")
for r in cur.fetchall():
    imgs = json.loads(r['images_json'] or '[]')
    print(f"ROOM {r['id']} (raw_id {r['raw_message_id']}) - {len(imgs)} imgs - {r['address']}")
    for img in imgs:
        print("     ", img.get('path'))

conn.close()
