import time
from datetime import datetime
import schedule
from config import load_config
from src.database import (
    save_pending_room_images,
    get_last_scan_time,
    set_last_scan_time,
    VIETNAM_TIMEZONE,
)
from src.zalo_collector import ZaloCollector
from src.workflow import process_single_message

def job():
    config = load_config()
    groups = config.get("zalo_target_groups", [])
    if not groups:
        print("[Scheduler] Không có nhóm Zalo nào được cấu hình.")
        return
        
    print(f"\n[Scheduler] Bắt đầu chu kỳ quét Zalo: {len(groups)} nhóm...")
    try:
        scan_started_at = datetime.now(VIETNAM_TIMEZONE)
        collector = ZaloCollector(headless=config.get("zalo_headless", True))
        stats = {
            "scanned": 0,
            "seen": set(),
            "outcomes": {},
            "pending_image_groups": 0,
        }

        def process_scanned_message(message):
            res = process_single_message(
                raw_text=message["raw_text"],
                group_name=message["group_name"],
                sender=message.get("sender", "Zalo"),
                images=message.get("images", []),
                auto_sync_sheets=True,
                auto_post=config.get("auto_publish", False),
                cli_msg_id=message.get("cli_msg_id", ""),
                is_repost=bool(message.get("_is_repost", False)),
            )
            message_key = (message["group_name"], message["raw_text"])
            is_duplicate = "đã tồn tại" in res.get("message", "").casefold()
            previous_outcome = stats["outcomes"].get(message_key)
            posting_complete = not config.get("auto_publish", False) or (
                (
                    not config.get("facebook_enabled", True)
                    or res.get("fb_posted", False)
                )
                and (
                    not config.get("threads_enabled", True)
                    or res.get("threads_posted", False)
                )
            )
            is_skipped = res.get("skipped", False)
            succeeded = (
                res.get("success", False) and posting_complete
            ) or (
                is_duplicate and previous_outcome is not False
            )
            if message_key not in stats["seen"]:
                stats["seen"].add(message_key)
                stats["scanned"] += 1
            stats["outcomes"][message_key] = succeeded
            stats["success"] = sum(stats["outcomes"].values())
            stats["failed"] = stats["scanned"] - stats["success"]
            if is_skipped:
                message.pop("processing_error", None)
            elif not succeeded:
                details = [
                    res.get("message", ""),
                    res.get("fb_message", ""),
                    res.get("threads_message", ""),
                ]
                print(
                    "[Scheduler] Tin chưa xử lý được: "
                    + (" | ".join(detail for detail in details if detail) or "Không rõ nguyên nhân")
                )
            return succeeded or is_skipped

        def save_unmatched_images(message):
            pending_id = save_pending_room_images(
                message["group_name"],
                message.get("raw_text", ""),
                message.get("images", []),
            )
            if pending_id is not None:
                stats["pending_image_groups"] += 1

        messages = collector.scan_group_messages(
            groups,
            max_messages_per_group=10,
            on_message=process_scanned_message,
            on_unmatched_images=save_unmatched_images,
        )
        failed_groups = {
            m.get("group_name")
            for m in messages
            if m.get("processing_error") or m.get("retry_error")
        }
        for g in groups:
            if g not in failed_groups:
                set_last_scan_time(g, scan_started_at)
        if not failed_groups:
            group_times = [t for g in groups if (t := get_last_scan_time(g)) is not None]
            set_last_scan_time(
                "__global__",
                min(group_times) if group_times else scan_started_at,
            )
        for message in messages:
            for image_error in message.get("image_errors", []):
                print(
                    f"[Scheduler] Ảnh trong nhóm {message['group_name']} vẫn lỗi "
                    f"sau khi quét lại: {image_error}"
                )
            final_error = message.get("processing_error") or message.get("retry_error")
            if final_error:
                print(
                    f"[Scheduler] Tin trong nhóm {message['group_name']} vẫn lỗi "
                    f"sau khi quét lại: {final_error}"
                )
        print(
            f"[Scheduler] Hoàn tất: đã lưu {stats['scanned']} tin, "
            f"xử lý thành công {stats['success']}, chưa xử lý {stats['failed']}; "
            f"{stats['pending_image_groups']} nhóm ảnh đang chờ ghép."
        )
    except Exception as e:
        print(f"[Scheduler] Lỗi trong chu kỳ quét: {e}")

def start_scheduler():
    config = load_config()
    interval = config.get("scrape_interval_minutes", 15)
    print(f"==================================================")
    print(f"🚀 AUTO PHÒNG TRỌ SCHEDULER ĐANG CHẠY")
    print(f"⏱️ Định kỳ quét: Mỗi {interval} phút")
    print(f"==================================================")
    
    # Chạy lần đầu tiên ngay lập tức
    job()
    
    # Lên lịch định kỳ
    schedule.every(interval).minutes.do(job)
    
    while True:
        schedule.run_pending()
        time.sleep(1)

if __name__ == "__main__":
    start_scheduler()
