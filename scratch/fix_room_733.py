import sqlite3

db_path = r'C:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db'
conn = sqlite3.connect(db_path)
cursor = conn.cursor()

# 1. Delete room 733 (garbage duplicate record)
cursor.execute('DELETE FROM rooms WHERE id = ?', (733,))
print(f'Deleted room 733, rows affected: {cursor.rowcount}')

# 2. Mark raw_message 735 as ignorable and clear its images_json
cursor.execute("UPDATE raw_messages SET is_ignorable = 1, images_json = '[]' WHERE id = ?", (735,))
print(f'Updated raw_message 735, rows affected: {cursor.rowcount}')

conn.commit()

# Verify
cursor.execute('SELECT id, raw_message_id, title FROM rooms WHERE id = ?', (733,))
print('Room 733 check:', cursor.fetchone())

cursor.execute('SELECT id, is_ignorable, images_json FROM raw_messages WHERE id = ?', (735,))
print('Raw message 735 check:', cursor.fetchone())

conn.close()
