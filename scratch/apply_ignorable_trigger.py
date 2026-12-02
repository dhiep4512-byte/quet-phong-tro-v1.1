import sqlite3, pathlib, sys

PROJECT_ROOT = pathlib.Path(r"C:/Users/Admin/Documents/quét phòng trọ v1.1")
DB_PATH = PROJECT_ROOT / "data" / "phongtro.db"
TRIGGER_SQL = """
CREATE TRIGGER IF NOT EXISTS trg_block_ignorable_pending
BEFORE INSERT ON pending_room_images
FOR EACH ROW
WHEN (SELECT is_ignorable FROM raw_messages WHERE id = NEW.room_id) = 1
BEGIN
    SELECT RAISE(ABORT, 'Cannot insert pending image for ignorable message');
END;
"""

# 1. Ensure column exists (ignore error if already present)
conn = sqlite3.connect(str(DB_PATH))
cur = conn.cursor()
try:
    cur.execute("ALTER TABLE raw_messages ADD COLUMN is_ignorable INTEGER DEFAULT 0")
    print("Added column is_ignorable to raw_messages")
except sqlite3.OperationalError as e:
    if "duplicate column name" in str(e).lower() or "already exists" in str(e).lower():
        print("Column is_ignorable already exists – skipping")
    else:
        raise

# 2. Apply trigger
cur.executescript(TRIGGER_SQL)
conn.commit()
print("Applied ignorable trigger.")
conn.close()
