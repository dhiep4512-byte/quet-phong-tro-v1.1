import sqlite3
import json
import os

db = sqlite3.connect(r'C:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db')
db.row_factory = sqlite3.Row

rm756 = db.execute('SELECT * FROM raw_messages WHERE id = 756').fetchone()
imgs = json.loads(rm756['images_json']) if rm756['images_json'] else []

print(f"Total images in raw_message 756: {len(imgs)}")
base_dir = r'C:\Users\Admin\Documents\quét phòng trọ v1.1'

paths = []
for i, img in enumerate(imgs):
    p = img.get('path', '')
    full_p = os.path.join(base_dir, p)
    exists = os.path.exists(full_p)
    size = os.path.getsize(full_p) if exists else 0
    paths.append(p)
    if i < 10 or i >= len(imgs) - 3:
        print(f"  [{i}]: exists={exists}, size={size} bytes, path={p}")

# Check if any other raw_message or room shares these images
all_other_rms = db.execute('SELECT id, images_json FROM raw_messages WHERE id != 756').fetchall()
shared_rm = {}
for other in all_other_rms:
    if not other['images_json']:
        continue
    o_imgs = json.loads(other['images_json'])
    for o_img in o_imgs:
        op = o_img.get('path', '')
        if op in paths:
            shared_rm.setdefault(other['id'], []).append(op)

print(f"\nOther raw_messages sharing these images: {len(shared_rm)}")
for rm_id, sh_paths in shared_rm.items():
    print(f"  raw_message {rm_id} shares {len(sh_paths)} images")

# Check rooms sharing these images
all_other_rooms = db.execute('SELECT id, raw_message_id, title, images_json FROM rooms WHERE id != 754').fetchall()
shared_rooms = {}
for other in all_other_rooms:
    if not other['images_json']:
        continue
    o_imgs = json.loads(other['images_json'])
    for o_img in o_imgs:
        op = o_img.get('path', '')
        if op in paths:
            shared_rooms.setdefault(other['id'], []).append(op)

print(f"\nOther rooms sharing these images: {len(shared_rooms)}")
for r_id, sh_paths in shared_rooms.items():
    print(f"  room {r_id} shares {len(sh_paths)} images")

db.close()
