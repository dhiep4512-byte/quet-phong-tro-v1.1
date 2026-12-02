import sqlite3

db = sqlite3.connect(r'C:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db')
db.row_factory = sqlite3.Row

r404 = db.execute('''
    SELECT r.id, r.raw_message_id, rm.raw_text, rm.is_ignorable
    FROM rooms r
    JOIN raw_messages rm ON r.raw_message_id = rm.id
    WHERE r.id = 404
''').fetchone()

print(f"Room 404 (raw {r404['raw_message_id']}): is_ignorable={r404['is_ignorable']}")
print(f"raw_text:\n{r404['raw_text']}")

import sys
sys.path.insert(0, r'C:\Users\Admin\Documents\quét phòng trọ v1.1')
from src.local_processor import is_ignorable_message
print("is_ignorable_message right now:", is_ignorable_message(r404['raw_text']))

db.close()
