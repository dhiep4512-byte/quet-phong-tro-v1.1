import sqlite3
conn = sqlite3.connect(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db')
c = conn.cursor()
c.execute("SELECT id, raw_text, created_at FROM raw_messages WHERE group_name = 'NGUỒN PHÒNG NV HOME' ORDER BY id ASC")
for r in c.fetchall():
    print(f"ID {r[0]} | {r[2]} | {r[1][:60].replace(chr(10), ' ')}")
