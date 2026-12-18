import base64
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.google_sheets import (
    GoogleSheetsSync,
    SHEET_HEADERS,
    STUDIO_APPS_SCRIPT_SAMPLE,
    STUDIO_SHEET_HEADERS,
    StudioGoogleSheetsSync,
    _normalize_drive_folder_id,
)


class GoogleSheetsWebhookTests(unittest.TestCase):
    def setUp(self):
        self.sync = GoogleSheetsSync(
            mode="webhook",
            webhook_url="https://example.test/exec",
            webhook_token="test-secret",
        )

    @patch("src.google_sheets.requests.post")
    def test_http_200_with_script_error_is_not_marked_synced(self, post):
        response = MagicMock()
        response.status_code = 200
        response.json.return_value = {
            "status": "error",
            "message": "Sheet is unavailable",
        }
        post.return_value = response

        success, message = self.sync.sync_room({"title": "Room"})

        self.assertFalse(success)
        self.assertIn("Sheet is unavailable", message)

    @patch("src.google_sheets.requests.post")
    def test_http_200_success_is_marked_synced(self, post):
        response = MagicMock()
        response.status_code = 200
        response.json.return_value = {"status": "success"}
        post.return_value = response

        success, _ = self.sync.sync_room({"title": "Room"})

        self.assertTrue(success)
        self.assertEqual(post.call_args.kwargs["json"]["webhook_token"], "test-secret")

    @patch("src.google_sheets.requests.post")
    def test_webhook_includes_extended_listing_details(self, post):
        response = MagicMock()
        response.status_code = 200
        response.json.return_value = {"status": "success"}
        post.return_value = response
        details = {"listing_code": "ST145", "fix_price": 3500000, "room_type": "1N1K"}

        success, _ = self.sync.sync_room({
            "price": "3.7 triệu/tháng",
            "area": "30m2",
            "listing_details": details,
        })

        self.assertTrue(success)
        self.assertEqual(
            post.call_args.kwargs["json"]["listing_details"],
            details,
        )
        self.assertEqual(
            post.call_args.kwargs["json"]["sheet_values"][:14],
            ["", "", "", "", "ST145", "", "", "", "", "1N1K", 3700000, 30, "", ""],
        )

    def test_service_account_writes_values_in_csv_column_order(self):
        worksheet = MagicMock()
        worksheet.row_values.return_value = SHEET_HEADERS
        spreadsheet = MagicMock()
        spreadsheet.get_worksheet.return_value = worksheet
        gspread = MagicMock()
        gspread.service_account.return_value.open_by_key.return_value = spreadsheet
        details = {"listing_code": "ST145", "fix_price": 3500000}
        sync = GoogleSheetsSync(
            mode="service_account",
            creds_path="service-account.json",
            spreadsheet_id="sheet-id",
        )
        room_data = {
            "price": "5.6 triệu/tháng",
            "area": "35m2",
            "listing_details": {
                "listing_code": "Q106",
                "address_number": "Ngách 8 Ngõ 236",
                "alley": "236",
                "address_detail": "Khương Đình - Hạ Đình - Thanh Xuân",
                "lease_months": 12,
                "room_type": "1N1K",
                "vacant_rooms": "P201",
                "elevator": "Có",
                "electric_fee": 3900,
                "water_fee": 35000,
                "water_unit": "số/khối",
                "internet_fee": 100000,
                "common_service_fee": 150000,
                "common_service_unit": "người",
                "washing_machine_type": "riêng",
                "deposit_terms": "1 cọc 1",
                "max_occupants": "Không giới hạn",
                "pets": "Có",
                "nearby": "Trường Đại học",
                "foreign_guests": "Có",
            },
        }

        with patch.dict(sys.modules, {"gspread": gspread}):
            success, _ = sync.sync_room(room_data)

        self.assertEqual(len(SHEET_HEADERS), 32)
        worksheet.append_row.assert_called_once_with([
            "",
            "",
            "",
            "",
            "Q106",
            "",
            "236",
            "Khương Đình - Hạ Đình - Thanh Xuân",
            "",
            "1N1K",
            5600000,
            35,
            "P201",
            "",
            "",
            12,
            "Có",
            3900,
            35000,
            "số/khối",
            100000,
            150000,
            "người",
            "",
            "riêng",
            "",
            "1 cọc 1",
            "Không giới hạn",
            "Có",
            "",
            "Trường Đại học",
            "Có",
        ])
        self.assertTrue(success)

    def test_service_account_creates_csv_headers_for_empty_sheet(self):
        worksheet = MagicMock()
        worksheet.row_values.return_value = []
        spreadsheet = MagicMock()
        spreadsheet.get_worksheet.return_value = worksheet
        gspread = MagicMock()
        gspread.service_account.return_value.open_by_key.return_value = spreadsheet
        sync = GoogleSheetsSync(
            mode="service_account",
            creds_path="service-account.json",
            spreadsheet_id="sheet-id",
        )

        with patch.dict(sys.modules, {"gspread": gspread}):
            success, _ = sync.sync_room({})

        self.assertTrue(success)
        self.assertEqual(
            [call.args[0] for call in worksheet.append_row.call_args_list],
            [SHEET_HEADERS, [""] * 32],
        )

    def test_service_account_rejects_mismatched_existing_headers(self):
        worksheet = MagicMock()
        worksheet.row_values.return_value = ["Old column"]
        spreadsheet = MagicMock()
        spreadsheet.get_worksheet.return_value = worksheet
        gspread = MagicMock()
        gspread.service_account.return_value.open_by_key.return_value = spreadsheet
        sync = GoogleSheetsSync(
            mode="service_account",
            creds_path="service-account.json",
            spreadsheet_id="sheet-id",
        )

        with patch.dict(sys.modules, {"gspread": gspread}):
            success, message = sync.sync_room({})

        self.assertFalse(success)
        self.assertIn("32 cột", message)
        worksheet.append_row.assert_not_called()


