from pathlib import Path
from typing import Dict, Any, List
from config import load_config
from src.database import (
    insert_raw_message,
    merge_raw_message_images,
    has_previous_content_hash,
    insert_room,
    update_room,
    get_room_by_id,
)
from src.local_processor import (
    LocalProcessor,
    is_group_invite_message,
    is_ignorable_message,
    is_out_of_stock_message,
)
from src.google_sheets import GoogleSheetsSync, StudioGoogleSheetsSync
from src.social_publisher import SocialPublisher

LOG_DIR = Path(__file__).resolve().parent.parent / "logs"

def get_services():
    config = load_config()
    processor = LocalProcessor()
    
    sheets = GoogleSheetsSync(
        mode=config.get("google_sheets_mode", "webhook"),
        webhook_url=config.get("google_sheets_webhook_url", ""),
        webhook_token=config.get("google_sheets_webhook_token", ""),
        creds_path=config.get("google_sheets_creds_file", ""),
        spreadsheet_id=config.get("google_sheets_spreadsheet_id", "")
    )
    
    social = SocialPublisher(
        fb_page_id=config.get("facebook_page_id", ""),
        fb_access_token=config.get("facebook_access_token", ""),
        threads_user_id=config.get("threads_user_id", ""),
        threads_access_token=config.get("threads_access_token", "")
    )
    
    return config, processor, sheets, social


def get_studio_sheets_service(config: Dict[str, Any] = None) -> StudioGoogleSheetsSync:
    cfg = config or load_config()
    return StudioGoogleSheetsSync(
        mode=cfg.get("google_sheets_mode", "webhook"),
        webhook_url=cfg.get("studio_google_sheets_webhook_url", ""),
        webhook_token=cfg.get("studio_google_sheets_webhook_token", ""),
        creds_path=cfg.get("google_sheets_creds_file", ""),
        spreadsheet_id=cfg.get("studio_google_sheets_spreadsheet_id", ""),
        drive_folder_id=cfg.get("studio_google_drive_folder_id", ""),
    )

def _log_skipped_message(reason: str, group_name: str, raw_text: str) -> None:
    try:
        if len((raw_text or "").strip()) < 40:
            return
        from datetime import datetime
        log_dir = LOG_DIR
        log_dir.mkdir(parents=True, exist_ok=True)
        snippet = (raw_text or "").replace("\n", " ")[:120].replace('"', "'")
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(log_dir / "skipped_messages.log", "a", encoding="utf-8") as f:
            f.write(f"[{ts}] [{group_name}] {reason}: \"{snippet}\"\n")
    except Exception:
        pass


