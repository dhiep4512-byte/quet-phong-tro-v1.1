"""
Script xóa toàn bộ ảnh Zalo chờ xác nhận (pending_room_images status='pending').
- Xóa file ảnh trên disk (trừ ảnh đã gắn vào phòng).
- Xóa hàng trong DB.
"""
import sqlite3
import json
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data" / "phongtro.db"

conn = sqlite3.connect(str(DB_PATH))
conn.row_factory = sqlite3.Row
c = conn.cursor()

# 1. Thu thập tất cả path ảnh đang được dùng bởi rooms
c.execute("SELECT images_json FROM rooms")
used_image_paths = set()
for r in c.fetchall():
    try:
        imgs = json.loads(r["images_json"] or "[]")
        for img in imgs:
            p = img.get("path") if isinstance(img, dict) else img
            if p:
                used_image_paths.add(os.path.normpath(str(p)))
    except Exception:
        pass

# 2. Lấy danh sách pending rows
c.execute("SELECT id, images_json FROM pending_room_images WHERE status = 'pending'")
pending_rows = c.fetchall()
print(f"Tổng số nhóm ảnh chờ: {len(pending_rows)}")

files_deleted = 0
files_kept = 0
errors = 0

for row in pending_rows:
    try:
        imgs = json.loads(row["images_json"] or "[]")
        for img in imgs:
            if isinstance(img, dict) and img.get("path"):
                p = os.path.normpath(str(img["path"]))
                if p in used_image_paths:
                    files_kept += 1
                else:
                    full_p = BASE_DIR / p
                    if full_p.is_file():
                        try:
                            full_p.unlink()
                            files_deleted += 1
                        except Exception as e:
                            print(f"  Lỗi xóa {p}: {e}")
                            errors += 1
    except Exception as e:
        print(f"  Lỗi parse row {row['id']}: {e}")

# 3. Xóa khỏi DB
c.execute("DELETE FROM pending_room_images WHERE status = 'pending'")
conn.commit()

# 4. Kết quả
c.execute("SELECT count(*) FROM pending_room_images WHERE status = 'pending'")
remaining = c.fetchone()[0]
conn.close()

print(f"✅ Đã xóa {len(pending_rows)} hàng khỏi DB.")
print(f"🗑  File ảnh đã xóa trên disk: {files_deleted}")
print(f"🔒 File giữ lại (đã gắn vào phòng): {files_kept}")
print(f"⚠️  Lỗi: {errors}")
print(f"📊 Hàng pending còn lại trong DB: {remaining}")
