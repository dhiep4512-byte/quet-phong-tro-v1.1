import sqlite3, json
conn = sqlite3.connect(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db')
c = conn.cursor()

# Check raw_messages for LAN GẤU
c.execute("SELECT id, group_name, raw_text, images_json, created_at FROM raw_messages WHERE group_name LIKE '%LAN GẤU%' ORDER BY id DESC LIMIT 20")
print("=== LAN GẤU RAW MESSAGES ===")
for r in c.fetchall():
    imgs = json.loads(r[3] or '[]')
    text = (r[2] or '').replace('\n', ' ')[:70]
    print(f"ID {r[0]} | imgs: {len(imgs)} | {r[4]} | {text}")

# Check rooms for LAN GẤU
c.execute("SELECT id, raw_message_id, group_name, title, images_json, created_at FROM rooms WHERE group_name LIKE '%LAN GẤU%' ORDER BY id DESC LIMIT 10")
print("\n=== LAN GẤU ROOMS ===")
for r in c.fetchall():
    imgs = json.loads(r[4] or '[]')
    print(f"Room {r[0]} (raw {r[1]}) | imgs: {len(imgs)} | {r[5]} | {r[3][:60]}")
