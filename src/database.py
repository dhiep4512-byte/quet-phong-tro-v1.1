import re
import sqlite3
import hashlib
import json
from pathlib import Path
from datetime import datetime, timedelta, timezone
from typing import Optional

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "phongtro.db"
MANUAL_IMAGE_DIR = Path(__file__).resolve().parent.parent / "data" / "zalo_images"
MAX_MANUAL_IMAGE_SIZE_BYTES = 20 * 1024 * 1024
VIETNAM_TIMEZONE = timezone(timedelta(hours=7))


def format_vietnam_datetime(value: str) -> str:
    if not value:
        return ""
    timestamp = datetime.fromisoformat(value)
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    return timestamp.astimezone(VIETNAM_TIMEZONE).strftime("%Y-%m-%d %H:%M:%S")

def get_connection():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA cache_size = -32000")
    return conn

def init_db():
    conn = get_connection()
    cursor = conn.cursor()
    
    # Bảng tin nhắn gốc từ Zalo (có cột is_ignorable để lưu trạng thái)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS raw_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        message_hash TEXT UNIQUE,
        group_name TEXT,
        sender TEXT,
        raw_text TEXT,
        images_json TEXT DEFAULT '[]',
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        status TEXT DEFAULT 'pending', -- pending, processed, ignored
        is_ignorable INTEGER DEFAULT 0
    )
    """)
    
    # Bảng phòng trọ đã bóc tách & nội dung bài đăng
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS rooms (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        raw_message_id INTEGER,
        group_name TEXT,
        title TEXT,
        price TEXT,
        area TEXT,
        address TEXT,
        district TEXT,
        city TEXT,
        amenities_json TEXT DEFAULT '[]',
        listing_details_json TEXT DEFAULT '{}',
        contact_phone TEXT,
        original_text TEXT,
        images_json TEXT DEFAULT '[]',
        fb_caption TEXT,
        threads_caption TEXT,
        sheets_synced INTEGER DEFAULT 0,
        studio_sheets_synced INTEGER DEFAULT 0,
        studio_drive_link TEXT DEFAULT '',
        fb_posted INTEGER DEFAULT 0,
        fb_post_id TEXT DEFAULT '',
        threads_posted INTEGER DEFAULT 0,
        threads_post_id TEXT DEFAULT '',
        status TEXT DEFAULT 'draft', -- draft, approved, posted, rejected
        error_message TEXT DEFAULT '',
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (raw_message_id) REFERENCES raw_messages (id)
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS pending_room_images (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        fingerprint TEXT UNIQUE,
        group_name TEXT NOT NULL,
        raw_text TEXT DEFAULT '',
        images_json TEXT NOT NULL DEFAULT '[]',
        status TEXT NOT NULL DEFAULT 'pending',
        room_id INTEGER,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (room_id) REFERENCES rooms (id)
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS scan_tracking (
        group_name TEXT PRIMARY KEY,
        last_scanned_at TEXT NOT NULL,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
    )
    """)

    # Bảng lưu từng lần quét (scan session)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS scan_sessions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        label TEXT,
        scanned_count INTEGER DEFAULT 0,
        rooms_count INTEGER DEFAULT 0,
        started_at DATETIME DEFAULT CURRENT_TIMESTAMP
    )
    """)

    room_columns = {
        row["name"] for row in cursor.execute("PRAGMA table_info(rooms)").fetchall()
    }
    if "listing_details_json" not in room_columns:
        cursor.execute(
            "ALTER TABLE rooms ADD COLUMN listing_details_json TEXT DEFAULT '{}'"
        )
    if "scan_session_id" not in room_columns:
        cursor.execute(
            "ALTER TABLE rooms ADD COLUMN scan_session_id INTEGER DEFAULT NULL"
        )
    if "studio_sheets_synced" not in room_columns:
        cursor.execute(
            "ALTER TABLE rooms ADD COLUMN studio_sheets_synced INTEGER DEFAULT 0"
        )
    if "studio_drive_link" not in room_columns:
        cursor.execute(
            "ALTER TABLE rooms ADD COLUMN studio_drive_link TEXT DEFAULT ''"
        )

    # Các chỉ mục tối ưu tốc độ truy vấn
    if "status" in room_columns:
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_rooms_status ON rooms(status)")
    if "created_at" in room_columns:
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_rooms_created ON rooms(created_at)")
    raw_columns = {
        row["name"] for row in cursor.execute("PRAGMA table_info(raw_messages)").fetchall()
    }
    if "cli_msg_id" not in raw_columns:
        cursor.execute(
            "ALTER TABLE raw_messages ADD COLUMN cli_msg_id TEXT DEFAULT ''"
        )
        raw_columns.add("cli_msg_id")
    if "message_hash" in raw_columns:
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_raw_hash ON raw_messages(message_hash)")
    if "cli_msg_id" in raw_columns:
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_raw_cli_msg_id ON raw_messages(group_name, cli_msg_id)")
    pending_columns = {
        row["name"] for row in cursor.execute("PRAGMA table_info(pending_room_images)").fetchall()
    }
    if "status" in pending_columns:
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_pending_status ON pending_room_images(status)")
    
    # ---- Trigger: ngăn chặn pending images và rooms cho tin ignorable ----
    cursor.executescript("""
        DROP TRIGGER IF EXISTS trg_block_ignorable_pending;
        CREATE TRIGGER trg_block_ignorable_pending
        BEFORE INSERT ON pending_room_images
        FOR EACH ROW
        WHEN NEW.room_id IS NOT NULL AND (
            SELECT rm.is_ignorable
            FROM rooms r
            JOIN raw_messages rm ON rm.id = r.raw_message_id
            WHERE r.id = NEW.room_id
        ) = 1
        BEGIN
            SELECT RAISE(ABORT, 'Cannot insert pending image for ignorable message');
        END;

        CREATE TRIGGER IF NOT EXISTS trg_block_ignorable_rooms
        BEFORE INSERT ON rooms
        FOR EACH ROW
        WHEN (SELECT is_ignorable FROM raw_messages WHERE id = NEW.raw_message_id) = 1
        BEGIN
            SELECT RAISE(ABORT, 'Cannot create room from ignorable raw message');
        END;
    """)
    # -----------------------------------------------------------
    conn.commit()
    conn.close()


def get_room_options_fast(limit: int = 150) -> list:
    """Truy vấn siêu tốc danh sách phòng (chỉ lấy id, tiêu đề, giá, khu vực) để đưa vào dropdown."""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT id, district, price, title FROM rooms ORDER BY id DESC LIMIT ?", (limit,))
        return [dict(row) for row in cursor.fetchall()]
    finally:
        conn.close()


def get_last_scan_time(group_name: Optional[str] = None) -> Optional[datetime]:
    """Trả về thời điểm quét gần nhất (mặc định theo giờ Việt Nam)."""
    target = group_name.strip() if group_name else "__global__"
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT last_scanned_at FROM scan_tracking WHERE group_name = ?",
            (target,),
        ).fetchone()
        if row and row["last_scanned_at"]:
            dt = datetime.fromisoformat(row["last_scanned_at"])
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=VIETNAM_TIMEZONE)
            return dt
        return None
    except Exception:
        return None
    finally:
        conn.close()


def set_last_scan_time(
    group_name: Optional[str] = None,
    scan_time: Optional[datetime] = None,
    allow_rollback: bool = False,
) -> datetime:
    """Lưu thời điểm quét gần nhất (mặc định không cho phép tự kéo lùi mốc cũ hơn mốc đã lưu)."""
    target = group_name.strip() if group_name else "__global__"
    if scan_time is None:
        scan_time = datetime.now(VIETNAM_TIMEZONE)
    elif scan_time.tzinfo is None:
        scan_time = scan_time.replace(tzinfo=VIETNAM_TIMEZONE)
    conn = get_connection()
    try:
        if not allow_rollback:
            row = conn.execute(
                "SELECT last_scanned_at FROM scan_tracking WHERE group_name = ?",
                (target,),
            ).fetchone()
            if row and row["last_scanned_at"]:
                try:
                    existing_dt = datetime.fromisoformat(row["last_scanned_at"])
                    if existing_dt.tzinfo is None:
                        existing_dt = existing_dt.replace(tzinfo=VIETNAM_TIMEZONE)
                    if scan_time <= existing_dt:
                        return existing_dt
                except Exception:
                    pass
        iso_str = scan_time.isoformat()
        conn.execute(
            """
            INSERT INTO scan_tracking (group_name, last_scanned_at, updated_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(group_name) DO UPDATE SET
                last_scanned_at = excluded.last_scanned_at,
                updated_at = CURRENT_TIMESTAMP
            """,
            (target, iso_str),
        )
        conn.commit()
        return scan_time
    finally:
        conn.close()


def clear_last_scan_time(group_name: Optional[str] = None) -> None:
    """Xóa mốc thời gian quét để cho phép quét lại từ đầu."""
    conn = get_connection()
    try:
        if group_name:
            conn.execute(
                "DELETE FROM scan_tracking WHERE group_name = ?",
                (group_name.strip(),),
            )
        else:
            conn.execute("DELETE FROM scan_tracking")
        conn.commit()
    finally:
        conn.close()


def create_scan_session(label: str = "") -> int:
    """Tạo một lần quét mới, trả về scan_session_id."""
    conn = get_connection()
    try:
        cursor = conn.execute(
            "INSERT INTO scan_sessions (label, started_at) VALUES (?, CURRENT_TIMESTAMP)",
            (label,),
        )
        conn.commit()
        return cursor.lastrowid
    finally:
        conn.close()


def update_scan_session(session_id: int, scanned_count: int, rooms_count: int) -> None:
    """Cập nhật thống kê cho một lần quét."""
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE scan_sessions SET scanned_count = ?, rooms_count = ? WHERE id = ?",
            (scanned_count, rooms_count, session_id),
        )
        conn.commit()
    finally:
        conn.close()


def get_scan_sessions(limit: int = 50) -> list:
    """Trả về danh sách các lần quét gần nhất."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM scan_sessions ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()

# Các dòng reaction/timestamp/nút mở rộng của Zalo xuất hiện ở cuối tin nhắn
_ZALO_REACTION_LINE = re.compile(
    r"^(?:/-[A-Za-z]+|:[()><oODPpdSshH=~-]+|<3|\d{1,2}:\d{2}(?::\d{2})?|\d+|xem\s+thêm|see\s+more)$",
    re.IGNORECASE,
)
_ZALO_UNICODE_REACTION_LINE = re.compile(
    r"^[\s\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F\u200D\d]+$"
)


def _strip_zalo_reactions(text: str) -> str:
    """Cắt bỏ các dòng reaction/timestamp của Zalo ở cuối tin nhắn."""
    lines = text.splitlines()
    while lines:
        last = lines[-1].strip()
        if not last:
            lines.pop()
            continue
        if _ZALO_REACTION_LINE.match(last) or (
            len(last) <= 20 and _ZALO_UNICODE_REACTION_LINE.match(last) and not re.search(r"[A-Za-zÀ-ỹ]", last)
        ):
            lines.pop()
            continue
        break
    # Bỏ dòng tên người gửi ở đầu nếu bị DOM bắt dính (dòng ngắn, không chứa thông tin phòng)
    if len(lines) > 1:
        first = lines[0].replace("\xa0", " ").strip()
        if (
            len(first) <= 40
            and not re.search(r"[\d:/🌹🏠🏡📌✅👉⏰💰📍📞]", first)
            and not re.search(r"\b(?:mã|ma|địa chỉ|dia chi|phòng|phong|giá|gia|ccmn|studio)\b", first, re.IGNORECASE)
        ):
            lines.pop(0)
    return "\n".join(line.replace("\xa0", " ") for line in lines).strip()


def compute_hash(text: str, group_name: str, cli_msg_id: str = "") -> str:
    """Tạo hash để nhận dạng tin nhắn, bỏ qua các reaction/timestamp Zalo."""
    cli_part = f"cli:{cli_msg_id.strip()}::" if str(cli_msg_id or "").strip() else ""
    cleaned = f"{group_name.strip()}::{cli_part}{_strip_zalo_reactions(text).strip()}"
    return hashlib.sha256(cleaned.encode("utf-8")).hexdigest()


def get_existing_message_hashes(group_name: str = None) -> set:
    """Trả về tập hợp hash của các tin nhắn đã quét trước đó."""
    conn = get_connection()
    try:
        if group_name:
            cursor = conn.execute(
                "SELECT message_hash FROM raw_messages WHERE group_name = ?",
                (group_name.strip(),),
            )
        else:
            cursor = conn.execute("SELECT message_hash FROM raw_messages")
        return {row[0] for row in cursor.fetchall() if row[0]}
    except Exception:
        return set()
    finally:
        conn.close()


def get_existing_cli_msg_ids(group_name: str = None) -> set:
    """Trả về tập hợp cli_msg_id đã quét trước đó."""
    conn = get_connection()
    try:
        if group_name:
            cursor = conn.execute(
                "SELECT cli_msg_id FROM raw_messages WHERE group_name = ? AND cli_msg_id IS NOT NULL AND cli_msg_id != ''",
                (group_name.strip(),),
            )
        else:
            cursor = conn.execute(
                "SELECT cli_msg_id FROM raw_messages WHERE cli_msg_id IS NOT NULL AND cli_msg_id != ''"
            )
        return {row[0] for row in cursor.fetchall() if row[0]}
    except Exception:
        return set()
    finally:
        conn.close()


def has_previous_content_hash(
    group_name: str,
    raw_text: str,
    exclude_raw_id: Optional[int] = None,
) -> bool:
    """Kiểm tra nội dung bài đăng đã từng tồn tại trong nhóm trước đó hay chưa (để gắn nhãn đăng lại)."""
    if not raw_text:
        return False
    base_hash = compute_hash(raw_text, group_name)
    norm_target = _strip_zalo_reactions(raw_text).strip()
    conn = get_connection()
    try:
        if exclude_raw_id is not None:
            row = conn.execute(
                "SELECT id FROM raw_messages WHERE message_hash = ? AND id != ? LIMIT 1",
                (base_hash, exclude_raw_id),
            ).fetchone()
            if row:
                return True
            rows = conn.execute(
                "SELECT raw_text FROM raw_messages WHERE group_name = ? AND id != ? ORDER BY id DESC LIMIT 400",
                (group_name.strip(), exclude_raw_id),
            ).fetchall()
        else:
            row = conn.execute(
                "SELECT id FROM raw_messages WHERE message_hash = ? LIMIT 1",
                (base_hash,),
            ).fetchone()
            if row:
                return True
            rows = conn.execute(
                "SELECT raw_text FROM raw_messages WHERE group_name = ? ORDER BY id DESC LIMIT 400",
                (group_name.strip(),),
            ).fetchall()
        return any(_strip_zalo_reactions(r["raw_text"] or "").strip() == norm_target for r in rows)
    except Exception:
        return False
    finally:
        conn.close()


def get_existing_room_image_hashes(group_name: str = None) -> set:
    """Trả về tập hợp SHA-256 (hoặc stem tên tệp) các ảnh đã gắn cho các phòng trong nhóm."""
    conn = get_connection()
    try:
        if group_name:
            rows = conn.execute(
                "SELECT images_json FROM rooms WHERE group_name = ? AND images_json IS NOT NULL AND images_json != '[]'",
                (group_name.strip(),),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT images_json FROM rooms WHERE images_json IS NOT NULL AND images_json != '[]'"
            ).fetchall()
        hashes = set()
        for row in rows:
            try:
                imgs = json.loads(row[0] or "[]")
            except Exception:
                continue
            for img in imgs:
                if isinstance(img, dict):
                    if img.get("sha256"):
                        hashes.add(str(img["sha256"]))
                    p_str = img.get("path") or ""
                    if p_str:
                        hashes.add(Path(p_str).stem)
                elif isinstance(img, str) and img:
                    hashes.add(Path(img).stem)
        return hashes
    except Exception:
        return set()
    finally:
        conn.close()


def _image_aliases(image):
    if isinstance(image, dict):
        return [
            image[key]
            for key in ("path", "url", "source_url")
            if image.get(key)
        ]
    return [image] if image else []


def insert_raw_message(
    group_name: str,
    sender: str,
    raw_text: str,
    images: list = None,
    cli_msg_id: str = "",
) -> int:
    """Lưu tin nhắn gốc, trả về ID nếu là tin mới hoặc chưa xử lý xong, hoặc None nếu đã xử lý (chống trùng lặp theo cliMsgId/hash)."""
    if not raw_text or len(raw_text.strip()) < 10:
        return None
    
    cli_key = str(cli_msg_id or "").strip()
    msg_hash = compute_hash(raw_text, group_name, cli_msg_id=cli_key)
    conn = get_connection()
    try:
        cursor = conn.cursor()
        images_json = json.dumps(images or [], ensure_ascii=False)
        
        # Kiểm tra trùng lặp theo cli_msg_id trước (nếu có), sau đó mới theo message_hash
        existing = None
        if cli_key:
            cursor.execute(
                "SELECT id, status FROM raw_messages WHERE group_name = ? AND cli_msg_id = ? LIMIT 1",
                (group_name.strip(), cli_key),
            )
            existing = cursor.fetchone()
        if existing is None:
            cursor.execute("SELECT id, status FROM raw_messages WHERE message_hash = ?", (msg_hash,))
            existing = cursor.fetchone()
        if existing:
            # Nếu tin nhắn trước đó chưa xử lý thành công (ví dụ lỗi API key), cho phép xử lý lại
            if existing["status"] == "pending":
                return existing["id"]
            # Đã xử lý rồi -> Bỏ qua để chống trùng lặp
            return None

        try:
            cursor.execute("""
            INSERT INTO raw_messages (message_hash, group_name, sender, raw_text, images_json, status, cli_msg_id)
            VALUES (?, ?, ?, ?, ?, 'pending', ?)
            """, (msg_hash, group_name, sender, raw_text, images_json, cli_key))
            conn.commit()
            return cursor.lastrowid
        except sqlite3.IntegrityError:
            return None
    finally:
        conn.close()

def merge_raw_message_images(
    group_name: str,
    raw_text: str,
    images: list = None,
    cli_msg_id: str = "",
) -> None:
    if not images:
        return

    conn = get_connection()
    try:
        cli_key = str(cli_msg_id or "").strip()
        row = None
        if cli_key:
            row = conn.execute(
                "SELECT id, images_json FROM raw_messages WHERE group_name = ? AND cli_msg_id = ? LIMIT 1",
                (group_name.strip(), cli_key),
            ).fetchone()
        if row is None:
            row = conn.execute(
                "SELECT id, images_json FROM raw_messages WHERE message_hash = ?",
                (compute_hash(raw_text, group_name),)
            ).fetchone()
        if not row:
            return

        stored_images = json.loads(row["images_json"] or "[]")
        image_indexes = {}
        for index, image in enumerate(stored_images):
            for alias in _image_aliases(image):
                image_indexes[alias] = index
        for image in images:
            aliases = _image_aliases(image)
            existing_index = next(
                (image_indexes[alias] for alias in aliases if alias in image_indexes),
                None,
            )
            if existing_index is None:
                existing_index = len(stored_images)
                stored_images.append(image)
                for alias in aliases:
                    image_indexes[alias] = existing_index
            elif (
                isinstance(image, dict)
                and image.get("path")
                and (
                    not isinstance(stored_images[existing_index], dict)
                    or not stored_images[existing_index].get("path")
                )
            ):
                stored_images[existing_index] = image
                for alias in aliases:
                    image_indexes[alias] = existing_index

        if stored_images and all(isinstance(im, dict) for im in stored_images):
            try:
                from src.zalo_pairing import _dedupe_images
                stored_images = _dedupe_images(stored_images)
            except Exception:
                pass

        images_json = json.dumps(stored_images, ensure_ascii=False)
        conn.execute(
            "UPDATE raw_messages SET images_json = ? WHERE id = ?",
            (images_json, row["id"])
        )
        room_rows = conn.execute(
            "SELECT id, images_json FROM rooms WHERE raw_message_id = ?",
            (row["id"],),
        ).fetchall()
        for room in room_rows:
            room_images = json.loads(room["images_json"] or "[]")
            room_image_indexes = {}
            for index, image in enumerate(room_images):
                for alias in _image_aliases(image):
                    room_image_indexes[alias] = index
            for image in stored_images:
                aliases = _image_aliases(image)
                existing_index = next(
                    (
                        room_image_indexes[alias]
                        for alias in aliases
                        if alias in room_image_indexes
                    ),
                    None,
                )
                if aliases and existing_index is None:
                    existing_index = len(room_images)
                    room_images.append(image)
                    for alias in aliases:
                        room_image_indexes[alias] = existing_index
                elif (
                    isinstance(image, dict)
                    and image.get("path")
                    and existing_index is not None
                    and isinstance(room_images[existing_index], dict)
                    and not room_images[existing_index].get("path")
                ):
                    room_images[existing_index] = image
                    for alias in aliases:
                        room_image_indexes[alias] = existing_index
            if room_images and all(isinstance(im, dict) for im in room_images):
                try:
                    from src.zalo_pairing import _dedupe_images
                    room_images = _dedupe_images(room_images)
                except Exception:
                    pass
            conn.execute(
                "UPDATE rooms SET images_json = ? WHERE id = ?",
                (json.dumps(room_images, ensure_ascii=False), room["id"]),
            )
        conn.commit()
    finally:
        conn.close()


def attach_images_to_room_for_message(
    group_name: str, raw_text: str, images: list
) -> Optional[int]:
    saved_images = [
        image
        for image in images or []
        if isinstance(image, dict) and image.get("path")
    ]
    if not saved_images:
        return 0

    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT raw_messages.id AS raw_id, raw_messages.images_json AS raw_images,
                   rooms.id AS room_id, rooms.images_json AS room_images
            FROM raw_messages
            JOIN rooms ON rooms.raw_message_id = raw_messages.id
            WHERE raw_messages.message_hash = ?
            """,
            (compute_hash(raw_text, group_name),),
        ).fetchall()
        if len(rows) != 1:
            return None

        row = rows[0]
        raw_images = json.loads(row["raw_images"] or "[]")
        room_images = json.loads(row["room_images"] or "[]")

        def append_unique(target_images, new_images):
            aliases = {
                alias
                for existing in target_images
                for alias in _image_aliases(existing)
            }
            added = 0
            for image in new_images:
                image_aliases = _image_aliases(image)
                if image_aliases and aliases.isdisjoint(image_aliases):
                    target_images.append(image)
                    aliases.update(image_aliases)
                    added += 1
            return added

        append_unique(raw_images, saved_images)
        added_to_room = append_unique(room_images, saved_images)
        conn.execute(
            "UPDATE raw_messages SET images_json = ? WHERE id = ?",
            (json.dumps(raw_images, ensure_ascii=False), row["raw_id"]),
        )
        conn.execute(
            "UPDATE rooms SET images_json = ? WHERE id = ?",
            (json.dumps(room_images, ensure_ascii=False), row["room_id"]),
        )
        conn.commit()
        return added_to_room
    finally:
        conn.close()


def insert_room(raw_id: int, group_name: str, room_data: dict, fb_caption: str = "", threads_caption: str = "", status: str = "draft", scan_session_id: int = None) -> int:
    conn = get_connection()
    try:
        cursor = conn.cursor()
        
        amenities_json = json.dumps(room_data.get("amenities", []), ensure_ascii=False)
        images_json = json.dumps(room_data.get("images", []), ensure_ascii=False)
        
        listing_details_json = json.dumps(
            room_data.get("listing_details", {}), ensure_ascii=False
        )
        cursor.execute("""
        INSERT INTO rooms (
            raw_message_id, group_name, title, price, area, address, district, city,
            amenities_json, listing_details_json, contact_phone, original_text, images_json,
            fb_caption, threads_caption, status, scan_session_id
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            raw_id,
            group_name,
            room_data.get("title", ""),
            room_data.get("price", ""),
            room_data.get("area", ""),
            room_data.get("address", ""),
            room_data.get("district", ""),
            room_data.get("city", "TP. Hồ Chí Minh"),
            amenities_json,
            listing_details_json,
            room_data.get("contact_phone", ""),
            room_data.get("original_text", ""),
            images_json,
            fb_caption,
            threads_caption,
            status,
            scan_session_id,
        ))
        
        room_id = cursor.lastrowid
        
        if raw_id:
            cursor.execute("UPDATE raw_messages SET status = 'processed' WHERE id = ?", (raw_id,))
        
        conn.commit()
        return room_id
    finally:
        conn.close()

