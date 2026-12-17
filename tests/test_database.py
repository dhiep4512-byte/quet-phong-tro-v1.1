import base64
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src import database


class VietnamDatetimeFormattingTests(unittest.TestCase):
    def test_formats_utc_database_timestamp_as_vietnam_local_time(self):
        self.assertEqual(
            database.format_vietnam_datetime("2026-11-15 13:42:30"),
            "2026-11-15 20:42:30",
        )


class ListingDetailsDatabaseTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_db_path = database.DB_PATH
        database.DB_PATH = Path(self.temp_dir.name) / "current.db"
        database.init_db()

    def tearDown(self):
        database.DB_PATH = self.original_db_path
        self.temp_dir.cleanup()

    def test_listing_details_round_trip_and_update(self):
        raw_id = database.insert_raw_message("Nhóm", "Người gửi", "Tin phòng trọ cần lưu")
        room_id = database.insert_room(
            raw_id,
            "Nhóm",
            {
                "title": "Studio",
                "listing_details": {"listing_code": "ST145", "fix_price": 3500000},
            },
        )

        room = database.get_room_by_id(room_id)
        self.assertEqual(
            room["listing_details"],
            {"listing_code": "ST145", "fix_price": 3500000},
        )

        database.update_room(room_id, {"listing_details": {"lease_months": 12}})

        self.assertEqual(
            database.get_rooms(limit=1)[0]["listing_details"],
            {"lease_months": 12},
        )

    def test_delete_room_local_images_deletes_unshared_files_and_clears_json(self):
        base_dir = Path(self.temp_dir.name)
        img_dir = base_dir / "data" / "zalo_images"
        img_dir.mkdir(parents=True)
        unique_img = img_dir / "unique.jpg"
        shared_img = img_dir / "shared.jpg"
        unique_img.write_bytes(b"unique")
        shared_img.write_bytes(b"shared")

        raw1 = database.insert_raw_message("Nhóm", "A", "Tin phòng 1")
        raw2 = database.insert_raw_message("Nhóm", "B", "Tin phòng 2")
        room1 = database.insert_room(
            raw1,
            "Nhóm",
            {
                "title": "Phòng 1",
                "images": [
                    {"path": "data/zalo_images/unique.jpg"},
                    {"path": "data/zalo_images/shared.jpg"},
                ],
            },
        )
        room2 = database.insert_room(
            raw2,
            "Nhóm",
            {
                "title": "Phòng 2",
                "images": [{"path": "data/zalo_images/shared.jpg"}],
            },
        )

        deleted = database.delete_room_local_images(room1, base_dir=base_dir)

        self.assertEqual(deleted, 1)
        self.assertFalse(unique_img.exists())
        self.assertTrue(shared_img.exists())
        self.assertEqual(database.get_room_by_id(room1)["images"], [])
        self.assertEqual(
            database.get_room_by_id(room2)["images"],
            [{"path": "data/zalo_images/shared.jpg"}],
        )

    def test_adds_listing_details_column_to_legacy_database(self):
        legacy_path = Path(self.temp_dir.name) / "legacy.db"
        conn = sqlite3.connect(legacy_path)
        try:
            conn.execute("CREATE TABLE rooms (id INTEGER PRIMARY KEY, title TEXT)")
        finally:
            conn.close()

        database.DB_PATH = legacy_path
        database.init_db()

        conn = database.get_connection()
        try:
            columns = {
                row["name"] for row in conn.execute("PRAGMA table_info(rooms)")
            }
        finally:
            conn.close()
        self.assertIn("listing_details_json", columns)

    def test_pending_zalo_images_can_be_confirmed_for_the_correct_room(self):
        raw_id = database.insert_raw_message(
            "Nhóm", "Người gửi", "Tin phòng cần ghép ảnh"
        )
        room_id = database.insert_room(
            raw_id, "Nhóm", {"title": "Phòng cần ghép ảnh"}
        )
        image = {
            "url": "https://zalo.example/room.jpg",
            "path": "data/zalo_images/room.jpg",
        }
        manual_image = {
            "url": "",
            "path": "data/zalo_images/manual-room.jpg",
        }
        database.update_room(room_id, {"images": [manual_image]})

        pending_id = database.save_pending_room_images(
            "Nhóm", "Ảnh gửi riêng", [image]
        )
        duplicate_id = database.save_pending_room_images(
            "Nhóm", "Ảnh gửi riêng", [image]
        )

        self.assertIsNotNone(pending_id)
        self.assertIsNone(duplicate_id)
        self.assertEqual(len(database.get_pending_room_images()), 1)
        self.assertEqual(
            database.assign_pending_room_images(pending_id, room_id), 1
        )
        self.assertEqual(database.get_pending_room_images(), [])
        self.assertEqual(
            database.get_room_by_id(room_id)["images"],
            [manual_image, image],
        )

    def test_removing_one_pending_image_keeps_the_other_images(self):
        images = [
            {"url": "https://zalo.example/one.jpg", "path": "data/zalo_images/one.jpg"},
            {"url": "https://zalo.example/two.jpg", "path": "data/zalo_images/two.jpg"},
        ]
        pending_id = database.save_pending_room_images(
            "Nhóm", "Ảnh gửi riêng", images
        )

        self.assertEqual(
            database.remove_pending_room_image(
                pending_id, "data/zalo_images/one.jpg"
            ),
            1,
        )
        pending = database.get_pending_room_images()
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["images"], [images[1]])

        self.assertEqual(
            database.remove_pending_room_image(
                pending_id, "data/zalo_images/two.jpg"
            ),
            0,
        )
        self.assertEqual(database.get_pending_room_images(), [])

    def test_manual_upload_is_saved_and_deduplicated_by_content(self):
        raw_id = database.insert_raw_message(
            "Nhóm", "Người gửi", "Tin phòng để tải ảnh"
        )
        room_id = database.insert_room(raw_id, "Nhóm", {"title": "Studio"})
        png = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/lFcAAAAASUVORK5CYII="
        )
        image_dir = Path(self.temp_dir.name) / "data" / "zalo_images"

        with patch.object(database, "MANUAL_IMAGE_DIR", image_dir):
            self.assertEqual(
                database.save_uploaded_room_images(
                    room_id, [("room.png", png)]
                ),
                1,
            )
            self.assertEqual(
                database.save_uploaded_room_images(
                    room_id, [("duplicate.png", png)]
                ),
                0,
            )

        room_images = database.get_room_by_id(room_id)["images"]
        self.assertEqual(len(room_images), 1)
        self.assertTrue((Path(self.temp_dir.name) / room_images[0]["path"]).is_file())

    def test_manual_upload_rejects_non_image_files(self):
        raw_id = database.insert_raw_message(
            "Nhóm", "Người gửi", "Tin phòng không kèm ảnh"
        )
        room_id = database.insert_room(raw_id, "Nhóm", {"title": "Studio"})

        with self.assertRaisesRegex(ValueError, "không phải PNG, JPG hoặc WEBP"):
            database.save_uploaded_room_images(
                room_id, [("not-an-image.png", b"not an image")]
            )

    def test_scanned_images_do_not_overwrite_manually_attached_room_photos(self):
        raw_text = "Tin phòng cần giữ ảnh đã tải lên"
        raw_id = database.insert_raw_message("Nhóm", "Người gửi", raw_text)
        room_id = database.insert_room(raw_id, "Nhóm", {"title": "Studio"})
        manual_image = {
            "url": "",
            "path": "data/zalo_images/manual_room_1_photo.png",
        }
        scanned_image = {
            "url": "https://zalo.example/room.jpg",
            "path": "data/zalo_images/scanned.jpg",
        }
        database.update_room(room_id, {"images": [manual_image]})

        database.merge_raw_message_images("Nhóm", raw_text, [scanned_image])

        self.assertEqual(
            database.get_room_by_id(room_id)["images"],
            [manual_image, scanned_image],
        )

    def test_scanned_images_can_be_attached_after_message_processing(self):
        raw_text = "Tin phòng cần lưu ảnh sau khi quét xong"
        raw_id = database.insert_raw_message("Nhóm", "Người gửi", raw_text)
        room_id = database.insert_room(raw_id, "Nhóm", {"title": "Studio"})
        image = {
            "url": "https://zalo.example/room.jpg",
            "path": "data/zalo_images/room.jpg",
        }

        self.assertEqual(
            database.attach_images_to_room_for_message(
                "Nhóm", raw_text, [image]
            ),
            1,
        )
        self.assertEqual(
            database.get_room_by_id(room_id)["images"],
            [image],
        )
        self.assertEqual(
            database.attach_images_to_room_for_message(
                "Nhóm", raw_text, [image]
            ),
            0,
        )

    def test_deferred_image_attachment_refuses_non_unique_room_matches(self):
        raw_text = "Tin phòng dùng chung cho nhiều phòng"
        raw_id = database.insert_raw_message("Nhóm", "Người gửi", raw_text)
        database.insert_room(raw_id, "Nhóm", {"title": "Phòng 1"})
        database.insert_room(raw_id, "Nhóm", {"title": "Phòng 2"})
        image = {
            "url": "https://zalo.example/room.jpg",
            "path": "data/zalo_images/room.jpg",
        }

        self.assertIsNone(
            database.attach_images_to_room_for_message(
                "Nhóm", raw_text, [image]
            )
        )

    def test_scan_tracking_save_get_and_clear(self):
        self.assertIsNone(database.get_last_scan_time())
        self.assertIsNone(database.get_last_scan_time("Nhóm A"))

        saved_global = database.set_last_scan_time()
        self.assertIsNotNone(database.get_last_scan_time())
        self.assertEqual(
            database.get_last_scan_time().strftime("%Y-%m-%d %H:%M"),
            saved_global.strftime("%Y-%m-%d %H:%M"),
        )

        saved_group = database.set_last_scan_time("Nhóm A")
        self.assertIsNotNone(database.get_last_scan_time("Nhóm A"))
        self.assertEqual(
            database.get_last_scan_time("Nhóm A").strftime("%Y-%m-%d %H:%M"),
            saved_group.strftime("%Y-%m-%d %H:%M"),
        )

        database.clear_last_scan_time("Nhóm A")
        self.assertIsNone(database.get_last_scan_time("Nhóm A"))
        self.assertIsNotNone(database.get_last_scan_time())

        database.clear_last_scan_time()
        self.assertIsNone(database.get_last_scan_time())

    def test_set_last_scan_time_prevents_accidental_rollback_unless_explicit(self):
        from datetime import datetime, timedelta

        newer = datetime(2026, 12, 7, 10, 0, tzinfo=database.VIETNAM_TIMEZONE)
        older = newer - timedelta(days=10)

        database.set_last_scan_time("Nhóm Rollback", newer)
        # Mặc định allow_rollback=False: không cho phép tụt lùi mốc
        returned = database.set_last_scan_time("Nhóm Rollback", older)
        self.assertEqual(returned, newer)
        self.assertEqual(database.get_last_scan_time("Nhóm Rollback"), newer)

        # Khi allow_rollback=True (người dùng đặt lại mốc thủ công): cho phép ghi đè
        returned_explicit = database.set_last_scan_time(
            "Nhóm Rollback", older, allow_rollback=True
        )
        self.assertEqual(returned_explicit, older)
        self.assertEqual(database.get_last_scan_time("Nhóm Rollback"), older)

    def test_triggers_block_ignorable_rooms_and_pending_images(self):
        raw_id = database.insert_raw_message("Nhóm", "Người gửi", "Tin nhắn test")
        valid_raw_id = database.insert_raw_message("Nhóm", "Người gửi", "Tin nhắn hợp lệ")
        valid_room_id = database.insert_room(valid_raw_id, "Nhóm", {"title": "Phòng hợp lệ"})
        conn = database.get_connection()
        try:
            conn.execute("UPDATE raw_messages SET is_ignorable = 1 WHERE id = ?", (raw_id,))
            conn.commit()

            # 1. Test block room creation for ignorable raw message
            with self.assertRaises(sqlite3.DatabaseError) as cm_room:
                conn.execute(
                    "INSERT INTO rooms (raw_message_id, group_name, title) VALUES (?, ?, ?)",
                    (raw_id, "Nhóm", "Tiêu đề phòng"),
                )
            self.assertIn("Cannot create room from ignorable raw message", str(cm_room.exception))

            # 2. Test valid room is NOT blocked even when an unrelated raw_messages row has id == valid_room_id
            conn.execute(
                "INSERT INTO pending_room_images (fingerprint, group_name, raw_text, images_json, room_id) VALUES (?, ?, ?, ?, ?)",
                ("fp_valid", "Nhóm", "Text", "[]", valid_room_id),
            )
            conn.commit()

            # 3. Test block pending images linked to a room whose raw_message became ignorable
            conn.execute("UPDATE raw_messages SET is_ignorable = 1 WHERE id = ?", (valid_raw_id,))
            conn.commit()
            with self.assertRaises(sqlite3.DatabaseError) as cm_pending:
                conn.execute(
                    "INSERT INTO pending_room_images (fingerprint, group_name, raw_text, images_json, room_id) VALUES (?, ?, ?, ?, ?)",
                    ("fp1", "Nhóm", "Text", "[]", valid_room_id),
                )
            self.assertIn("Cannot insert pending image for ignorable message", str(cm_pending.exception))
        finally:
            conn.close()

        # update_room với dict rỗng không gây lỗi cú pháp SQL
        database.update_room(valid_room_id, {})

if __name__ == "__main__":
    unittest.main()
