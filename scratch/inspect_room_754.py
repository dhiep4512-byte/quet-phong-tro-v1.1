import sqlite3, pathlib, json

proj = pathlib.Path(r"C:/Users/Admin/Documents/quét phòng trọ v1.1")
conn = sqlite3.connect(str(proj / 'data' / 'phongtro.db'))
conn.row_factory = sqlite3.Row
cur = conn.cursor()

# Room 754
cur.execute("SELECT * FROM rooms WHERE id = 754")
room = cur.fetchone()
if room:
    d = dict(room)
    imgs = json.loads(d.get('images_json') or '[]')
    print("=== ROOM 754 ===")
    print("raw_message_id:", d.get('raw_message_id'))
    print("title:", d.get('title'))
    print("address:", d.get('address'))
    print("price:", d.get('price'))
    print("area:", d.get('area'))
    print("district:", d.get('district'))
    print("city:", d.get('city'))
    print("contact_phone:", d.get('contact_phone'))
    print("group_name:", d.get('group_name'))
    print("status:", d.get('status'))
    print("created_at:", d.get('created_at'))
    print("num_images:", len(imgs))
    print("original_text:", repr(d.get('original_text', '')[:200]))
    print()
    
    # Raw message
    raw_id = d.get('raw_message_id')
    if raw_id:
        cur.execute("SELECT * FROM raw_messages WHERE id = ?", (raw_id,))
        raw = cur.fetchone()
        if raw:
            rd = dict(raw)
            raw_imgs = json.loads(rd.get('images_json') or '[]')
            print("=== RAW MESSAGE", raw_id, "===")
            print("group_name:", rd.get('group_name'))
            print("sender:", rd.get('sender'))
            print("raw_text:", repr(rd.get('raw_text', '')[:300]))
            print("num_images:", len(raw_imgs))
            print("status:", rd.get('status'))
            print("is_ignorable:", rd.get('is_ignorable'))
            print("created_at:", rd.get('created_at'))

    # Check pending_room_images for room 754
    cur.execute("SELECT * FROM pending_room_images WHERE room_id = 754")
    pending = cur.fetchall()
    print("\n=== PENDING IMAGES for room 754 ===")
    print("Count:", len(pending))
    for p in pending:
        pd = dict(p)
        pimgs = json.loads(pd.get('images_json') or '[]')
        print(f"  Pending {pd['id']}: {len(pimgs)} imgs, text={repr(pd.get('raw_text','')[:60])}")

conn.close()
