import sqlite3

db_path = r'C:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db'
conn = sqlite3.connect(db_path)
cur = conn.cursor()

# 1. Delete room 754
cur.execute("DELETE FROM rooms WHERE id = 754")
print(f"Deleted room 754: {cur.rowcount} row(s) deleted.")

# 2. Clear images on raw_message 756
cur.execute("UPDATE raw_messages SET images_json = '[]' WHERE id = 756")
print(f"Cleared images for raw_message 756: {cur.rowcount} row(s) updated.")

# 3. Create trigger trg_block_ignorable_rooms
cur.execute("""
CREATE TRIGGER IF NOT EXISTS trg_block_ignorable_rooms
BEFORE INSERT ON rooms
FOR EACH ROW
WHEN (SELECT is_ignorable FROM raw_messages WHERE id = NEW.raw_message_id) = 1
BEGIN
    SELECT RAISE(ABORT, 'Cannot create room from ignorable raw message');
END;
""")
print("Trigger trg_block_ignorable_rooms created.")

conn.commit()
conn.close()
print("Database operations completed successfully.")
