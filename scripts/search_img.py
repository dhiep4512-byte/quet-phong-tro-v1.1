import sqlite3

conn = sqlite3.connect(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db')
c = conn.cursor()

fname = "2ca3e6e7513ab9e526ce5c65c9b630b5f2fd73f44803b8a713619a6a2a312f01.jpg"
print(f"Searching for {fname}...")

c.execute("SELECT id, title, group_name, images_json FROM rooms WHERE images_json LIKE ?", (f"%{fname}%",))
rm = c.fetchall()
print("Rooms matching:", len(rm))
for r in rm:
    print(r[0], r[1], r[2])

c.execute("SELECT id, group_name, status, raw_text FROM pending_room_images WHERE images_json LIKE ?", (f"%{fname}%",))
pn = c.fetchall()
print("Pending matching:", len(pn))
for p in pn:
    print(p[0], p[1], p[2], repr(p[3]))

c.execute("SELECT id, group_name, raw_text FROM raw_messages WHERE images_json LIKE ?", (f"%{fname}%",))
rw = c.fetchall()
print("Raw messages matching:", len(rw))
for r in rw:
    print(r[0], r[1], repr(r[2]))