def get_rooms(limit: int | None = 50, status: str = None, scan_session_id: int = None) -> list:
    conn = get_connection()
    try:
        cursor = conn.cursor()
        
        conditions = []
        params = []
        if status:
            conditions.append("status = ?")
            params.append(status)
        if scan_session_id is not None:
            conditions.append("scan_session_id = ?")
            params.append(scan_session_id)

        where_clause = ("WHERE " + " AND ".join(conditions)) if conditions else ""

        if limit is not None and limit > 0:
            cursor.execute(f"SELECT * FROM rooms {where_clause} ORDER BY id DESC LIMIT ?", params + [limit])
        else:
            cursor.execute(f"SELECT * FROM rooms {where_clause} ORDER BY id DESC", params)
            
        rows = [dict(row) for row in cursor.fetchall()]
    finally:
        conn.close()
    
    # Parse JSON fields
    for row in rows:
        row["amenities"] = json.loads(row.get("amenities_json") or "[]")
        row["images"] = json.loads(row.get("images_json") or "[]")
        row["listing_details"] = json.loads(row.get("listing_details_json") or "{}")
    return rows

def get_room_by_id(room_id: int) -> dict:
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM rooms WHERE id = ?", (room_id,))
        row = cursor.fetchone()
    finally:
        conn.close()
    if row:
        d = dict(row)
        d["amenities"] = json.loads(d.get("amenities_json") or "[]")
        d["images"] = json.loads(d.get("images_json") or "[]")
        d["listing_details"] = json.loads(d.get("listing_details_json") or "{}")
        return d
    return None