class StudioGoogleSheetsTests(unittest.TestCase):
    def test_studio_headers_match_requested_columns_plus_drive_link(self):
        self.assertEqual(
            STUDIO_SHEET_HEADERS,
            [
                "ID",
                "Thời Gian",
                "Ngõ",
                "Địa chỉ chữ",
                "Quận/Huyện",
                "Loại phòng",
                "Giá",
                "Diện Tích",
                "Thang máy",
                "Điện (đồng)",
                "Nước (đồng)",
                "Đơn vị nước",
                "Mạng (đồng)",
                "Dịch vụ chung (đồng)",
                "Đơn vị dịch vụ chung",
                "Tiền cọc",
                "Số người tối đa",
                "Thú cưng",
                "Xe điện",
                "Gần",
                "Khách nước ngoài",
                "",
                "Link Ảnh Drive",
            ],
        )
        self.assertIn("DriveApp", STUDIO_APPS_SCRIPT_SAMPLE)

    @patch("src.google_sheets.requests.post")
    def test_studio_webhook_uploads_valid_images_and_returns_drive_link(self, post):
        response = MagicMock()
        response.status_code = 200
        response.json.return_value = {
            "status": "success",
            "drive_link": "https://drive.google.com/drive/folders/abc123",
        }
        post.return_value = response

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            img_dir = tmp_path / "data" / "zalo_images"
            img_dir.mkdir(parents=True)
            valid_img = img_dir / "room1.jpg"
            valid_img.write_bytes(b"fake-jpeg-bytes")

            sync = StudioGoogleSheetsSync(
                mode="webhook",
                webhook_url="https://example.test/studio-exec",
                webhook_token="studio-secret",
                drive_folder_id="folder-root-1",
                base_dir=tmp_path,
            )

            room_data = {
                "id": 42,
                "created_at": "2026-12-17 08:00:00",
                "district": "Thanh Xuân",
                "price": "4.5 triệu/tháng",
                "area": "30m2",
                "images": [
                    {"path": "data/zalo_images/room1.jpg", "url": "https://cdn.example/room1.jpg"},
                    {"path": "data/zalo_images/missing.jpg", "url": "https://cdn.example/missing.jpg"},
                ],
                "listing_details": {
                    "alley": "236",
                    "address_detail": "Khương Đình",
                    "room_type": "1N1K",
                    "elevator": "Có",
                    "electric_fee": 3800,
                    "water_fee": 30000,
                    "water_unit": "khối",
                    "internet_fee": 100000,
                    "common_service_fee": 150000,
                    "common_service_unit": "người",
                    "deposit_terms": "1 cọc 1",
                    "max_occupants": "2",
                    "pets": "Không",
                    "electric_vehicles": "Có",
                    "nearby": "ĐH Khoa học Tự nhiên",
                    "foreign_guests": "Có",
                },
            }

            success, message, drive_link = sync.sync_studio_room(room_data)

        self.assertTrue(success)
        self.assertEqual(drive_link, "https://drive.google.com/drive/folders/abc123")
        self.assertIn("Google Drive", message)
        sent_payload = post.call_args.kwargs["json"]
        self.assertEqual(sent_payload["webhook_token"], "studio-secret")
        self.assertEqual(sent_payload["drive_folder_id"], "folder-root-1")
        self.assertEqual(len(sent_payload["images"]), 1)
        self.assertEqual(sent_payload["images"][0]["filename"], "1_room1.jpg")
        self.assertEqual(
            base64.b64decode(sent_payload["images"][0]["data_base64"]),
            b"fake-jpeg-bytes",
        )
        self.assertEqual(
            sent_payload["sheet_values"],
            [
                42,
                "2026-12-17 15:00:00",
                "236",
                "Khương Đình",
                "Thanh Xuân",
                "1N1K",
                4500000,
                30,
                "Có",
                3800,
                30000,
                "khối",
                100000,
                150000,
                "người",
                "1 cọc 1",
                "2",
                "Không",
                "Có",
                "ĐH Khoa học Tự nhiên",
                "Có",
                "",
                "",
            ],
        )

    def test_normalize_drive_folder_id_handles_slashes_and_urls(self):
        self.assertEqual(
            _normalize_drive_folder_id("/1C5TIY843PZNYq_wtl4gb5oup5qCxUJnO"),
            "1C5TIY843PZNYq_wtl4gb5oup5qCxUJnO",
        )
        self.assertEqual(
            _normalize_drive_folder_id("https://drive.google.com/drive/folders/1C5TIY843PZNYq_wtl4gb5oup5qCxUJnO?usp=sharing"),
            "1C5TIY843PZNYq_wtl4gb5oup5qCxUJnO",
        )
        self.assertEqual(_normalize_drive_folder_id("  "), "")

    def test_studio_service_account_writes_studio_headers(self):
        worksheet = MagicMock()
        worksheet.row_values.return_value = []
        spreadsheet = MagicMock()
        spreadsheet.get_worksheet.return_value = worksheet
        gspread = MagicMock()
        gspread.service_account.return_value.open_by_key.return_value = spreadsheet
        sync = StudioGoogleSheetsSync(
            mode="service_account",
            creds_path="service-account.json",
            spreadsheet_id="studio-sheet-id",
        )

        with patch.dict(sys.modules, {"gspread": gspread}):
            success, _, drive_link = sync.sync_studio_room({"id": 7, "district": "Cầu Giấy"})

        self.assertTrue(success)
        self.assertEqual(drive_link, "")
        self.assertEqual(
            worksheet.append_row.call_args_list[0].args[0],
            STUDIO_SHEET_HEADERS,
        )
        self.assertEqual(
            worksheet.append_row.call_args_list[1].args[0],
            [7, "", "", "", "Cầu Giấy"] + [""] * 18,
        )


if __name__ == "__main__":
    unittest.main()