def process_single_message(raw_text: str, group_name: str = "Thủ công", sender: str = "Người dùng", images: list = None, auto_sync_sheets: bool = True, auto_post: bool = False, scan_session_id: int = None, *args, **kwargs) -> Dict[str, Any]:
    """
    Quy trình xử lý 1 tin nhắn Zalo:
    1. Kiểm tra trùng lặp & lưu vào DB
    2. Bóc tách dữ liệu phòng trọ bằng quy tắc cục bộ
    3. Tạo bài đăng Facebook & Threads theo mẫu
    4. Đẩy thông tin vào Google Sheets (nếu bật)
    5. Đăng bài lên MXH (nếu bật chế độ auto_post)
    """
    if is_group_invite_message(raw_text):
        return {
            "success": False,
            "skipped": True,
            "message": "Bỏ qua tin nhắn chứa link mời tham gia nhóm Zalo (zalo.me/g/...).",
        }

    if is_out_of_stock_message(raw_text):
        _log_skipped_message("out_of_stock", group_name, raw_text)
        return {
            "success": False,
            "skipped": True,
            "message": "Bỏ qua tin nhắn thông báo hết phòng / đã cọc.",
        }

    if is_ignorable_message(raw_text):
        return {
            "success": False,
            "skipped": True,
            "message": "Bỏ qua tin nhắn chỉ có thời gian/biểu tượng hoặc thông báo thu hồi.",
        }

    config, processor, sheets, social = get_services()
    force = kwargs.get("force", False) or group_name == "Thủ công"
    cli_msg_id = str(kwargs.get("cli_msg_id") or "").strip()
    is_repost_hint = bool(kwargs.get("is_repost", False))
    
    # 1. Lưu tin nhắn gốc
    raw_id = insert_raw_message(group_name, sender, raw_text, images, cli_msg_id=cli_msg_id)
    if raw_id is None:
        merge_raw_message_images(group_name, raw_text, images, cli_msg_id=cli_msg_id)
        if not force:
            if auto_post:
                from src.database import compute_hash, get_connection

                conn = get_connection()
                existing_room = None
                if cli_msg_id:
                    existing_room = conn.execute(
                        """
                        SELECT rooms.id, rooms.status, rooms.fb_posted, rooms.threads_posted
                        FROM rooms
                        JOIN raw_messages ON raw_messages.id = rooms.raw_message_id
                        WHERE raw_messages.group_name = ? AND raw_messages.cli_msg_id = ?
                        ORDER BY rooms.id DESC
                        LIMIT 1
                        """,
                        (group_name.strip(), cli_msg_id),
                    ).fetchone()
                if existing_room is None:
                    existing_room = conn.execute(
                        """
                        SELECT rooms.id, rooms.status, rooms.fb_posted, rooms.threads_posted
                        FROM rooms
                        JOIN raw_messages ON raw_messages.id = rooms.raw_message_id
                        WHERE raw_messages.message_hash = ?
                        ORDER BY rooms.id DESC
                        LIMIT 1
                        """,
                        (compute_hash(raw_text, group_name, cli_msg_id=cli_msg_id),)
                    ).fetchone()
                conn.close()
                if existing_room and (
                    existing_room["status"] == "failed"
                    or (
                        existing_room["status"] == "posted"
                        and (
                            (config.get("facebook_enabled", True) and not existing_room["fb_posted"])
                            or (config.get("threads_enabled", True) and not existing_room["threads_posted"])
                        )
                    )
                ):
                    return publish_room(
                        existing_room["id"],
                        post_fb=config.get("facebook_enabled", True),
                        post_threads=config.get("threads_enabled", True),
                    )
            return {
                "success": False,
                "message": "Tin nhắn này đã tồn tại trong hệ thống (chống trùng lặp)."
            }
        else:
            from src.database import compute_hash, get_connection
            h = compute_hash(raw_text, group_name, cli_msg_id=cli_msg_id)
            conn = get_connection()
            r = conn.execute("SELECT id FROM raw_messages WHERE message_hash = ?", (h,)).fetchone()
            conn.close()
            raw_id = r["id"] if r else None

    # 2. Bóc tách dữ liệu cục bộ
    try:
        room_info = processor.extract_room_info(raw_text)
    except Exception as e:
        return {"success": False, "message": f"Lỗi bóc tách dữ liệu: {str(e)}"}

    # 3. Tạo bài viết Facebook & Threads bằng mẫu cục bộ
    override_phone = config.get("contact_phone_override", "")
    fb_caption, threads_caption = processor.generate_social_posts(
        room_info,
        custom_phone=override_phone,
    )

    is_repost = bool(
        is_repost_hint
        or (cli_msg_id and has_previous_content_hash(group_name, raw_text, exclude_raw_id=raw_id))
    )
    listing_details = dict(room_info.get("listing_details") or {})
    title = room_info.get("title", "Phòng trọ mới")
    if is_repost:
        listing_details["is_repost"] = True
        listing_details["repost_note"] = "Đăng lại"
        if not title.startswith("[Đăng lại]"):
            title = f"[Đăng lại] {title}"

    # 4. Lưu phòng vào cơ sở dữ liệu
    room_data = {
        "title": title,
        "price": room_info.get("price", ""),
        "area": room_info.get("area", ""),
        "address": room_info.get("address", ""),
        "district": room_info.get("district", ""),
        "city": room_info.get("city", "TP. Hồ Chí Minh"),
        "amenities": room_info.get("amenities", []),
        "listing_details": listing_details,
        "contact_phone": override_phone or room_info.get("contact_phone", ""),
        "original_text": raw_text,
        "images": images or []
    }

    if not force and group_name != "Thủ công":
        details = room_data.get("listing_details") or {}
        has_listing_signal = bool(
            details.get("listing_code")
            or details.get("vacant_rooms")
            or details.get("room_type")
            or room_data.get("area")
        )
        if not room_data["address"] and not room_data["price"] and not room_data["district"] and not has_listing_signal:
            if raw_id:
                from src.database import get_connection
                conn = get_connection()
                try:
                    conn.execute(
                        "UPDATE raw_messages SET status = 'ignored', is_ignorable = 1 WHERE id = ?",
                        (raw_id,),
                    )
                    conn.commit()
                finally:
                    conn.close()
            _log_skipped_message("missing_room_info", group_name, raw_text)
            return {
                "success": False,
                "skipped": True,
                "message": "Bỏ qua vì tin nhắn không chứa thông tin phòng (thiếu địa chỉ, giá và khu vực).",
            }
    
    room_id = insert_room(
        raw_id=raw_id,
        group_name=group_name,
        room_data=room_data,
        fb_caption=fb_caption,
        threads_caption=threads_caption,
        status="approved" if auto_post else "draft",
        scan_session_id=scan_session_id,
    )

    result = {
        "success": True,
        "room_id": room_id,
        "room_info": room_info,
        "fb_caption": fb_caption,
        "threads_caption": threads_caption,
        "sheets_synced": False,
        "fb_posted": False,
        "threads_posted": False
    }

    # 5. Đẩy vào Google Sheets
    if auto_sync_sheets and (config.get("google_sheets_webhook_url") or config.get("google_sheets_spreadsheet_id")):
        saved_room = get_room_by_id(room_id)
        if saved_room:
            room_data["id"] = saved_room.get("id", room_id)
            room_data["created_at"] = saved_room.get("created_at", "")
        else:
            room_data["id"] = room_id
        room_data["group_name"] = group_name
        room_data["status"] = "Đã duyệt" if auto_post else "Chờ duyệt"
        synced, msg = sheets.sync_room(room_data)
        if synced:
            update_room(room_id, {"sheets_synced": 1})
            result["sheets_synced"] = True

    # 6. Tự động đăng nếu bật auto_post
    if auto_post:
        pub_res = publish_room(room_id, post_fb=config.get("facebook_enabled", True), post_threads=config.get("threads_enabled", True))
        result.update(pub_res)

    return result

