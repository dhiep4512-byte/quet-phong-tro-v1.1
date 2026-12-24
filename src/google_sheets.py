import base64
import json
import mimetypes
import re
import requests
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

SHEET_COLUMNS = [
    ("Trạng Thái", "sheet_status"),
    ("ID", "id"),
    ("Thời Gian", "created_at"),
    ("Nhóm Zalo", "group_name"),
    ("Mã tin", "listing_code"),
    ("Địa Chỉ", "address"),
    ("Ngõ", "alley"),
    ("Địa chỉ chữ", "address_detail"),
    ("Quận/Huyện", "district"),
    ("Loại phòng", "room_type"),
    ("Giá", "price"),
    ("Diện Tích", "area"),
    ("Phòng trống", "vacant_rooms"),
    ("Ngày vào ở", "available_date"),
    ("Hoa hồng (%)", "commission_percent"),
    ("Hợp đồng (tháng)", "lease_months"),
    ("Thang máy", "elevator"),
    ("Điện", "electric_fee"),
    ("Nước", "water"),
    ("Mạng", "internet_fee"),
    ("Dịch vụ chung", "common_service"),
    ("Phí máy giặt (đồng)", "washing_machine_fee"),
    ("Máy giặt chung/riêng", "washing_machine_type"),
    ("Phí gửi xe (đồng)", "parking_fee"),
    ("Giới hạn xe máy", "motorbike_limit"),
    ("Tiền cọc", "deposit_terms"),
    ("Số người tối đa", "max_occupants"),
    ("Thú cưng", "pets"),
    ("Xe điện", "electric_vehicles"),
    ("PCCC", "pccc"),
    ("Gần", "nearby"),
    ("Khách nước ngoài", "foreign_guests"),
]
SHEET_HEADERS = [header for header, _ in SHEET_COLUMNS]

STUDIO_SHEET_COLUMNS = [
    ("ID", "id"),
    ("Thời Gian", "created_at"),
    ("Ngõ", "alley"),
    ("Địa chỉ chữ", "address_detail"),
    ("Quận/Huyện", "district"),
    ("Loại phòng", "room_type"),
    ("Giá", "price"),
    ("Diện Tích", "area"),
    ("Thang máy", "elevator"),
    ("Điện", "electric_fee"),
    ("Nước", "water"),
    ("Mạng", "internet_fee"),
    ("Dịch vụ chung", "common_service"),
    ("Tiền cọc", "deposit_terms"),
    ("Số người tối đa", "max_occupants"),
    ("Thú cưng", "pets"),
    ("Xe điện", "electric_vehicles"),
    ("PCCC", "pccc"),
    ("Gần", "nearby"),
    ("Khách nước ngoài", "foreign_guests"),
    ("", ""),
    ("Link Ảnh Drive", "drive_link"),
]
STUDIO_SHEET_HEADERS = [header for header, _ in STUDIO_SHEET_COLUMNS]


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


def _normalize_drive_folder_id(value: str) -> str:
    """Chuẩn hóa ID thư mục Google Drive (hỗ trợ cả URL đầy đủ hoặc chuỗi có dấu '/' dư)."""
    raw = str(value or "").strip()
    if not raw:
        return ""
    match = re.search(r"/folders/([A-Za-z0-9_-]+)", raw)
    if match:
        return match.group(1)
    cleaned = raw.split("?", 1)[0].split("#", 1)[0].strip().strip("/")
    return cleaned


_FEE_FIELDS = {
    "electric_fee",
    "water_fee",
    "internet_fee",
    "common_service_fee",
    "washing_machine_fee",
    "parking_fee",
}


def _fee_to_k(value: Any) -> Any:
    if value in ("", None):
        return ""
    if isinstance(value, bool):
        return value
    try:
        num = int(Decimal(str(value).strip()))
    except (InvalidOperation, ValueError):
        return value
    if num >= 1000 and num % 100 == 0:
        if num % 1000 == 0:
            return f"{num // 1000}k"
        return f"{num / 1000:g}k"
    return num


