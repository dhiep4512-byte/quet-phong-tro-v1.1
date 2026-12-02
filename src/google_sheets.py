import json
import re
import requests
from decimal import Decimal, InvalidOperation
from typing import Dict, Any, Tuple

SHEET_COLUMNS = [
    ("ma", "listing_code"),
    ("dia_chi_so", "address_number"),
    ("ngo", "alley"),
    ("dia_chi_chu", "address_detail"),
    ("gia_thue", "price"),
    ("gia_fix", "fix_price"),
    ("hoa_hong_%", "commission_percent"),
    ("hd_thang", "lease_months"),
    ("loai_phong", "room_type"),
    ("dien_tich_m2", "area"),
    ("phong_trong", "vacant_rooms"),
    ("ngay_vao", "available_date"),
    ("thang_may", "elevator"),
    ("dien_vnd_so", "electric_fee"),
    ("nuoc_vnd", "water_fee"),
    ("nuoc_don_vi", "water_unit"),
    ("mang_vnd", "internet_fee"),
    ("dv_chung_vnd", "common_service_fee"),
    ("dv_chung_don_vi", "common_service_unit"),
    ("may_giat_vnd", "washing_machine_fee"),
    ("may_giat_loai", "washing_machine_type"),
    ("phi_gui_xe_vnd", "parking_fee"),
    ("coc", "deposit_terms"),
    ("toi_da_nguoi", "max_occupants"),
    ("pet", "pets"),
    ("xe_dien", "electric_vehicles"),
    ("gan", "nearby"),
    ("khach_nuoc_ngoai", "foreign_guests"),
]
SHEET_HEADERS = [header for header, _ in SHEET_COLUMNS]


def _price_to_vnd(value: Any) -> Any:
    if value in ("", None):
        return ""
    text = str(value).strip().casefold().replace("đ", "d").replace(" ", "")
    shorthand = re.fullmatch(
        r"(\d+(?:[.,]\d+)?)(triệu|tr|m|nghìn|nghin|ngàn|ngan|k)(\d{1,3})?"
        r"(?:/tháng|/thang)?",
        text,
    )
    if shorthand:
        amount = Decimal(shorthand.group(1).replace(",", "."))
        unit = shorthand.group(2)
        suffix = shorthand.group(3)
        if suffix and unit in {"triệu", "tr", "m"}:
            amount += Decimal(suffix) / Decimal(10 ** len(suffix))
        multiplier = (
            Decimal(1_000_000)
            if unit in {"triệu", "tr", "m"}
            else Decimal(1_000)
        )
        return int(amount * multiplier)

    plain = re.fullmatch(r"[\d.,]+(?:d|vnd)?(?:/tháng|/thang)?", text)
    if not plain:
        return value
    numeric = re.sub(r"(?:d|vnd)(?:/tháng|/thang)?$", "", text)
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", numeric):
        numeric = re.sub(r"[.,]", "", numeric)
    else:
        numeric = numeric.replace(",", ".")
    try:
        return int(Decimal(numeric))
    except (InvalidOperation, ValueError):
        return value


def _area_to_m2(value: Any) -> Any:
    if value in ("", None):
        return ""
    match = re.fullmatch(r"\s*(\d+(?:[.,]\d+)?)\s*m(?:2|²)?\s*", str(value), re.IGNORECASE)
    if not match:
        return value
    amount = Decimal(match.group(1).replace(",", "."))
    return int(amount) if amount == amount.to_integral_value() else float(amount)


def _build_sheet_row(room_data: Dict[str, Any]) -> list:
    details = room_data.get("listing_details") or {}
    row = []
    for _, field in SHEET_COLUMNS:
        if field == "price":
            value = _price_to_vnd(room_data.get(field, ""))
        elif field == "area":
            value = _area_to_m2(room_data.get(field, ""))
        else:
            value = details.get(field, "")
        row.append(value)
    return row

