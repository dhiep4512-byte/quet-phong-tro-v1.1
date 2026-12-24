import argparse
import json
import shutil
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "data" / "phongtro.db"
DEFAULT_OUT_DIR = BASE_DIR / "exported_rooms"


def export_rooms(room_ids: list[int] | None = None, out_dir: Path = DEFAULT_OUT_DIR) -> None:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    if room_ids:
        placeholders = ",".join("?" for _ in room_ids)
        query = f"SELECT id, images_json FROM rooms WHERE id IN ({placeholders})"
        rows = conn.execute(query, room_ids).fetchall()
    else:
        query = "SELECT id, images_json FROM rooms WHERE images_json IS NOT NULL AND images_json != '' AND images_json != '[]'"
        rows = conn.execute(query).fetchall()

    exported_rooms = 0
    copied_images = 0

    for row in rows:
        room_id = row["id"]
        try:
            images = json.loads(row["images_json"] or "[]")
        except json.JSONDecodeError:
            continue

        if not images:
            continue

        room_dir = out_dir / str(room_id)
        room_dir.mkdir(parents=True, exist_ok=True)

        room_count = 0
        for idx, item in enumerate(images, start=1):
            rel_path = item.get("path") if isinstance(item, dict) else str(item)
            if not rel_path:
                continue
            src_path = BASE_DIR / rel_path
            if not src_path.is_file():
                continue

            ext = src_path.suffix or ".jpg"
            dst_path = room_dir / f"{idx}{ext}"
            shutil.copy2(src_path, dst_path)
            room_count += 1
            copied_images += 1

        if room_count > 0:
            exported_rooms += 1

    conn.close()
    print(f"Đã xuất {copied_images} ảnh cho {exported_rooms} phòng vào: {out_dir}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Xuất ảnh của từng phòng theo ID từ phongtro.db")
    parser.add_argument("ids", nargs="*", type=int, help="Danh sách ID phòng cần xuất (bỏ trống để xuất tất cả)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT_DIR, help="Thư mục đầu ra")
    args = parser.parse_args()

    export_rooms(args.ids or None, args.out)


if __name__ == "__main__":
    main()
