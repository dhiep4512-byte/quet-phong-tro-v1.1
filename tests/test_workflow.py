import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from src import database, workflow


class ProcessSingleMessageTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_db_path = database.DB_PATH
        self.original_log_dir = workflow.LOG_DIR
        database.DB_PATH = Path(self.temp_dir.name) / "test.db"
        workflow.LOG_DIR = Path(self.temp_dir.name) / "logs"
        database.init_db()

    def tearDown(self):
        database.DB_PATH = self.original_db_path
        workflow.LOG_DIR = self.original_log_dir
        self.temp_dir.cleanup()

    def test_ignores_recalled_messages_without_storing_or_parsing_them(self):
        with patch.object(workflow, "get_services") as get_services:
            result = workflow.process_single_message(
                "Tin nhắn đã được thu hồi",
                group_name="Nhóm phòng cho thuê",
            )

        self.assertFalse(result["success"])
        self.assertTrue(result["skipped"])
        get_services.assert_not_called()
        conn = database.get_connection()
        try:
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM raw_messages").fetchone()[0],
                0,
            )
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM rooms").fetchone()[0],
                0,
            )
        finally:
            conn.close()

    def test_message_is_saved_even_when_ai_classifies_it_as_non_rental(self):
        image_record = {
            "url": "https://zalo.example/room.jpg",
            "path": "",
        }
        ai = MagicMock()
        ai.extract_room_info.return_value = {
            "is_rental_listing": False,
            "title": "Phòng cho thuê",
            "price": "3 triệu/tháng",
            "listing_details": {"listing_code": "ST145"},
        }
        ai.generate_social_posts.return_value = ("Bài Facebook", "Bài Threads")
        services = ({}, ai, MagicMock(), MagicMock())

        with patch.object(workflow, "get_services", return_value=services):
            result = workflow.process_single_message(
                "Tin nhắn kiểm tra trong nhóm phòng trọ",
                group_name="Nhóm phòng cho thuê",
                images=[image_record],
            )
            duplicate_result = workflow.process_single_message(
                "Tin nhắn kiểm tra trong nhóm phòng trọ",
                group_name="Nhóm phòng cho thuê",
                images=[{**image_record, "path": "data/zalo_images/room.jpg"}],
            )

        self.assertTrue(result["success"])
        self.assertEqual(result["room_info"]["title"], "Phòng cho thuê")
        self.assertEqual(result["fb_caption"], "")
        self.assertEqual(result["threads_caption"], "")
        ai.generate_social_posts.assert_not_called()
        self.assertFalse(duplicate_result["success"])
        self.assertIn("đã tồn tại", duplicate_result["message"])
        self.assertEqual(ai.extract_room_info.call_count, 1)

        conn = database.get_connection()
        try:
            raw_row = conn.execute("SELECT status FROM raw_messages").fetchone()
            raw_images_row = conn.execute("SELECT images_json FROM raw_messages").fetchone()
            room_row = conn.execute(
                "SELECT title, images_json, listing_details_json FROM rooms"
            ).fetchone()
        finally:
            conn.close()
        self.assertEqual(raw_row["status"], "processed")
        expected_image = {**image_record, "path": "data/zalo_images/room.jpg"}
        self.assertEqual(json.loads(raw_images_row["images_json"]), [expected_image])
        self.assertEqual(room_row["title"], "Phòng cho thuê")
        self.assertEqual(json.loads(room_row["images_json"]), [expected_image])
        self.assertEqual(
            json.loads(room_row["listing_details_json"]),
            {"listing_code": "ST145"},
        )

    def test_skips_message_with_no_room_information(self):
        ai = MagicMock()
        ai.extract_room_info.return_value = {
            "title": "Phòng trọ cho thuê tại khu vực chưa rõ - giá liên hệ",
            "price": "",
            "area": "",
            "address": "",
            "district": "",
            "city": "",
        }
        ai.generate_social_posts.return_value = ("", "")
        services = ({}, ai, MagicMock(), MagicMock())

        with patch.object(workflow, "get_services", return_value=services):
            result = workflow.process_single_message(
                "Chào mọi người cuối tuần vui vẻ nhé cả nhà",
                group_name="Nhóm phòng cho thuê",
            )

        self.assertFalse(result["success"])
        self.assertTrue(result.get("skipped"))
        self.assertIn("không chứa thông tin phòng", result["message"])

        conn = database.get_connection()
        try:
            room_count = conn.execute("SELECT COUNT(*) AS cnt FROM rooms").fetchone()["cnt"]
        finally:
            conn.close()
        self.assertEqual(room_count, 0)

    def test_reposted_message_with_new_cli_msg_id_creates_new_room_with_repost_note(self):
        ai = MagicMock()
        ai.extract_room_info.return_value = {
            "title": "Studio Cầu Giấy - 4.5 triệu/tháng",
            "price": "4.5 triệu/tháng",
            "area": "28m2",
            "address": "Số 5 ngõ 12 Cầu Giấy",
            "district": "Cầu Giấy",
            "city": "Hà Nội",
            "listing_details": {"listing_code": "ST263"},
        }
        ai.generate_social_posts.return_value = ("FB", "Threads")
        services = ({}, ai, MagicMock(), MagicMock())
        raw_text = "Mã ST263\nĐịa chỉ: Số 5 ngõ 12 Cầu Giấy\nGiá 4tr5"

        with patch.object(workflow, "get_services", return_value=services):
            r1 = workflow.process_single_message(
                raw_text, group_name="STAR HOMES 3 - NGUỒN HÀNG", cli_msg_id="1797100000001"
            )
            # Quét lại chính cliMsgId cũ -> phải chống trùng
            r_dup = workflow.process_single_message(
                raw_text, group_name="STAR HOMES 3 - NGUỒN HÀNG", cli_msg_id="1797100000001"
            )
            # Đăng lại nguyên nội dung với cliMsgId mới -> tạo phòng mới có ghi chú đăng lại
            r2 = workflow.process_single_message(
                raw_text, group_name="STAR HOMES 3 - NGUỒN HÀNG", cli_msg_id="1797200000002"
            )

        self.assertTrue(r1["success"])
        self.assertFalse(r_dup["success"])
        self.assertIn("đã tồn tại", r_dup["message"])
        self.assertTrue(r2["success"])
        self.assertNotEqual(r1["room_id"], r2["room_id"])

        room2 = database.get_room_by_id(r2["room_id"])
        self.assertTrue(room2["title"].startswith("[Đăng lại]"))
        self.assertTrue(room2["listing_details"].get("is_repost"))
        self.assertEqual(room2["listing_details"].get("repost_note"), "Đăng lại")

    def test_auto_sync_sheets_includes_id_and_created_at(self):
        ai = MagicMock()
        ai.extract_room_info.return_value = {
            "title": "Phòng cho thuê",
            "price": "4.6 triệu",
            "area": "25m2",
            "address": "46 Trần Hữu Tước – Đống Đa",
            "district": "Đống Đa",
            "city": "Hà Nội",
            "listing_details": {"listing_code": "ST273"},
        }
        ai.generate_social_posts.return_value = ("FB", "Threads")
        sheets = MagicMock()
        sheets.sync_room.return_value = (True, "OK")
        config = {"google_sheets_webhook_url": "https://example.com/webhook"}
        services = (config, ai, sheets, MagicMock())

        with patch.object(workflow, "get_services", return_value=services):
            result = workflow.process_single_message(
                "46 Trần Hữu Tước – Đống Đa",
                group_name="STAR HOMES 3",
                auto_sync_sheets=True,
            )

        self.assertTrue(result["success"])
        self.assertTrue(result["sheets_synced"])
        sheets.sync_room.assert_called_once()
        synced_payload = sheets.sync_room.call_args[0][0]
        self.assertEqual(synced_payload["id"], result["room_id"])
        self.assertTrue(synced_payload.get("created_at"))


if __name__ == "__main__":
    unittest.main()
