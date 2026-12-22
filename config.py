import json
import os
from pathlib import Path

CONFIG_DIR = Path(__file__).resolve().parent / "data"
CONFIG_FILE = CONFIG_DIR / "config.json"

DEFAULT_CONFIG = {
    # Google Sheets (Dữ Liệu Phòng Trọ)
    "google_sheets_mode": "webhook", # "webhook" or "service_account"
    "google_sheets_webhook_url": "",
    "google_sheets_webhook_token": "",
    "google_sheets_spreadsheet_id": "",
    "google_sheets_sheet_name": "DanhSachPhongTro",

    # Google Sheets & Drive (Studio Biên Tập & Duyệt Bài Đăng)
    "studio_google_sheets_webhook_url": "",
    "studio_google_sheets_webhook_token": "",
    "studio_google_sheets_spreadsheet_id": "",
    "studio_google_drive_folder_id": "",
    
    # Facebook Page API
    "facebook_enabled": True,
    "facebook_page_id": "",
    "facebook_access_token": "",
    
    # Threads API
    "threads_enabled": True,
    "threads_user_id": "",
    "threads_access_token": "",
    
    # Zalo Configuration
    "zalo_headless": False,
    "zalo_target_groups": [
        "Phòng trọ TP.HCM",
        "Tìm phòng trọ Quận 10, Quận 3",
        "Phòng trọ Bình Thạnh giá rẻ"
    ],
    "zalo_preceding_image_groups": [],
    "zalo_hd_images": True,
    "max_images_per_room": 12,
    "scrape_interval_minutes": 15,
    "auto_publish": False, # If False, requires human approval in Dashboard
    "contact_phone_override": "" # SĐT của bạn nếu muốn thay thế SĐT gốc của bài
}

def load_config() -> dict:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    if not CONFIG_FILE.exists():
        save_config(DEFAULT_CONFIG)
        return DEFAULT_CONFIG.copy()
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            # Merge with default in case new fields were added
            merged = DEFAULT_CONFIG.copy()
            merged.update(data)
            return merged
    except Exception as e:
        print(f"Lỗi đọc config.json: {e}")
        return DEFAULT_CONFIG.copy()

def save_config(config_data: dict) -> bool:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(config_data, f, ensure_ascii=False, indent=2)
        return True
    except Exception as e:
        print(f"Lỗi ghi config.json: {e}")
        return False
