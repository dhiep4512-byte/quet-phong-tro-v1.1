import sys
sys.path.insert(0, r'c:\Users\Admin\Documents\quét phòng trọ v1.1')
import sqlite3
from src.database import compute_hash, get_connection

conn = get_connection()
c = conn.cursor()
c.execute("SELECT id, raw_text, group_name FROM raw_messages WHERE id IN (466, 467)")
for r in c.fetchall():
    h = compute_hash(r['raw_text'], r['group_name'])
    c.execute("""
        SELECT raw_messages.id AS raw_id, rooms.id AS room_id
        FROM raw_messages
        JOIN rooms ON rooms.raw_message_id = raw_messages.id
        WHERE raw_messages.message_hash = ?
    """, (h,))
    matched = c.fetchall()
    print(f"Raw ID {r['id']} | matched rows count: {len(matched)}")
    for m in matched:
        print(f"   raw_id: {m['raw_id']} | room_id: {m['room_id']}")
