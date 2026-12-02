import sqlite3, json, hashlib
from pathlib import Path

conn = sqlite3.connect('data/phongtro.db')
conn.row_factory = sqlite3.Row
base = Path(__file__).resolve().parent

# Room 714
print("=== ROOM 714 ===")
room = conn.execute("SELECT * FROM rooms WHERE id = 714").fetchone()
if room:
    rd = dict(room)
    imgs = json.loads(rd["images_json"] or "[]")
    print(f"  raw_message_id: {rd['raw_message_id']}")
    print(f"  group_name: {rd['group_name']}")
    print(f"  title: {rd['title']}")
    print(f"  address: {rd['address']}")
    print(f"  district: {rd['district']}")
    print(f"  price: {rd['price']}")
    print(f"  original_text (300 ky tu): {rd['original_text'][:300] if rd['original_text'] else '(trong)'}")
    print(f"  So anh: {len(imgs)}")
    for i, img in enumerate(imgs):
        path = img.get("path", "") if isinstance(img, dict) else ""
        source_url = img.get("source_url", "") if isinstance(img, dict) else ""
        if path:
            full = base / path
            size = full.stat().st_size if full.is_file() else 0
            print(f"  Anh {i+1}: path={path}, ton_tai={full.is_file()}, size={size}, source_url={source_url[:60]}")
        else:
            url = img.get("url", "") if isinstance(img, dict) else str(img)
            print(f"  Anh {i+1}: KHONG CO PATH, url={url[:80]}")

# Raw message linked to room 714
raw_id = rd['raw_message_id'] if room else None
if raw_id:
    print(f"\n=== RAW MESSAGE {raw_id} ===")
    raw = conn.execute("SELECT * FROM raw_messages WHERE id = ?", (raw_id,)).fetchone()
    if raw:
        rr = dict(raw)
        raw_imgs = json.loads(rr["images_json"] or "[]")
        print(f"  status: {rr['status']}")
        print(f"  So anh: {len(raw_imgs)}")
        for i, img in enumerate(raw_imgs):
            path = img.get("path", "") if isinstance(img, dict) else ""
            print(f"  Anh {i+1}: path={path}")

# Check nearby raw messages
print(f"\n=== RAW MESSAGES GAN {raw_id} ({raw_id-3} - {raw_id+3}) ===")
nearby = conn.execute(
    "SELECT id, group_name, raw_text, images_json, status FROM raw_messages WHERE id BETWEEN ? AND ? ORDER BY id",
    (raw_id - 3, raw_id + 3)
).fetchall()
for r in nearby:
    d = dict(r)
    imgs = json.loads(d["images_json"] or "[]")
    text_preview = d["raw_text"][:100] if d["raw_text"] else "(trong)"
    print(f"  ID: {d['id']}, group: {d['group_name'][:50]}, status: {d['status']}, so_anh: {len(imgs)}")
    print(f"    text: {text_preview}")

# Check rooms nearby
print(f"\n=== ROOMS 712-716 ===")
rooms_nearby = conn.execute(
    "SELECT id, raw_message_id, group_name, title, address, images_json FROM rooms WHERE id BETWEEN 712 AND 716 ORDER BY id"
).fetchall()
for r in rooms_nearby:
    d = dict(r)
    imgs = json.loads(d["images_json"] or "[]")
    print(f"  Room {d['id']}: raw_msg={d['raw_message_id']}, group={d['group_name'][:40]}, title={d['title'][:50]}, so_anh={len(imgs)}")
    for i, img in enumerate(imgs):
        path = img.get("path", "") if isinstance(img, dict) else ""
        print(f"    Anh {i+1}: {path}")

# Check pending images from same group
if room:
    group = dict(room)["group_name"]
    print(f"\n=== PENDING IMAGES TU NHOM '{group}' (status=pending) ===")
    pendings = conn.execute(
        "SELECT id, raw_text, images_json, status FROM pending_room_images WHERE group_name = ? AND status = 'pending' ORDER BY id DESC LIMIT 10",
        (group,)
    ).fetchall()
    for p in pendings:
        pd = dict(p)
        imgs = json.loads(pd["images_json"] or "[]")
        print(f"  Pending ID: {pd['id']}, so_anh: {len(imgs)}, text: {pd['raw_text'][:80] if pd['raw_text'] else '(trong)'}")

# Hash the uploaded image to find it
uploaded_path = Path(r"C:\Users\Admin\.gemini\antigravity\brain\21a7fea8-aa1c-4467-ab7f-da1178442a94\.user_uploaded\media_1795160907495_90ab1a0f.jpg")
if uploaded_path.is_file():
    uploaded_hash = hashlib.sha256(uploaded_path.read_bytes()).hexdigest()
    print(f"\n=== ANH USER UPLOAD ===")
    print(f"  SHA256: {uploaded_hash}")
    # Search in zalo_images
    match_path = base / "data" / "zalo_images" / f"{uploaded_hash}.jpg"
    print(f"  Tim trong zalo_images: {match_path.name} -> ton_tai: {match_path.is_file()}")
    # Search in all rooms
    all_rooms = conn.execute("SELECT id, images_json FROM rooms").fetchall()
    for r in all_rooms:
        rd = dict(r)
        imgs = json.loads(rd["images_json"] or "[]")
        for img in imgs:
            if isinstance(img, dict) and uploaded_hash in img.get("path", ""):
                print(f"  Tim thay trong Room ID: {rd['id']}")

conn.close()
