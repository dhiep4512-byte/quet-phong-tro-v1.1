import sys
sys.path.insert(0, r'c:\Users\Admin\Documents\quét phòng trọ v1.1')
import sqlite3
from src.local_processor import parse_zalo_message_time

conn = sqlite3.connect(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db')
conn.row_factory = sqlite3.Row
c = conn.cursor()

c.execute("SELECT id, raw_text FROM raw_messages WHERE id IN (466, 467)")
for r in c.fetchall():
    t = parse_zalo_message_time(r['raw_text'])
    print(f"Raw {r['id']} time: {t}")
