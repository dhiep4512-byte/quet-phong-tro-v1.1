import sqlite3

db = sqlite3.connect(r'C:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db')
db.row_factory = sqlite3.Row

r = db.execute("SELECT * FROM rooms WHERE id = 754").fetchone()
if r:
    print(f"Room 754 found: raw_message_id={r['raw_message_id']}, status={r['status']}")
else:
    print("Room 754 not found")

# Check pending images linked to 754
p = db.execute("SELECT COUNT(*) as cnt FROM pending_room_images WHERE room_id = 754").fetchone()
print(f"Pending images linked to 754: {p['cnt']}")

db.close()