_COMBINED_FEE_UNIT_FIELDS = {
    "water": ("water_fee", "water_unit"),
    "common_service": ("common_service_fee", "common_service_unit"),
}


def _extract_room_column_value(
    room_data: Dict[str, Any],
    field: str,
    extra_values: Optional[Dict[str, Any]] = None,
) -> Any:
    if extra_values and field in extra_values:
        return extra_values[field]
    details = room_data.get("listing_details") or {}
    if field == "sheet_status":
        return ""
    if field == "price":
        return _price_to_vnd(room_data.get(field, ""))
    if field == "area":
        return _area_to_m2(room_data.get(field, ""))
    if field == "created_at":
        raw_dt = room_data.get(field, "")
        try:
            from src.database import format_vietnam_datetime
            return format_vietnam_datetime(raw_dt) if raw_dt else ""
        except Exception:
            return raw_dt
    if field in ("id", "group_name", "address", "district"):
        return room_data.get(field, "")
    if field in _COMBINED_FEE_UNIT_FIELDS:
        fee_key, unit_key = _COMBINED_FEE_UNIT_FIELDS[field]
        fee_val = details.get(fee_key, "")
        unit_val = str(details.get(unit_key) or "").strip()
        if fee_val not in ("", None) or unit_val:
            fee_display = str(_fee_to_k(fee_val)).strip() if fee_val not in ("", None) else ""
            if fee_display and unit_val:
                return f"{fee_display}/{unit_val}"
            return fee_display or unit_val
        return details.get(field, "")
    val = details.get(field, "")
    if field in _FEE_FIELDS:
        return _fee_to_k(val)
    return val


def _build_sheet_row(
    room_data: Dict[str, Any],
    columns: Sequence[Tuple[str, str]] = SHEET_COLUMNS,
    extra_values: Optional[Dict[str, Any]] = None,
) -> list:
    return [
        _extract_room_column_value(room_data, field, extra_values=extra_values)
        for _, field in columns
    ]


def _build_studio_sheet_row(room_data: Dict[str, Any], drive_link: str = "") -> list:
    return _build_sheet_row(
        room_data,
        columns=STUDIO_SHEET_COLUMNS,
        extra_values={"drive_link": drive_link},
    )


def _collect_room_images_payload(
    room_data: Dict[str, Any],
    base_dir: Optional[Path] = None,
) -> List[Dict[str, str]]:
    """Đọc các tệp ảnh cục bộ hợp lệ của phòng để gửi lên Google Drive qua Apps Script."""
    root_dir = Path(base_dir) if base_dir else Path(__file__).resolve().parent.parent
    try:
        from src.zalo_collector import is_ignored_image_url
    except Exception:
        is_ignored_image_url = lambda _url: False  # noqa: E731

    encoded_images: List[Dict[str, str]] = []
    for img in room_data.get("images") or []:
        if not isinstance(img, dict):
            continue
        if is_ignored_image_url(img.get("url", "")):
            continue
        rel_path = img.get("path", "")
        if not rel_path:
            continue
        file_path = root_dir / rel_path
        if not file_path.is_file():
            continue
        mime_type = mimetypes.guess_type(file_path.name)[0] or "image/jpeg"
        b64_data = base64.b64encode(file_path.read_bytes()).decode("ascii")
        encoded_images.append({
            "filename": f"{len(encoded_images) + 1}_{file_path.name}",
            "mime_type": mime_type,
            "data_base64": b64_data,
        })
    return encoded_images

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
          "message": "Header mismatch"
        })).setMimeType(ContentService.MimeType.JSON);
      }
    }
    sheet.getRange(1, 1, 1, headers.length).setFontWeight("bold");

    var rowValues = data.sheet_values;
    if (!Array.isArray(rowValues) || rowValues.length !== headers.length) {
      return ContentService.createTextOutput(JSON.stringify({
        "status": "error",
        "message": "Invalid sheet_values payload"
      })).setMimeType(ContentService.MimeType.JSON);
    }
    sheet.appendRow(rowValues);

    var newRow = sheet.getLastRow();
    var rule = SpreadsheetApp.newDataValidation()
      .requireValueInList(["Chốt", "Dẫn"], true)
      .setAllowInvalid(false)
      .build();
    sheet.getRange(newRow, 1).setDataValidation(rule);

    return ContentService.createTextOutput(JSON.stringify({"status": "success"}))
      .setMimeType(ContentService.MimeType.JSON);
  } catch (err) {
    return ContentService.createTextOutput(JSON.stringify({"status": "error", "message": err.toString()}))
      .setMimeType(ContentService.MimeType.JSON);
  }
}

