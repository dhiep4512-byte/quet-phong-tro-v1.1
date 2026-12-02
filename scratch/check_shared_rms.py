import sqlite3

db = sqlite3.connect(r'C:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db')
db.row_factory = sqlite3.Row

for rm_id in [654, 709, 710, 711, 712, 713, 715, 756]:
    row = db.execute('SELECT id, group_name, raw_text, is_ignorable, created_at FROM raw_messages WHERE id = ?', (rm_id,)).fetchone()
    if row:
        txt = (row['raw_text'] or '').replace('\n', ' ')[:80]
        print(f"RM {row['id']} [{row['group_name']}]: created={row['created_at']}, ignorable={row['is_ignorable']}")
        print(f"   text: {txt}")

db.close()
