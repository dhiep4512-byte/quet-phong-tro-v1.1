# Let's inspect the 8 images in Pending 1399:
# Check their size, metadata, or we can check the time they were posted on Zalo
import sqlite3, json

conn = sqlite3.connect(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db')
c = conn.cursor()
c.execute("SELECT raw_text, images_json, created_at FROM pending_room_images WHERE id = 1399")
row = c.fetchone()
print("Pending 1399 text:", repr(row[0]))
imgs = json.loads(row[1])
print("Imgs count:", len(imgs))
for img in imgs:
    print(img)