function onSelectionChange(e) {
  var range = e.range;
  var row = range.getRow();
  if (row <= 1) return;

  var sheet = range.getSheet();
  var sheetName = sheet.getName();
  var cache = CacheService.getUserCache();
  var prev = cache.get("prev_sel");
  var current = sheetName + ":" + row;

  if (prev === current) return;

  var cols = __SHEET_HEADERS__.length;
  if (prev) {
    var parts = prev.split(":");
    var prevSheetName = parts[0];
    var prevRow = parseInt(parts[1], 10);
    if (prevSheetName === sheetName && prevRow > 1) {
      sheet.getRange(prevRow, 1, 1, cols).setBackground(null);
    } else if (prevSheetName !== sheetName && prevRow > 1) {
      var prevSheet = e.source.getSheetByName(prevSheetName);
      if (prevSheet) prevSheet.getRange(prevRow, 1, 1, cols).setBackground(null);
    }
  }

  sheet.getRange(row, 1, 1, cols).setBackground("#d9ead3");
  cache.put("prev_sel", current, 21600);
}

function onEdit(e) {
  var range = e.range;
  var row = range.getRow();
  var col = range.getColumn();
  if (col !== 1 || row <= 1) return;

  var val = String(range.getValue()).trim().toLowerCase();
  var targetName = null;
  if (val === "chốt") targetName = "Chốt";
  else if (val === "thuê") targetName = "Thuê";
  else return;

  var sheet = range.getSheet();
  if (sheet.getName() === targetName) return;

  var ss = e.source;
  var targetSheet = ss.getSheetByName(targetName);
  var cols = __SHEET_HEADERS__.length;

  if (!targetSheet) {
    targetSheet = ss.insertSheet(targetName);
    var headers = sheet.getRange(1, 1, 1, cols).getValues()[0];
    targetSheet.appendRow(headers);
    targetSheet.getRange(1, 1, 1, cols).setFontWeight("bold");
  }

  var rowValues = sheet.getRange(row, 1, 1, cols).getValues()[0];
  targetSheet.appendRow(rowValues);
  sheet.getRange(row, 1, 1, cols).setBackground(null);
  sheet.hideRows(row);
}
""".replace("__SHEET_HEADERS__", json.dumps(SHEET_HEADERS, ensure_ascii=False))

STUDIO_APPS_SCRIPT_SAMPLE = """
// --- DÁN CODE NÀY VÀO TIỆN ÍCH MỞ RỘNG > APPS SCRIPT TRÊN GOOGLE SHEETS CỦA STUDIO ---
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
    var headers = __STUDIO_SHEET_HEADERS__;

    if (sheet.getLastRow() === 0) {
      sheet.appendRow(headers);
    } else {
      var existingHeaders = sheet.getRange(1, 1, 1, headers.length).getValues()[0];
      if (existingHeaders.join("|") !== headers.join("|")) {
        return ContentService.createTextOutput(JSON.stringify({
          "status": "error",
          "message": "Header mismatch"
        })).setMimeType(ContentService.MimeType.JSON);
      }
    }
    sheet.getRange(1, 1, 1, headers.length).setFontWeight("bold");

    var rowValues = data.sheet_values;
    if (!Array.isArray(rowValues) || rowValues.length !== headers.length) {
      return ContentService.createTextOutput(JSON.stringify({
        "status": "error",
        "message": "Invalid sheet_values payload"
      })).setMimeType(ContentService.MimeType.JSON);
    }

    var driveLink = "";
    if (Array.isArray(data.images) && data.images.length > 0) {
      var parentFolder;
      if (data.drive_folder_id) {
        parentFolder = DriveApp.getFolderById(String(data.drive_folder_id).trim());
      } else {
        var rootFolders = DriveApp.getRootFolder().getFoldersByName("AnhPhongTro_Studio");
        parentFolder = rootFolders.hasNext()
          ? rootFolders.next()
          : DriveApp.getRootFolder().createFolder("AnhPhongTro_Studio");
      }

      var folderName = "Phong_" + (data.room_id || new Date().getTime());
      if (data.district) {
        folderName += "_" + String(data.district).trim();
      }
      var roomFolder = parentFolder.createFolder(folderName);
      roomFolder.setSharing(DriveApp.Access.ANYONE_WITH_LINK, DriveApp.Permission.VIEW);

      for (var i = 0; i < data.images.length; i++) {
        var img = data.images[i];
        if (!img || !img.data_base64) continue;
        var bytes = Utilities.base64Decode(img.data_base64);
        var blob = Utilities.newBlob(
          bytes,
          img.mime_type || "image/jpeg",
          img.filename || ("anh_" + (i + 1) + ".jpg")
        );
        roomFolder.createFile(blob);
      }
      driveLink = roomFolder.getUrl();
      rowValues[headers.length - 1] = driveLink;
    }

    sheet.appendRow(rowValues);

    return ContentService.createTextOutput(JSON.stringify({
      "status": "success",
      "drive_link": driveLink
    })).setMimeType(ContentService.MimeType.JSON);
  } catch (err) {
    return ContentService.createTextOutput(JSON.stringify({"status": "error", "message": err.toString()}))
      .setMimeType(ContentService.MimeType.JSON);
  }
}

