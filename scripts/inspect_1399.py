# Let's inspect the images of Pending 1399 and where they came from
import sqlite3, json

conn = sqlite3.connect(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db')
conn.row_factory = sqlite3.Row
c = conn.cursor()

c.execute("SELECT id, group_name, raw_text, images_json FROM pending_room_images WHERE id = 1399")
r = c.fetchone()
print("Pending 1399:")
print("Group:", r['group_name'])
print("Text:", repr(r['raw_text']))
imgs = json.loads(r['images_json'])
print("Total images:", len(imgs))
for i, img in enumerate(imgs):
    print(f"  {i}: path={img.get('path')} source_url={img.get('source_url', '')[:60]}")
