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


if __name__ == "__main__":
    unittest.main()