APPS_SCRIPT_SAMPLE = """
// --- DÁN CODE NÀY VÀO TIỆN ÍCH MỞ RỘNG > APPS SCRIPT TRÊN GOOGLE SHEETS ---
function doPost(e) {
  try {
    var data = JSON.parse(e.postData.contents);
    var expectedToken = "REPLACE_WITH_A_LONG_RANDOM_TOKEN";
    if (!expectedToken || expectedToken === "REPLACE_WITH_A_LONG_RANDOM_TOKEN" ||
        data.webhook_token !== expectedToken) {
      return ContentService.createTextOutput(JSON.stringify({"status": "error", "message": "Unauthorized"}))
        .setMimeType(ContentService.MimeType.JSON);
    }

    var sheet = SpreadsheetApp.getActiveSpreadsheet().getActiveSheet();
    var headers = __SHEET_HEADERS__;

    if (sheet.getLastRow() === 0) {
      sheet.appendRow(headers);
    } else {
      var existingHeaders = sheet.getRange(1, 1, 1, headers.length).getValues()[0];
      if (existingHeaders.join("|") !== headers.join("|")) {
        return ContentService.createTextOutput(JSON.stringify({
          "status": "error",
          "message": "Google Sheet headers do not match the required 28-column schema."
        })).setMimeType(ContentService.MimeType.JSON);
      }
    }
    sheet.getRange(1, 1, 1, headers.length).setFontWeight("bold").setBackground("#e6f2ff");

    if (!Array.isArray(data.sheet_values) || data.sheet_values.length !== headers.length) {
      return ContentService.createTextOutput(JSON.stringify({
        "status": "error",
        "message": "Expected exactly 28 sheet values."
      })).setMimeType(ContentService.MimeType.JSON);
    }
    sheet.appendRow(data.sheet_values);
    
    return ContentService.createTextOutput(JSON.stringify({"status": "success"}))
      .setMimeType(ContentService.MimeType.JSON);
  } catch(err) {
    return ContentService.createTextOutput(JSON.stringify({"status": "error", "message": err.toString()}))
      .setMimeType(ContentService.MimeType.JSON);
  }
}
""".replace("__SHEET_HEADERS__", json.dumps(SHEET_HEADERS, ensure_ascii=False))

class GoogleSheetsSync:
    def __init__(self, mode: str = "webhook", webhook_url: str = "", creds_path: str = "", spreadsheet_id: str = "", webhook_token: str = ""):
        self.mode = mode
        self.webhook_url = webhook_url.strip() if webhook_url else ""
        self.webhook_token = webhook_token.strip() if webhook_token else ""
        self.creds_path = creds_path.strip() if creds_path else ""
        self.spreadsheet_id = spreadsheet_id.strip() if spreadsheet_id else ""

    def sync_room(self, room_data: Dict[str, Any]) -> Tuple[bool, str]:
        """Đẩy thông tin phòng trọ lên Google Sheets."""
        if self.mode == "webhook":
            return self._sync_via_webhook(room_data)
        elif self.mode == "service_account":
            return self._sync_via_gspread(room_data)
        else:
            return False, f"Chế độ Google Sheets không hợp lệ: {self.mode}"

    def _sync_via_webhook(self, room_data: Dict[str, Any]) -> Tuple[bool, str]:
        if not self.webhook_url:
            return False, "Chưa cấu hình Google Apps Script Webhook URL trong Cài đặt."

        payload = {
            "group_name": room_data.get("group_name", ""),
            "title": room_data.get("title", ""),
            "price": room_data.get("price", ""),
            "area": room_data.get("area", ""),
            "address": room_data.get("address", ""),
            "district": room_data.get("district", ""),
            "amenities": room_data.get("amenities", []),
            "contact_phone": room_data.get("contact_phone", ""),
            "status": room_data.get("status", "Chưa đăng"),
            "original_text": room_data.get("original_text", ""),
            "listing_details": room_data.get("listing_details", {}),
            "sheet_values": _build_sheet_row(room_data),
            "webhook_token": self.webhook_token
        }

        try:
            resp = requests.post(self.webhook_url, json=payload, timeout=20)
            if resp.status_code != 200:
                return False, f"Lỗi Webhook ({resp.status_code}): {resp.text}"
            try:
                response_data = resp.json()
            except ValueError:
                response_data = {}
            if (
                isinstance(response_data, dict)
                and response_data.get("status") == "error"
            ):
                return False, (
                    "Apps Script báo lỗi: "
                    f"{response_data.get('message', 'Không rõ nguyên nhân')}"
                )
            return True, "Đã đẩy thành công lên Google Sheets qua Webhook"
        except Exception as e:
            return False, f"Lỗi kết nối Webhook Google Sheets: {str(e)}"

    def _sync_via_gspread(self, room_data: Dict[str, Any]) -> Tuple[bool, str]:
        try:
            import gspread
        except ImportError:
            return False, "Thư viện 'gspread' chưa được cài đặt. Vui lòng cài đặt hoặc dùng chế độ Webhook."

        if not self.creds_path or not self.spreadsheet_id:
            return False, "Thiếu file Service Account JSON hoặc Spreadsheet ID."

        try:
            gc = gspread.service_account(filename=self.creds_path)
            sh = gc.open_by_key(self.spreadsheet_id)
            worksheet = sh.get_worksheet(0)
            
            row = _build_sheet_row(room_data)
            existing_headers = worksheet.row_values(1)
            if not existing_headers:
                worksheet.append_row(SHEET_HEADERS)
            elif existing_headers != SHEET_HEADERS:
                return False, (
                    "Tiêu đề Google Sheets không khớp với 28 cột yêu cầu. "
                    "Hãy cập nhật hàng đầu tiên trước khi đồng bộ."
                )
            worksheet.append_row(row)
            return True, "Đã lưu vào Google Sheets bằng Service Account"
        except Exception as e:
            return False, f"Lỗi gspread: {str(e)}"
