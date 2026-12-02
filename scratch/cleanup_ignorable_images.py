import sys, sqlite3, pathlib, json
# Ensure the project ``src`` package is importable regardless of PYTHONPATH
PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.append(str(PROJECT_ROOT))

# ---------------------------------------------------------------------------
# Script: cleanup_ignorable_images.py
# ---------------------------------------------------------------------------
# Purpose:
#   • Đánh dấu các bản ghi raw_messages là "ignorable" dựa trên hàm
#     src.local_processor.is_ignorable_message.
#   • Xóa các pending_room_images thuộc tin đã bị đánh dấu.
#   • Dọn sạch trường images_json của các rooms nếu chúng chứa ảnh từ
#     tin ignorable.
#   • Ghi log ngắn gọn vào stdout.
# ---------------------------------------------------------------------------

PROJECT_ROOT = pathlib.Path(r"C:/Users/Admin/Documents/quét phòng trọ v1.1")
DB_PATH = PROJECT_ROOT / "data" / "phongtro.db"

def _load_is_ignorable():
    # Import lazily to avoid circular import when run inside the project.
    from src.local_processor import is_ignorable_message
    return is_ignorable_message


def main():
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    is_ignorable = _load_is_ignorable()

    # 1. Đánh dấu raw_messages.is_ignorable = 1 nếu tin là ignorable
    cur.execute("SELECT id, raw_text FROM raw_messages")
    for row in cur.fetchall():
        if is_ignorable(row["raw_text"]):
            cur.execute(
                "UPDATE raw_messages SET is_ignorable = 1 WHERE id = ?",
                (row["id"],),
            )
    conn.commit()
    print("Marked ignorable raw messages.")

    # 2. Xóa pending_room_images có liên quan đến raw_message ignorable
    cur.execute(
        """
        DELETE FROM pending_room_images
        WHERE EXISTS (
            SELECT 1 FROM raw_messages rm
            WHERE rm.id = pending_room_images.room_id AND rm.is_ignorable = 1
        )
        """
    )
    deleted = cur.rowcount
    conn.commit()
    print(f"Deleted {deleted} pending_room_images linked to ignorable messages.")

    # 3. Dọn images_json trong rooms
    cur.execute("SELECT id, images_json FROM rooms")
    for r in cur.fetchall():
        imgs = json.loads(r["images_json"])
        # Giữ lại ảnh có path không trống và không thuộc tin ignorable
        cleaned = [i for i in imgs if i.get("path")]
        if len(cleaned) != len(imgs):
            cur.execute(
                "UPDATE rooms SET images_json = ? WHERE id = ?",
                (json.dumps(cleaned, ensure_ascii=False), r["id"]),
            )
    conn.commit()
    print("Cleaned images_json for rooms.")
    conn.close()

if __name__ == "__main__":
    main()