function onSelectionChange(e) {
  var range = e.range;
  var row = range.getRow();
  if (row <= 1) return;

  var sheet = range.getSheet();
  var sheetName = sheet.getName();
  var cache = CacheService.getUserCache();
  var prev = cache.get("prev_studio_sel");
  var current = sheetName + ":" + row;

  if (prev === current) return;

  var cols = __STUDIO_SHEET_HEADERS__.length;
  if (prev) {
    var parts = prev.split(":");
    var prevSheetName = parts[0];
    var prevRow = parseInt(parts[1], 10);
    if (prevSheetName === sheetName && prevRow > 1) {
      sheet.getRange(prevRow, 1, 1, cols).setBackground(null);
    } else if (prevSheetName !== sheetName && prevRow > 1) {
      var prevSheet = e.source.getSheetByName(prevSheetName);
      if (prevSheet) prevSheet.getRange(prevRow, 1, 1, cols).setBackground(null);
    }
  }

  sheet.getRange(row, 1, 1, cols).setBackground("#d9ead3");
  cache.put("prev_studio_sel", current, 21600);
}
""".replace("__STUDIO_SHEET_HEADERS__", json.dumps(STUDIO_SHEET_HEADERS, ensure_ascii=False))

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

    def _post_webhook_payload(self, payload: Dict[str, Any], timeout: int = 20) -> Tuple[bool, str, Dict[str, Any]]:
        if not self.webhook_url:
            return False, "Chưa cấu hình Google Apps Script Webhook URL trong Cài đặt.", {}

        try:
            resp = requests.post(self.webhook_url, json=payload, timeout=timeout)
            if resp.status_code != 200:
                return False, f"Lỗi Webhook ({resp.status_code}): {resp.text}", {}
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
                ), response_data
            return True, "Đã đẩy thành công lên Google Sheets qua Webhook", response_data if isinstance(response_data, dict) else {}
        except Exception as e:
            return False, f"Lỗi kết nối Webhook Google Sheets: {str(e)}", {}

    def _sync_via_webhook(self, room_data: Dict[str, Any]) -> Tuple[bool, str]:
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
        ok, msg, _ = self._post_webhook_payload(payload, timeout=20)
        return ok, msg

    def _append_gspread_row(self, headers: List[str], row: list) -> Tuple[bool, str]:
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

            existing_headers = worksheet.row_values(1)
            if not existing_headers:
                worksheet.append_row(headers)
            elif existing_headers != headers:
                return False, (
                    f"Tiêu đề Google Sheets không khớp với {len(headers)} cột yêu cầu. "
                    "Hãy cập nhật hàng đầu tiên trước khi đồng bộ."
                )
            worksheet.append_row(row)
            return True, "Đã lưu vào Google Sheets bằng Service Account"
        except Exception as e:
            return False, f"Lỗi gspread: {str(e)}"

    def _sync_via_gspread(self, room_data: Dict[str, Any]) -> Tuple[bool, str]:
        return self._append_gspread_row(SHEET_HEADERS, _build_sheet_row(room_data))


class StudioGoogleSheetsSync(GoogleSheetsSync):
    """Đẩy thông tin phòng từ Studio Biên Tập lên Google Sheets riêng kèm ảnh lên Google Drive."""

    def __init__(
        self,
        mode: str = "webhook",
        webhook_url: str = "",
        creds_path: str = "",
        spreadsheet_id: str = "",
        webhook_token: str = "",
        drive_folder_id: str = "",
        base_dir: Optional[Path] = None,
    ):
        super().__init__(
            mode=mode,
            webhook_url=webhook_url,
            creds_path=creds_path,
            spreadsheet_id=spreadsheet_id,
            webhook_token=webhook_token,
        )
        self.drive_folder_id = _normalize_drive_folder_id(drive_folder_id)
        self.base_dir = Path(base_dir) if base_dir else Path(__file__).resolve().parent.parent

    def sync_room(self, room_data: Dict[str, Any]) -> Tuple[bool, str]:
        ok, msg, _ = self.sync_studio_room(room_data)
        return ok, msg

    def sync_studio_room(self, room_data: Dict[str, Any]) -> Tuple[bool, str, str]:
        """Đẩy dữ liệu phòng Studio lên Google Sheets riêng và tải ảnh lên Google Drive."""
        if self.mode == "webhook":
            if not self.webhook_url:
                return False, "Chưa cấu hình Studio Apps Script Webhook URL trong Cài đặt.", ""
            images_payload = _collect_room_images_payload(room_data, base_dir=self.base_dir)
            payload = {
                "room_id": room_data.get("id", ""),
                "title": room_data.get("title", ""),
                "district": room_data.get("district", ""),
                "drive_folder_id": self.drive_folder_id,
                "images": images_payload,
                "sheet_values": _build_studio_sheet_row(room_data),
                "webhook_token": self.webhook_token,
            }
            timeout = 60 if images_payload else 20
            ok, msg, response_data = self._post_webhook_payload(payload, timeout=timeout)
            drive_link = str(response_data.get("drive_link", "") or "").strip() if ok else ""
            if ok and drive_link:
                msg = f"Đã đẩy lên Google Sheets Studio & tải {len(images_payload)} ảnh lên Google Drive!"
            elif ok:
                msg = "Đã đẩy thành công lên Google Sheets Studio!"
            return ok, msg, drive_link

        if self.mode == "service_account":
            ok, msg = self._append_gspread_row(
                STUDIO_SHEET_HEADERS,
                _build_studio_sheet_row(room_data),
            )
            return ok, msg, ""

        return False, f"Chế độ Google Sheets không hợp lệ: {self.mode}", ""
