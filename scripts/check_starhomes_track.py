import sqlite3
conn = sqlite3.connect(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db')
c = conn.cursor()
c.execute("SELECT group_name, last_scanned_at, updated_at FROM scan_tracking WHERE group_name LIKE '%STAR HOMES%'")
print(c.fetchall())
