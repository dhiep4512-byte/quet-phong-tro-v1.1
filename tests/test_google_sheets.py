import sys
import unittest
from unittest.mock import MagicMock, patch

from src.google_sheets import (
    GoogleSheetsSync,
    SHEET_HEADERS,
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
            post.call_args.kwargs["json"]["sheet_values"],
            [ "ST145", "", "", "", 3700000, 3500000, "", "", "1N1K", 30,
              "", "", "", "", "", "", "", "", "", "", "", "", "", "", "",
              "", "", "" ],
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

        self.assertEqual(len(SHEET_HEADERS), 28)
        worksheet.append_row.assert_called_once_with([
            "Q106",
            "Ngách 8 Ngõ 236",
            "236",
            "Khương Đình - Hạ Đình - Thanh Xuân",
            5600000,
            "",
            "",
            12,
            "1N1K",
            35,
            "P201",
            "",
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
            [SHEET_HEADERS, [""] * 28],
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
        self.assertIn("28 cột", message)
        worksheet.append_row.assert_not_called()


if __name__ == "__main__":
    unittest.main()