def publish_room(room_id: int, post_fb: bool = True, post_threads: bool = True) -> Dict[str, Any]:
    """Đăng bài viết của một phòng trọ cụ thể lên Facebook và Threads."""
    config, _, sheets, social = get_services()
    room = get_room_by_id(room_id)
    if not room:
        return {"success": False, "message": f"Không tìm thấy phòng trọ ID {room_id}"}

    updates = {}
    fb_ok = bool(room.get("fb_posted"))
    fb_id = room.get("fb_post_id", "")
    fb_msg = ""
    threads_ok = bool(room.get("threads_posted"))
    threads_id = room.get("threads_post_id", "")
    threads_msg = ""

    # Đăng Facebook
    if post_fb and config.get("facebook_enabled", True) and not room.get("fb_posted"):
        fb_ok, fb_id, fb_msg = social.post_facebook(room.get("fb_caption", ""), room.get("images", []))
        if fb_ok:
            updates["fb_posted"] = 1
            updates["fb_post_id"] = fb_id

    # Đăng Threads
    if post_threads and config.get("threads_enabled", True) and not room.get("threads_posted"):
        first_img = room.get("images", [])[0] if room.get("images") else None
        threads_ok, threads_id, threads_msg = social.post_threads(room.get("threads_caption", ""), first_img)
        if threads_ok:
            updates["threads_posted"] = 1
            updates["threads_post_id"] = threads_id

    # Cập nhật trạng thái phòng
    if fb_ok or threads_ok:
        updates["status"] = "posted"
    else:
        updates["status"] = "failed"
        updates["error_message"] = f"FB: {fb_msg} | Threads: {threads_msg}"
        
    update_room(room_id, updates)
    
    return {
        "success": fb_ok or threads_ok,
        "fb_posted": fb_ok,
        "fb_post_id": fb_id,
        "fb_message": fb_msg,
        "threads_posted": threads_ok,
        "threads_post_id": threads_id,
        "threads_message": threads_msg
    }
