import sqlite3
import glob
import os

conn = sqlite3.connect('data/phongtro.db')
c = conn.cursor()

folder = r'data/zalo_images'
files_228 = []
for f in glob.glob(os.path.join(folder, '*.*')):
    mt = os.path.getmtime(f)
    if abs(mt - 1795080228.1) < 1.0:
        files_228.append(os.path.basename(f))

print(f"Total files in 228 batch: {len(files_228)}")

for fn in files_228:
    h = fn.split('.')[0]
    c.execute(f"SELECT id, address FROM rooms WHERE images_json LIKE '%{h}%'")
    r_rooms = c.fetchall()
    c.execute(f"SELECT id, raw_text FROM raw_messages WHERE images_json LIKE '%{h}%'")
    r_raw = c.fetchall()
    c.execute(f"SELECT id FROM pending_room_images WHERE images_json LIKE '%{h}%'")
    r_pend = c.fetchall()
    print(f"{h[:8]} | rooms: {r_rooms} | raw: {[(x[0], (x[1] or '')[:25].replace(chr(10), ' ')) for x in r_raw]} | pend: {[x[0] for x in r_pend]}")
