"""
Script ghép tự động pending_room_images -> rooms 1206-1216
Chay: python fix_1206_1216.py
"""
import sqlite3, json
from pathlib import Path

DB_PATH = Path("data/phongtro.db")

conn = sqlite3.connect(str(DB_PATH))
conn.row_factory = sqlite3.Row

rooms = conn.execute(
    "SELECT id FROM rooms WHERE id BETWEEN 1206 AND 1216 AND images_json = '[]'"
).fetchall()
room_ids = [r["id"] for r in rooms]
print(f"Rooms thieu anh: {room_ids}")

pendings = conn.execute("""
    SELECT id, images_json, group_name, raw_text FROM pending_room_images
    WHERE status = 'pending'
    AND (group_name LIKE '%LAN G%' OR group_name LIKE '%lan g%' OR group_name LIKE '%Lan G%')
    ORDER BY id ASC
""").fetchall()
print(f"Pending tu LAN GAU HOME: {len(pendings)} nhom")

valid_pendings = []
for p in pendings:
    imgs = json.loads(p["images_json"] or "[]")
    real_imgs = [img for img in imgs if isinstance(img, dict) and img.get("path") and Path(img["path"]).is_file()]
    if real_imgs:
        valid_pendings.append({"id": p["id"], "images": real_imgs, "group_name": p["group_name"], "raw_text": p["raw_text"]})

print(f"Pending co file anh thuc: {len(valid_pendings)} nhom")
for vp in valid_pendings:
    print(f"  pending #{vp['id']}: {len(vp['images'])} anh | text='{str(vp['raw_text'])[:60]}'")

print()
assigned = 0
skipped_rooms = []
for room_id in room_ids:
    if not valid_pendings:
        print(f"  !! Khong con pending nao de ghep cho Room #{room_id}")
        skipped_rooms.append(room_id)
        continue

    pending = valid_pendings.pop(0)
    room = conn.execute("SELECT images_json FROM rooms WHERE id = ?", (room_id,)).fetchone()
    current_imgs = json.loads(room["images_json"] or "[]")
    existing_paths = {img.get("path") for img in current_imgs if isinstance(img, dict)}
    new_imgs = [img for img in pending["images"] if img.get("path") not in existing_paths]

    if new_imgs:
        conn.execute(
            "UPDATE rooms SET images_json = ? WHERE id = ?",
            (json.dumps(current_imgs + new_imgs, ensure_ascii=False), room_id)
        )
        conn.execute(
            "UPDATE pending_room_images SET status='assigned', room_id=? WHERE id=?",
            (room_id, pending["id"])
        )
        print(f"  OK Room #{room_id} <- {len(new_imgs)} anh tu pending #{pending['id']}")
        assigned += 1
    else:
        print(f"  !! Room #{room_id}: khong co anh moi tu pending #{pending['id']} (da trung het)")
        skipped_rooms.append(room_id)

conn.commit()
conn.close()
print(f"\nHoan thanh: da ghep {assigned}/{len(room_ids)} phong.")
if skipped_rooms:
    print(f"Cac phong chua duoc ghep: {skipped_rooms}")
    print("-> Vao Tab 2 app de ghep thu cong hoac quan sat them trong 'Anh chờ xac nhan'.")
