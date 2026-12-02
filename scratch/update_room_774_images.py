import sqlite3, pathlib, json, sys

# Project root
proj = pathlib.Path(r"C:/Users/Admin/Documents/quét phòng trọ v1.1")
sys.path.append(str(proj))

# DB path
DB = proj / 'data' / 'phongtro.db'
conn = sqlite3.connect(str(DB))
conn.row_factory = sqlite3.Row
cur = conn.cursor()

# New image path (relative to project root)
new_image_rel = 'data/zalo_images/media_1795335768799_c77d050c.jpg'
new_image_abs = proj / new_image_rel

# Ensure the image file exists (should have been copied beforehand)
if not new_image_abs.is_file():
    raise FileNotFoundError(f"Image not found: {new_image_abs}")

# Build JSON structure for images_json column (list of dicts)
images_json = json.dumps([{"url": "", "path": new_image_rel, "source_url": ""}])

# Update rooms table for room 774
cur.execute('UPDATE rooms SET images_json = ?, raw_message_id = raw_message_id WHERE id = ?', (images_json, 774))
print(f"Updated room 774 images_json to {images_json}")

# Delete any pending images for this room
cur.execute('DELETE FROM pending_room_images WHERE room_id = ?', (774,))
print(f"Deleted pending images for room 774 (rows affected: {cur.rowcount})")

conn.commit()
conn.close()