def save_pending_room_images(group_name: str, raw_text: str, images: list) -> int:
    saved_images = [
        image for image in images
        if isinstance(image, dict) and image.get("path")
    ]
    if not saved_images:
        return None

    identity = "\0".join(
        [group_name, raw_text]
        + sorted(image.get("path", "") for image in saved_images)
    )
    fingerprint = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    conn = get_connection()
    try:
        cursor = conn.execute(
            """
            INSERT OR IGNORE INTO pending_room_images
                (fingerprint, group_name, raw_text, images_json)
            VALUES (?, ?, ?, ?)
            """,
            (
                fingerprint,
                group_name,
                raw_text,
                json.dumps(saved_images, ensure_ascii=False),
            ),
        )
        conn.commit()
        return cursor.lastrowid if cursor.rowcount else None
    finally:
        conn.close()


def get_pending_room_images(limit: int = 100) -> list:
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT * FROM pending_room_images
            WHERE status = 'pending'
            ORDER BY id DESC LIMIT ?
            """,
            (limit,),
        ).fetchall()
        pending = [dict(row) for row in rows]
        for item in pending:
            item["images"] = json.loads(item.get("images_json") or "[]")
        return pending
    finally:
        conn.close()


def remove_pending_room_image(pending_id: int, image_path: str) -> int:
    conn = get_connection()
    try:
        pending = conn.execute(
            """
            SELECT images_json FROM pending_room_images
            WHERE id = ? AND status = 'pending'
            """,
            (pending_id,),
        ).fetchone()
        if not pending:
            raise ValueError("Nhóm ảnh chờ xác nhận không tồn tại.")

        images = json.loads(pending["images_json"] or "[]")
        remaining_images = [
            image
            for image in images
            if not (
                isinstance(image, dict)
                and image.get("path") == image_path
            )
        ]
        if len(remaining_images) == len(images):
            raise ValueError("Không tìm thấy ảnh này trong nhóm chờ.")

        status = "pending" if remaining_images else "dismissed"
        conn.execute(
            """
            UPDATE pending_room_images
            SET images_json = ?, status = ?
            WHERE id = ?
            """,
            (
                json.dumps(remaining_images, ensure_ascii=False),
                status,
                pending_id,
            ),
        )
        conn.commit()
        return len(remaining_images)
    finally:
        conn.close()


def assign_pending_room_images(pending_id: int, room_id: int) -> int:
    conn = get_connection()
    try:
        pending = conn.execute(
            """
            SELECT images_json FROM pending_room_images
            WHERE id = ? AND status = 'pending'
            """,
            (pending_id,),
        ).fetchone()
        if not pending:
            raise ValueError("Ảnh chờ ghép không tồn tại hoặc đã được xử lý.")

        room = conn.execute(
            "SELECT images_json FROM rooms WHERE id = ?", (room_id,)
        ).fetchone()
        if not room:
            raise ValueError(f"Không tìm thấy phòng ID {room_id}.")

        current_images = json.loads(room["images_json"] or "[]")
        images = json.loads(pending["images_json"] or "[]")
        image_indexes = {}
        for index, image in enumerate(current_images):
            image_key = (
                image.get("url") or image.get("path", "")
                if isinstance(image, dict)
                else image
            )
            if image_key:
                image_indexes[image_key] = index

        updated_count = 0
        for image in images:
            if not isinstance(image, dict) or not image.get("path"):
                continue
            image_key = image.get("url") or image.get("path")
            existing_index = image_indexes.get(image_key)
            if existing_index is None:
                image_indexes[image_key] = len(current_images)
                current_images.append(image)
                updated_count += 1
            elif (
                isinstance(current_images[existing_index], dict)
                and not current_images[existing_index].get("path")
            ):
                current_images[existing_index] = image
                updated_count += 1
        conn.execute(
            "UPDATE rooms SET images_json = ? WHERE id = ?",
            (
                json.dumps(current_images, ensure_ascii=False),
                room_id,
            ),
        )
        conn.execute(
            """
            UPDATE pending_room_images
            SET status = 'assigned', room_id = ?
            WHERE id = ? AND status = 'pending'
            """,
            (room_id, pending_id),
        )
        conn.commit()
        return updated_count
    finally:
        conn.close()


def dismiss_pending_room_images(pending_id: int) -> None:
    conn = get_connection()
    try:
        conn.execute(
            """
            UPDATE pending_room_images SET status = 'dismissed'
            WHERE id = ? AND status = 'pending'
            """,
            (pending_id,),
        )
        conn.commit()
    finally:
        conn.close()


def dismiss_all_pending_room_images() -> int:
    conn = get_connection()
    try:
        cur = conn.execute(
            """
            UPDATE pending_room_images SET status = 'dismissed'
            WHERE status = 'pending'
            """
        )
        count = cur.rowcount
        conn.commit()
        return count
    finally:
        conn.close()


def save_uploaded_room_images(room_id: int, uploads: list) -> int:
    if not uploads:
        raise ValueError("Hãy chọn ít nhất một ảnh để tải lên.")

    validated_uploads = []
    for filename, image_bytes in uploads:
        if len(image_bytes) > MAX_MANUAL_IMAGE_SIZE_BYTES:
            raise ValueError(f"Ảnh {filename} vượt quá giới hạn 20 MB.")
        if image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
            extension = ".png"
        elif image_bytes.startswith(b"\xff\xd8\xff"):
            extension = ".jpg"
        elif (
            len(image_bytes) >= 12
            and image_bytes[:4] == b"RIFF"
            and image_bytes[8:12] == b"WEBP"
        ):
            extension = ".webp"
        else:
            raise ValueError(
                f"Ảnh {filename} không phải PNG, JPG hoặc WEBP hợp lệ."
            )
        validated_uploads.append((image_bytes, extension))

    conn = get_connection()
    try:
        room = conn.execute(
            "SELECT images_json FROM rooms WHERE id = ?", (room_id,)
        ).fetchone()
        if not room:
            raise ValueError(f"Không tìm thấy phòng ID {room_id}.")

        current_images = json.loads(room["images_json"] or "[]")
        known_paths = {
            image.get("path")
            for image in current_images
            if isinstance(image, dict) and image.get("path")
        }
        MANUAL_IMAGE_DIR.mkdir(parents=True, exist_ok=True)
        added_images = []
        for image_bytes, extension in validated_uploads:
            digest = hashlib.sha256(image_bytes).hexdigest()
            image_path = MANUAL_IMAGE_DIR / (
                f"manual_room_{room_id}_{digest}{extension}"
            )
            relative_path = (
                Path("data") / "zalo_images" / image_path.name
            ).as_posix()
            if relative_path in known_paths:
                continue
            if not image_path.exists():
                image_path.write_bytes(image_bytes)
            added_images.append(
                {"url": "", "path": relative_path}
            )
            known_paths.add(relative_path)

        if added_images:
            conn.execute(
                "UPDATE rooms SET images_json = ? WHERE id = ?",
                (
                    json.dumps(current_images + added_images, ensure_ascii=False),
                    room_id,
                ),
            )
            conn.commit()
        return len(added_images)
    finally:
        conn.close()


def remove_room_image(room_id: int, image_path: str) -> int:
    """Xóa một ảnh cụ thể khỏi danh sách ảnh của phòng."""
    conn = get_connection()
    try:
        room = conn.execute(
            "SELECT images_json FROM rooms WHERE id = ?", (room_id,)
        ).fetchone()
        if not room:
            raise ValueError(f"Không tìm thấy phòng ID {room_id}.")
        images = json.loads(room["images_json"] or "[]")
        remaining = [
            img for img in images
            if not (isinstance(img, dict) and img.get("path") == image_path)
        ]
        conn.execute(
            "UPDATE rooms SET images_json = ? WHERE id = ?",
            (json.dumps(remaining, ensure_ascii=False), room_id),
        )
        conn.commit()
        return len(remaining)
    finally:
        conn.close()


def delete_room_local_images(room_id: int, base_dir: Optional[Path] = None) -> int:
    """Xóa các tệp ảnh cục bộ của phòng trên máy tính và làm trống images_json sau khi đã đẩy lên Drive."""
    root_dir = Path(base_dir) if base_dir else Path(__file__).resolve().parent.parent
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT images_json FROM rooms WHERE id = ?",
            (room_id,),
        ).fetchone()
        if not row:
            return 0
        images = json.loads(row["images_json"] or "[]")
        rel_paths = [
            img.get("path", "").strip()
            for img in images
            if isinstance(img, dict) and img.get("path")
        ]
        conn.execute(
            "UPDATE rooms SET images_json = '[]' WHERE id = ?",
            (room_id,),
        )
        conn.commit()

        if not rel_paths:
            return 0

        other_rows = conn.execute(
            "SELECT images_json FROM rooms WHERE id != ?",
            (room_id,),
        ).fetchall()
        referenced_elsewhere = set()
        for other in other_rows:
            try:
                for img in json.loads(other["images_json"] or "[]"):
                    if isinstance(img, dict) and img.get("path"):
                        referenced_elsewhere.add(img["path"].strip())
            except Exception:
                continue

        deleted_count = 0
        root_resolved = root_dir.resolve()
        for rel_path in set(rel_paths):
            if rel_path in referenced_elsewhere:
                continue
            target_path = (root_dir / rel_path).resolve()
            if root_resolved not in target_path.parents and target_path != root_resolved:
                continue
            if target_path.is_file():
                try:
                    target_path.unlink()
                    deleted_count += 1
                except OSError:
                    pass
        return deleted_count
    finally:
        conn.close()

def delete_room(room_id: int) -> bool:
    """Xóa một bản ghi phòng khỏi bảng rooms theo id."""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM rooms WHERE id = ?", (room_id,))
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()


def delete_all_rooms() -> int:
    """Xóa toàn bộ bản ghi trong bảng rooms (giữ nguyên sqlite_sequence và raw_messages)."""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM rooms")
        conn.commit()
        return cursor.rowcount
    finally:
        conn.close()


def update_room(room_id: int, updates: dict):
    if not updates:
        return
    conn = get_connection()
    try:
        cursor = conn.cursor()
        
        fields = []
        values = []
        for k, v in updates.items():
            if k in ["amenities", "images"]:
                fields.append(f"{k}_json = ?")
                values.append(json.dumps(v, ensure_ascii=False))
            elif k == "listing_details":
                fields.append("listing_details_json = ?")
                values.append(json.dumps(v, ensure_ascii=False))
            else:
                fields.append(f"{k} = ?")
                values.append(v)
                
        values.append(room_id)
        query = f"UPDATE rooms SET {', '.join(fields)} WHERE id = ?"
        cursor.execute(query, tuple(values))
        conn.commit()
    finally:
        conn.close()

def get_statistics() -> dict:
    conn = get_connection()
    try:
        cursor = conn.cursor()
        
        cursor.execute("SELECT COUNT(*) FROM raw_messages")
        total_raw = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM rooms")
        total_rooms = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM rooms WHERE sheets_synced = 1")
        sheets_synced = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM rooms WHERE fb_posted = 1")
        fb_posted = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM rooms WHERE threads_posted = 1")
        threads_posted = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM rooms WHERE status = 'draft'")
        pending_approval = cursor.fetchone()[0]
    finally:
        conn.close()
    return {
        "total_raw_messages": total_raw,
        "total_rooms": total_rooms,
        "sheets_synced": sheets_synced,
        "fb_posted": fb_posted,
        "threads_posted": threads_posted,
        "pending_approval": pending_approval
    }

def auto_heal_missing_room_images() -> int:
    """
    Tự động tìm và ghép ảnh từ hàng chờ (pending_room_images) cho các phòng
    trong cơ sở dữ liệu hiện đang bị thiếu ảnh (images_json == '[]').
    """
    conn = get_connection()
    try:
        cur = conn.cursor()
        empty_rooms = cur.execute("""
            SELECT id, raw_message_id, group_name, created_at, original_text 
            FROM rooms 
            WHERE images_json IS NULL OR images_json = '[]' OR images_json = ''
            ORDER BY id DESC
        """).fetchall()

        from src.zalo_pairing import (
            _extract_listing_codes,
            _has_multiple_listing_addresses,
            _is_chat_page_transcript,
            _is_different_listing_boundary,
        )

        # Thu thập toàn bộ đường dẫn/stem ảnh đã thuộc về các phòng trong DB để tránh gắn trùng
        assigned_paths_by_group = {}
        for r_row in cur.execute(
            "SELECT group_name, images_json FROM rooms WHERE images_json IS NOT NULL AND images_json != '[]'"
        ).fetchall():
            g_key = r_row["group_name"] or ""
            g_set = assigned_paths_by_group.setdefault(g_key, set())
            try:
                for r_im in json.loads(r_row["images_json"] or "[]"):
                    if isinstance(r_im, dict) and r_im.get("path"):
                        g_set.add(r_im["path"])
                        g_set.add(Path(r_im["path"]).stem)
            except Exception:
                pass
        consumed_pending_ids = set()

        healed_count = 0
        for room in empty_rooms:
            room_id = room["id"]
            group_name = room["group_name"]
            created_at = room["created_at"]
            raw_id = room["raw_message_id"]
            group_assigned = assigned_paths_by_group.setdefault(group_name or "", set())

            pendings = cur.execute("""
                SELECT id, raw_text, images_json 
                FROM pending_room_images 
                WHERE group_name = ? 
                AND status = 'pending'
                AND room_id IS NULL
                AND raw_text != ''
                ORDER BY id ASC
            """, (group_name,)).fetchall()

            room_orig_text = room["original_text"] or ""
            room_hash = compute_hash(room_orig_text, group_name) if room_orig_text else ""
            room_codes = _extract_listing_codes(room_orig_text)

            matched_images = []
            matched_pending_ids = []
            for p in pendings:
                if p["id"] in consumed_pending_ids:
                    continue
                p_text = (p["raw_text"] if "raw_text" in p.keys() else "") or ""
                if not p_text.strip():
                    continue
                if _is_chat_page_transcript(p_text) or _has_multiple_listing_addresses(p_text):
                    continue
                p_codes = _extract_listing_codes(p_text)
                if len(p_codes) >= 2 and not (room_codes and p_codes <= room_codes):
                    continue
                p_hash = compute_hash(p_text, group_name)
                is_exact_match = bool(room_hash and p_hash == room_hash)
                is_code_match = bool(room_codes and p_codes and (room_codes & p_codes))
                if not (is_exact_match or is_code_match):
                    continue
                if room_orig_text and not is_exact_match:
                    try:
                        if _is_different_listing_boundary(p_text, room_orig_text):
                            continue
                    except Exception:
                        pass
                try:
                    p_imgs = json.loads(p["images_json"] or "[]")
                    added_for_p = False
                    for img in p_imgs:
                        if isinstance(img, dict) and img.get("path"):
                            rel_p = img["path"]
                            if rel_p in group_assigned or Path(rel_p).stem in group_assigned:
                                continue
                            img_path = Path(__file__).resolve().parent.parent / rel_p
                            if img_path.is_file():
                                matched_images.append(img)
                                added_for_p = True
                    if added_for_p:
                        matched_pending_ids.append(p["id"])
                except Exception:
                    pass

            if matched_images:
                unique_images = []
                seen_paths = set()
                for img in matched_images:
                    p = img.get("path")
                    if p and p not in seen_paths and p not in group_assigned and Path(p).stem not in group_assigned:
                        seen_paths.add(p)
                        unique_images.append(img)
                        group_assigned.add(p)
                        group_assigned.add(Path(p).stem)

                if unique_images:
                    imgs_json = json.dumps(unique_images, ensure_ascii=False)
                    cur.execute("UPDATE rooms SET images_json = ? WHERE id = ?", (imgs_json, room_id))
                    if raw_id:
                        cur.execute("UPDATE raw_messages SET images_json = ? WHERE id = ?", (imgs_json, raw_id))
                    for pid in matched_pending_ids:
                        consumed_pending_ids.add(pid)
                        cur.execute("UPDATE pending_room_images SET status = 'assigned', room_id = ? WHERE id = ?", (room_id, pid))
                    healed_count += 1

        conn.commit()
        return healed_count
    finally:
        conn.close()

# Tự động khởi tạo DB khi import
init_db()
