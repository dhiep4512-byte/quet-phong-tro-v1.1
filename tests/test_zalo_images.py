import base64
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from src import social_publisher, zalo_collector, zalo_pairing

_TEST_LOG_TMP_DIR = None
_ORIG_PAIRING_LOG_DIR = zalo_pairing.LOG_DIR
_ORIG_COLLECTOR_LOG_DIR = zalo_collector.LOG_DIR


def setUpModule():
    global _TEST_LOG_TMP_DIR
    _TEST_LOG_TMP_DIR = tempfile.TemporaryDirectory()
    zalo_pairing.LOG_DIR = Path(_TEST_LOG_TMP_DIR.name) / "logs"
    zalo_collector.LOG_DIR = Path(_TEST_LOG_TMP_DIR.name) / "logs"


def tearDownModule():
    global _TEST_LOG_TMP_DIR
    zalo_pairing.LOG_DIR = _ORIG_PAIRING_LOG_DIR
    zalo_collector.LOG_DIR = _ORIG_COLLECTOR_LOG_DIR
    if _TEST_LOG_TMP_DIR is not None:
        _TEST_LOG_TMP_DIR.cleanup()
        _TEST_LOG_TMP_DIR = None


class ZaloImagePersistenceTests(unittest.TestCase):
    def test_skips_zalo_ui_art_and_profile_qr_codes(self):
        for url in (
            "https://res-zalo.zadn.vn/upload/media/iconlike_room.png",
            "https://qr-talk.zdn.vn/2/profile-code.jpg",
            "https://zalo-api.zadn.vn/api/emoticon/sprite?eid=99978&size=130",
            "https://zalo-api.zadn.vn/api/emoticon/sticker/webpc?eid=46976",
            "https://res-zalo.zadn.vn/upload/media/ic_pin_1692773653119_121326.png",
        ):
            with self.subTest(url=url):
                request_context = MagicMock()
                bubble = MagicMock()
                bubble.evaluate.return_value = [
                    {"src": url, "width": 512, "height": 512}
                ]
                collector = zalo_collector.ZaloCollector.__new__(
                    zalo_collector.ZaloCollector
                )

                images, errors = collector._save_message_images(
                    request_context, bubble, "Nhóm phòng trọ", "Tin phòng"
                )

                self.assertEqual(images, [])
                self.assertEqual(errors, [])
                request_context.get.assert_not_called()

        self.assertFalse(
            zalo_collector.is_ignored_image_url(
                "https://room-photos.example/room.jpg"
            )
        )
        self.assertTrue(
            zalo_collector.is_ignored_image_url(
                "blob:https://chat.zalo.me/123456"
            )
        )

    def test_treats_sender_and_image_label_as_photo_bubble_metadata(self):
        self.assertTrue(
            zalo_collector._is_image_attachment_metadata(
                "Nguyễn Minh Trí\n[Hình ảnh]\n14:14"
            )
        )
        self.assertFalse(
            zalo_collector._is_image_attachment_metadata(
                "Phòng trọ giá 4 triệu tại Thanh Xuân\n[Hình ảnh]\n14:14"
            )
        )

    def test_attaches_preceding_photo_message_to_room_details(self):
        image = {"url": "https://zalo.example/room.jpg", "path": "room.jpg"}
        messages = [
            {
                "raw_text": "Nguyễn Thị Huệ",
                "images": [image],
                "image_errors": [],
                "_is_text_candidate": False,
            },
            {
                "raw_text": "Mã ST807\nĐịa chỉ số 5 ngách 16 ngõ 30 Phú Mỹ",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
            },
            {
                "raw_text": "a\nNguyễn Thị Huệ\n/-strong\n/-heart",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": False,
            },
        ]

        for group_name in (
            "STAR HOMES 3 - NGUỒN HÀNG",
            "NGUỒN HÀNG 3M HOME",
        ):
            with self.subTest(group_name=group_name):
                paired, unmatched = zalo_collector._prepare_group_messages(
                    group_name, messages
                )

                self.assertEqual(len(paired), 1)
                self.assertEqual(paired[0]["images"], [image])
                self.assertEqual(unmatched, [])
                self.assertEqual(
                    paired[0]["raw_text"],
                    "Mã ST807\nĐịa chỉ số 5 ngách 16 ngõ 30 Phú Mỹ",
                )

    def test_only_uses_preceding_images_for_configured_groups(self):
        image = {"url": "https://zalo.example/room.jpg", "path": "room.jpg"}
        messages = [
            {
                "raw_text": "Nguyễn Thị Huệ",
                "images": [image],
                "image_errors": [],
                "_is_text_candidate": False,
            },
            {
                "raw_text": "Tin chi tiết phòng trọ",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
            },
        ]

        processed, unmatched = zalo_collector._prepare_group_messages(
            "Nhóm khác", messages
        )

        self.assertEqual(len(processed), 1)
        self.assertEqual(processed[0]["images"], [])
        self.assertEqual(unmatched[0]["images"], [image])
        self.assertTrue(unmatched[0]["_unmatched_images"])

    def test_attaches_following_photo_messages_to_room_details(self):
        first_image = {"url": "https://zalo.example/first.jpg", "path": "first.jpg"}
        second_image = {"url": "https://zalo.example/second.jpg", "path": "second.jpg"}
        messages = [
            {
                "raw_text": "Mã ST807\nĐịa chỉ số 5 ngách 16 ngõ 30 Phú Mỹ",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
            },
            {
                "raw_text": "Nguyễn Thị Huệ",
                "images": [first_image],
                "image_errors": [],
                "_is_text_candidate": False,
            },
            {
                "raw_text": "Tin chi tiết phòng thứ hai",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
            },
            {
                "raw_text": "Nguyễn Thị Huệ",
                "images": [second_image],
                "image_errors": ["Lỗi tải ảnh"],
                "_is_text_candidate": False,
            },
        ]

        for group_name in (
            "NGUỒN HÀNG - LAN GẤU HOME",
            "DIAMOND HOMES 3",
            "333 HOUSING- TỔNG KHO PHÒNG TRỌ HN",
            "NGUỒN PHÒNG NV HOME",
            "NGUỒN TRỌ 333LAND",
            "NGUỒN PHÒNG - CTV - TH HOMES",
        ):
            with self.subTest(group_name=group_name):
                paired, unmatched = zalo_collector._prepare_group_messages(
                    group_name, messages
                )

                self.assertEqual(len(paired), 2)
                self.assertEqual(paired[0]["images"], [first_image])
                self.assertEqual(paired[0]["image_errors"], [])
                self.assertEqual(paired[1]["images"], [second_image])
                self.assertEqual(paired[1]["image_errors"], ["Lỗi tải ảnh"])
                self.assertEqual(unmatched, [])
        self.assertTrue(messages[0]["_is_text_candidate"])
        self.assertTrue(messages[1]["images"])

    def test_pairs_page_fallback_image_to_adjacent_room_message_context(self):
        image = {
            "url": "https://zalo.example/room.jpg",
            "path": "room.jpg",
            "source_text": "Nguyễn Văn A\n[Hình ảnh]\n14:14",
        }
        room_message = {
            "raw_text": "Mã TH123\nPhòng trọ đủ nội dung để phân biệt bài đăng này",
            "images": [],
            "_bubble_index": 0,
        }
        bubble_records = [
            {
                "bubble_index": 0,
                "raw_text": room_message["raw_text"],
                "is_text_candidate": True,
            },
            {
                "bubble_index": 1,
                "raw_text": image["source_text"],
                "is_text_candidate": False,
            },
        ]

        unmatched = zalo_collector._pair_page_images_with_messages(
            "NGUỒN PHÒNG - CTV - TH HOMES",
            [image],
            bubble_records,
            [room_message],
        )

        self.assertEqual(unmatched, [])
        self.assertEqual(room_message["images"][0]["path"], "room.jpg")
        self.assertNotIn("source_text", room_message["images"][0])

    def test_keeps_page_fallback_image_unmatched_without_message_context(self):
        image = {
            "url": "https://zalo.example/room.jpg",
            "path": "room.jpg",
        }
        room_message = {
            "raw_text": "Mã TH123\nPhòng trọ đủ nội dung để phân biệt bài đăng này",
            "images": [],
            "_bubble_index": 0,
        }

        unmatched = zalo_collector._pair_page_images_with_messages(
            "NGUỒN PHÒNG - CTV - TH HOMES",
            [image],
            [
                {
                    "bubble_index": 0,
                    "raw_text": room_message["raw_text"],
                    "is_text_candidate": True,
                }
            ],
            [room_message],
        )

        self.assertEqual(unmatched, [image])
        self.assertEqual(room_message["images"], [])

    def test_pairs_images_by_adjacent_bubble_index_when_text_repeats(self):
        source_text = "00:51\n/-strong\n/-heart"
        image_603 = {
            "url": "https://zalo.example/p603.jpg",
            "path": "p603.jpg",
            "source_text": source_text,
            "source_bubble_index": 1,
        }
        image_609 = {
            "url": "https://zalo.example/p609.jpg",
            "path": "p609.jpg",
            "source_text": source_text,
            "source_bubble_index": 3,
        }
        room_603 = {
            "raw_text": "P603 - 5tr",
            "images": [],
            "_bubble_index": 0,
        }
        room_609 = {
            "raw_text": "P609 - 6tr2",
            "images": [],
            "_bubble_index": 2,
        }
        bubble_records = [
            {
                "bubble_index": 0,
                "raw_text": room_603["raw_text"],
                "is_text_candidate": True,
            },
            {
                "bubble_index": 1,
                "raw_text": source_text,
                "is_text_candidate": False,
            },
            {
                "bubble_index": 2,
                "raw_text": room_609["raw_text"],
                "is_text_candidate": True,
            },
            {
                "bubble_index": 3,
                "raw_text": source_text,
                "is_text_candidate": False,
            },
        ]

        unmatched = zalo_collector._pair_page_images_with_messages(
            "NGUỒN PHÒNG NV HOME",
            [image_603, image_609],
            bubble_records,
            [room_603, room_609],
        )

        self.assertEqual(unmatched, [])
        self.assertEqual(room_603["images"][0]["path"], "p603.jpg")
        self.assertEqual(room_609["images"][0]["path"], "p609.jpg")
        self.assertNotIn(
            "source_bubble_index",
            room_603["images"][0],
        )

    def test_pairs_th_homes_photo_after_its_single_sticker_separator(self):
        image = {
            "url": "https://zalo.example/room.jpg",
            "path": "room.jpg",
            "source_text": "Nguyễn Văn A\n/-strong\n/-heart\n23:36",
        }
        room_message = {
            "raw_text": "Tin phòng trọ mã TH123 có địa chỉ và thông tin cho thuê",
            "images": [],
            "_bubble_index": 4,
        }

        unmatched = zalo_collector._pair_page_images_with_messages(
            "NGUỒN PHÒNG - CTV - TH HOMES",
            [image],
            [
                {
                    "bubble_index": 4,
                    "raw_text": room_message["raw_text"],
                    "is_text_candidate": True,
                },
                {
                    "bubble_index": 6,
                    "raw_text": "a\nNguyễn Văn A\n16:36\n/-strong\n/-heart",
                    "is_text_candidate": False,
                },
            ],
            [room_message],
        )

        self.assertEqual(unmatched, [])
        self.assertEqual(room_message["images"][0]["path"], "room.jpg")

    def test_keeps_th_homes_photo_unmatched_beyond_single_sticker_gap(self):
        image = {
            "url": "https://zalo.example/room.jpg",
            "path": "room.jpg",
            "source_text": "Nguyễn Văn A\n/-strong\n/-heart",
        }
        room_message = {
            "raw_text": "Tin phòng trọ mã TH123 có địa chỉ và thông tin cho thuê",
            "images": [],
            "_bubble_index": 4,
        }

        unmatched = zalo_collector._pair_page_images_with_messages(
            "NGUỒN PHÒNG - CTV - TH HOMES",
            [image],
            [
                {
                    "bubble_index": 4,
                    "raw_text": room_message["raw_text"],
                    "is_text_candidate": True,
                },
                {
                    "bubble_index": 7,
                    "raw_text": "Nguyễn Văn A\n/-strong\n/-heart",
                    "is_text_candidate": False,
                },
            ],
            [room_message],
        )

        self.assertEqual(unmatched, [image])
        self.assertEqual(room_message["images"], [])

    def test_detects_multiple_distinct_listing_addresses_in_one_message(self):
        combined_message = (
            "Mã NVH382\n🏠 Địa chỉ: Số 37 ngõ 185 Chùa Láng\n"
            "Giá 3tr\n/-strong\n"
            "Mã NVH382\n🏠 Địa chỉ: Số 9b ngõ 678 đường Láng\n"
            "Giá P602-4tr5"
        )
        single_listing = "Mã NVH382\n🏠 Địa chỉ: Số 9b ngõ 678 đường Láng"

        self.assertTrue(
            zalo_collector._has_multiple_listing_addresses(combined_message)
        )
        self.assertFalse(
            zalo_collector._has_multiple_listing_addresses(single_listing)
        )

    def test_queues_images_from_a_message_with_multiple_listing_addresses(self):
        images = [
            {"path": "room-one.jpg", "url": "https://zalo.example/one.jpg"},
            {"path": "room-two.jpg", "url": "https://zalo.example/two.jpg"},
        ]
        message = {
            "raw_text": (
                "🏠 Địa chỉ: Số 37 ngõ 185\n"
                "🏠 Địa chỉ: Số 9b ngõ 678"
            ),
            "images": images.copy(),
            "image_errors": [],
        }

        unmatched = zalo_collector._separate_ambiguous_listing_images(
            "NGUỒN PHÒNG NV HOME", [message]
        )

        self.assertEqual(unmatched[0]["images"], images)
        self.assertEqual(message["images"], [])
        self.assertEqual(message["image_errors"], [])

    def test_leaves_unpaired_images_for_confirmation(self):
        image = {"url": "https://zalo.example/room.jpg", "path": "room.jpg"}
        messages = [
            {
                "group_name": "Nhóm khác",
                "raw_text": "Nguyễn Văn A",
                "images": [image],
                "image_errors": [],
                "_is_text_candidate": False,
            },
        ]

        paired, unmatched = zalo_collector._prepare_group_messages(
            "Nhóm khác", messages
        )

        self.assertEqual(paired, [])
        self.assertEqual(unmatched[0]["images"], [image])
        self.assertEqual(unmatched[0]["group_name"], "Nhóm khác")

    def test_deduplicates_same_photo_when_pairing_adjacent_messages(self):
        image = {"url": "https://zalo.example/room.jpg", "path": "room.jpg"}
        messages = [
            {
                "raw_text": "Tin chi tiết phòng",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
            },
            {
                "raw_text": "Ảnh",
                "images": [image],
                "image_errors": [],
                "_is_text_candidate": False,
            },
            {
                "raw_text": "Ảnh",
                "images": [image],
                "image_errors": [],
                "_is_text_candidate": False,
            },
        ]

        paired, unmatched = zalo_collector._prepare_group_messages(
            "DIAMOND HOMES 3", messages
        )

        self.assertEqual(paired[0]["images"], [image])
        self.assertEqual(unmatched, [])

    def test_downloads_image_and_returns_persistent_relative_path(self):
        response = MagicMock()
        response.ok = True
        response.headers = {
            "content-type": "image/webp",
            "content-length": "4",
        }
        response.body.return_value = b"room"
        request_context = MagicMock()
        request_context.get.return_value = response
        bubble = MagicMock()
        bubble.evaluate.return_value = [
            {
                "src": "https://zalo.example/room.webp",
                "width": 800,
                "height": 600,
                "sourceText": "Mã TH123\nTin phòng đủ dài để ghép",
                "sourceBubbleIndex": 7,
            }
        ]

        with tempfile.TemporaryDirectory() as temp_dir:
            image_dir = Path(temp_dir) / "data" / "zalo_images"
            with patch.object(zalo_collector, "IMAGE_DIR", image_dir):
                collector = zalo_collector.ZaloCollector.__new__(
                    zalo_collector.ZaloCollector
                )
                images, errors = collector._save_message_images(
                    request_context,
                    bubble,
                    "Nhóm phòng trọ",
                    "Tin cho thuê phòng",
                    include_context=True,
                )

            self.assertEqual(errors, [])
            self.assertEqual(images[0]["url"], "https://zalo.example/room.webp")
            self.assertEqual(
                images[0]["source_text"],
                "Mã TH123\nTin phòng đủ dài để ghép",
            )
            self.assertEqual(images[0]["source_bubble_index"], 7)
            stored_path = Path(temp_dir) / images[0]["path"]
            self.assertTrue(stored_path.is_file())
            self.assertEqual(stored_path.read_bytes(), b"room")
            bubble.locator.assert_not_called()

    def test_accepts_jpg_image_content_type_alias(self):
        response = MagicMock()
        response.ok = True
        response.headers = {
            "content-type": "image/jpg",
            "content-length": "4",
        }
        response.body.return_value = b"room"
        request_context = MagicMock()
        request_context.get.return_value = response
        bubble = MagicMock()
        bubble.evaluate.return_value = [
            {
                "src": "https://zalo.example/room.jpg",
                "width": 800,
                "height": 600,
            }
        ]

        with tempfile.TemporaryDirectory() as temp_dir:
            image_dir = Path(temp_dir) / "data" / "zalo_images"
            with patch.object(zalo_collector, "IMAGE_DIR", image_dir):
                collector = zalo_collector.ZaloCollector.__new__(
                    zalo_collector.ZaloCollector
                )
                images, errors = collector._save_message_images(
                    request_context,
                    bubble,
                    "Nhóm phòng trọ",
                    "Tin cho thuê phòng",
                )

            self.assertEqual(errors, [])
            self.assertTrue(images[0]["path"].endswith(".jpg"))
            stored_path = Path(temp_dir) / images[0]["path"]
            self.assertEqual(stored_path.read_bytes(), b"room")

    def test_saves_blob_image_from_zalo_page_context(self):
        image_bytes = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/lFcAAAAASUVORK5CYII="
        )
        bubble = MagicMock()
        bubble.evaluate.return_value = [
            {
                "src": "blob:https://chat.zalo.me/123456",
                "embeddedDataUrl": (
                    "data:image/png;base64,"
                    + base64.b64encode(image_bytes).decode("ascii")
                ),
                "width": 800,
                "height": 600,
            }
        ]
        request_context = MagicMock()

        with tempfile.TemporaryDirectory() as temp_dir:
            image_dir = Path(temp_dir) / "data" / "zalo_images"
            with patch.object(zalo_collector, "IMAGE_DIR", image_dir):
                collector = zalo_collector.ZaloCollector.__new__(
                    zalo_collector.ZaloCollector
                )
                images, errors = collector._save_message_images(
                    request_context, bubble, "Nhóm phòng trọ", "Tin phòng"
                )

            self.assertEqual(errors, [])
            self.assertEqual(images[0]["url"], "")
            self.assertEqual(
                images[0]["source_url"],
                "blob:https://chat.zalo.me/123456",
            )
            stored_path = Path(temp_dir) / images[0]["path"]
            self.assertEqual(stored_path.read_bytes(), image_bytes)
            request_context.get.assert_not_called()

    def test_reuses_saved_image_without_downloading_it_again(self):
        image_url = "https://zalo.example/room.jpg"
        image_text = "Thông tin phòng có đủ nội dung"
        bubble = MagicMock()
        bubble.evaluate.return_value = [
            {"src": image_url, "width": 800, "height": 600}
        ]
        request_context = MagicMock()
        collector = zalo_collector.ZaloCollector.__new__(
            zalo_collector.ZaloCollector
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            image_dir = Path(temp_dir) / "data" / "zalo_images"
            image_dir.mkdir(parents=True)
            identity = f"Nhóm phòng trọ\0{image_text}\0{0}\0{image_url}"
            filename = hashlib.sha256(identity.encode("utf-8")).hexdigest() + ".jpg"
            (image_dir / filename).write_bytes(b"cached image")
            with patch.object(zalo_collector, "IMAGE_DIR", image_dir):
                images, errors = collector._save_message_images(
                    request_context, bubble, "Nhóm phòng trọ", image_text
                )

        self.assertEqual(errors, [])
        self.assertTrue(images[0]["path"].endswith(filename))
        request_context.get.assert_not_called()

    def test_skips_small_reaction_icons(self):
        request_context = MagicMock()
        bubble = MagicMock()
        bubble.evaluate.return_value = [
            {
                "src": "https://zalo.example/reaction.png",
                "width": 26,
                "height": 30,
            }
        ]
        collector = zalo_collector.ZaloCollector.__new__(
            zalo_collector.ZaloCollector
        )

        images, errors = collector._save_message_images(
            request_context, bubble, "Nhóm phòng trọ", "Tin cho thuê phòng"
        )

        self.assertEqual(images, [])
        self.assertEqual(errors, [])
        request_context.get.assert_not_called()

    def test_skips_zalo_avatar_urls(self):
        request_context = MagicMock()
        bubble = MagicMock()
        bubble.evaluate.return_value = [
            {
                "src": "https://s160-26-ava-talk.zadn.vn/avatar.png",
                "width": 256,
                "height": 256,
            }
        ]
        collector = zalo_collector.ZaloCollector.__new__(
            zalo_collector.ZaloCollector
        )

        images, errors = collector._save_message_images(
            request_context, bubble, "Nhóm phòng trọ", "Tin cho thuê phòng"
        )

        self.assertEqual(images, [])
        self.assertEqual(errors, [])
        request_context.get.assert_not_called()

    def test_facebook_uploads_persisted_image_file(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            image_path = Path(temp_dir) / "room.jpg"
            image_path.write_bytes(b"image-bytes")
            response = MagicMock()
            response.json.return_value = {"id": "photo-id"}

            def post_and_read_file(*args, **kwargs):
                self.assertEqual(
                    kwargs["files"]["source"].read(),
                    b"image-bytes",
                )
                return response

            with patch.object(
                social_publisher.requests, "post", side_effect=post_and_read_file
            ) as post:
                result = social_publisher.SocialPublisher(
                    "page-id", "token"
                ).post_facebook(
                    "Caption",
                    [{"path": str(image_path), "url": "https://zalo.example/room.jpg"}],
                )

        self.assertTrue(result[0])
        self.assertEqual(result[1], "photo-id")
        self.assertIn("files", post.call_args.kwargs)

    def test_nv_home_pairs_following_images_with_stickers_and_video_duration(self):
        cat_sticker = "/-strong /-heart :> :o :-(( :-h"
        video_duration_text = "00:21\n/-strong\n/-heart\n:>\n:o\n:-((\n:-h"
        photos_room1 = [
            {"url": f"https://zalo.example/r1_{i}.jpg", "path": f"r1_{i}.jpg"}
            for i in range(5)
        ]
        photos_room2 = [
            {"url": f"https://zalo.example/r2_{i}.jpg", "path": f"r2_{i}.jpg"}
            for i in range(5)
        ]

        messages = [
            # 1. Sticker mèo mở đầu
            {
                "raw_text": cat_sticker,
                "images": [],
                "image_errors": [],
                "_is_text_candidate": False,
            },
            # 2. Bài đăng phòng 1
            {
                "raw_text": (
                    "🌹 30 %12th                   Mã NVH401\n"
                    "🏠 Địa chỉ:  C03-18  KHU ĐẤU GIÁ MAN BỒI GỐC GĂNG\n"
                    "💸 Giá P101-3tr3\n"
                    "🎉studio\n🪜máy"
                ),
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
            },
            # 3. Video duration + chùm ảnh phòng 1
            {
                "raw_text": video_duration_text,
                "images": photos_room1,
                "image_errors": [],
                "_is_text_candidate": False,
            },
            # 4. Sticker mèo ngăn cách
            {
                "raw_text": cat_sticker,
                "images": [],
                "image_errors": [],
                "_is_text_candidate": False,
            },
            # 5. Bài đăng phòng 2
            {
                "raw_text": (
                    "🌹 30%12th                   Mã NVH401\n"
                    "🏠 Địa chỉ:  B21 KĐG Phú Lương - Hà Đông\n"
                    "💸 Giá P202,502-3tr6\n"
                    "🎉studio\n🪜máy"
                ),
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
            },
            # 6. Chùm ảnh phòng 2
            {
                "raw_text": "HD",
                "images": photos_room2,
                "image_errors": [],
                "_is_text_candidate": False,
            },
            # 7. Sticker mèo kết thúc
            {
                "raw_text": cat_sticker,
                "images": [],
                "image_errors": [],
                "_is_text_candidate": False,
            },
        ]

        paired, unmatched = zalo_collector._prepare_group_messages(
            "NGUỒN PHÒNG NV HOME", messages
        )

        self.assertEqual(len(paired), 2)
        self.assertEqual(paired[0]["images"], photos_room1)
        self.assertEqual(paired[1]["images"], photos_room2)
        self.assertEqual(unmatched, [])

    def test_nv_home_page_image_adjacency_gap_supports_many_photos(self):
        images = [
            {
                "url": f"https://zalo.example/nv_{i}.jpg",
                "path": f"nv_{i}.jpg",
                "source_text": "00:21\n/-strong\n/-heart",
                "source_bubble_index": 10,
            }
            for i in range(3)
        ]
        room_message = {
            "raw_text": "🌹 30% 12th Mã NVH401\n🏠 Địa chỉ: C03-18 Man Bồi",
            "images": [],
            "_bubble_index": 0,
        }
        bubble_records = [
            {
                "bubble_index": 0,
                "raw_text": room_message["raw_text"],
                "is_text_candidate": True,
            },
            {
                "bubble_index": 10,
                "raw_text": "00:21\n/-strong\n/-heart",
                "is_text_candidate": False,
            },
        ]

        unmatched = zalo_collector._pair_page_images_with_messages(
            "NGUỒN PHÒNG NV HOME",
            images,
            bubble_records,
            [room_message],
        )

        self.assertEqual(unmatched, [])
        self.assertEqual(len(room_message["images"]), 3)

    def test_star_homes_preceding_images_skips_out_of_stock_message(self):
        goose_sticker = "a\nNguyễn Thị Huệ\n/-strong\n/-heart"
        out_of_stock_text = (
            "@Nguyễn Thị Huệ Mã ST561\n"
            "🌹 20%\n"
            "💰 Trống 1 Phòng giá 4tr\n"
            "⛳️ Số 9 ngõ 78 Lê Thanh Nghị, đi bộ đi hết PHÒNG❌❌❌❌"
        )
        photos_st1019 = [
            {"url": f"https://zalo.example/st1019_{i}.jpg", "path": f"st1019_{i}.jpg"}
            for i in range(5)
        ]
        photos_st522 = [
            {"url": f"https://zalo.example/st522_{i}.jpg", "path": f"st522_{i}.jpg"}
            for i in range(6)
        ]

        # Mô phỏng luồng tin nhắn nhóm STAR HOMES 3 (Preceding images):
        # 1. Ảnh ST1019 gửi TRƯỚC
        # 2. Text ST1019 gửi SAU
        # 3. Sticker ngỗng
        # 4. Tin báo hết phòng ST561 (không có ảnh, là tin ignorable do hết phòng)
        # 5. Ảnh ST522 gửi TRƯỚC
        # 6. Text ST522 gửi SAU
        # 7. Sticker Duyệt
        messages = [
            # 1. Ảnh ST1019 gửi trước
            {
                "raw_text": "HD",
                "images": photos_st1019,
                "image_errors": [],
                "_is_text_candidate": False,
            },
            # 2. Tin text ST1019
            {
                "raw_text": (
                    "Mã ST1019\n🌹 30% 12th\n"
                    "🔥 KHAI TRƯƠNG TÒA MỚI – PHÁO ĐÀI LÁNG\n"
                    "📍 Địa chỉ: Ngõ 102/20 Pháo Đài Láng, Đống Đa, Hà Nội\n"
                    "⏰ Trống: Cả tòa\n👛 Giá phòng: 5tr5"
                ),
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
            },
            # 3. Sticker ngỗng
            {
                "raw_text": goose_sticker,
                "images": [],
                "image_errors": [],
                "_is_text_candidate": False,
            },
            # 4. Tin báo hết phòng ST561 (được nhận diện là ignorable message nên _is_text_candidate=False, không ảnh)
            {
                "raw_text": out_of_stock_text,
                "images": [],
                "image_errors": [],
                "_is_text_candidate": False,
            },
            # 5. Ảnh ST522 gửi trước
            {
                "raw_text": "HD",
                "images": photos_st522,
                "image_errors": [],
                "_is_text_candidate": False,
            },
            # 6. Tin text ST522
            {
                "raw_text": (
                    "MÃ ST522\n🌹 12m 25%\n"
                    "🏛 Địa chỉ: Số 49 Ngõ 33 Phú Mỹ - Nam Từ Liêm\n"
                    "⏰ 1/12 Trống\n$ GIÁ 6tr2\n"
                    "👉 Phòng 1N1K - 503"
                ),
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
            },
            # 7. Sticker ngỗng duyệt
            {
                "raw_text": goose_sticker,
                "images": [],
                "image_errors": [],
                "_is_text_candidate": False,
            },
        ]

        paired, unmatched = zalo_collector._prepare_group_messages(
            "STAR HOMES 3 - NGUỒN HÀNG", messages
        )

        self.assertEqual(len(paired), 2)
        self.assertEqual(paired[0]["images"], photos_st1019)
        self.assertIn("ST1019", paired[0]["raw_text"])
        self.assertEqual(paired[1]["images"], photos_st522)
        self.assertIn("ST522", paired[1]["raw_text"])
        self.assertEqual(unmatched, [])

    def test_3m_home_preceding_images_skips_full_room_quote_message(self):
        hamster_sticker = "a\nNgọc Ánh\n/-dạ\n/-heart"
        full_room_quote = (
            "Ngọc Ánh\n"
            "Mã A373 🌹 vừa 🏢 Địa chỉ : Ngõ 67 Thái Thịnh - Thịnh Quang - Đống Đa\n"
            "67 thái thịnh full"
        )
        photos_a332 = [
            {"url": f"https://zalo.example/a332_{i}.jpg", "path": f"a332_{i}.jpg"}
            for i in range(5)
        ]
        photos_a373 = [
            {"url": f"https://zalo.example/a373_{i}.jpg", "path": f"a373_{i}.jpg"}
            for i in range(4)
        ]

        messages = [
            # 1. Sticker hamster kết thúc tin cũ
            {
                "raw_text": hamster_sticker,
                "images": [],
                "image_errors": [],
                "_is_text_candidate": False,
            },
            # 2. Tin trích dẫn báo full phòng (không có ảnh, là tin ignorable do báo full)
            {
                "raw_text": full_room_quote,
                "images": [],
                "image_errors": [],
                "_is_text_candidate": False,
            },
            # 3. Chùm ảnh căn A332 gửi trước
            {
                "raw_text": "HD | 00:50",
                "images": photos_a332,
                "image_errors": [],
                "_is_text_candidate": False,
            },
            # 4. Tin text thông tin căn A332
            {
                "raw_text": (
                    "MÃ A332 🌹 40\n"
                    "🏠 Địa chỉ: 224/80 Hoàng Mai - Hoàng Mai\n"
                    "💰 Giá: 5tr2\n"
                    "1 phòng tầng4\n"
                    "👉 Thang máy\n👉 Phòng: 1 Ngủ 1 Bếp Riêng\n👉 Diện tích: 30m2"
                ),
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
            },
            # 5. Sticker kết bài A332
            {
                "raw_text": "a\nNgọc Ánh\n/-rose",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": False,
            },
            # 6. Chùm ảnh căn A373 gửi trước
            {
                "raw_text": "HD",
                "images": photos_a373,
                "image_errors": [],
                "_is_text_candidate": False,
            },
            # 7. Tin text thông tin căn A373
            {
                "raw_text": (
                    "Mã A373 🌷 20\n"
                    "🏢 Địa chỉ: Ngõ 67 Thái Thịnh - Đống Đa\n"
                    "💰 Giá: 3tr\n"
                    "Trống tầng 1"
                ),
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
            },
        ]

        paired, unmatched = zalo_collector._prepare_group_messages(
            "Nguồn hàng 3m home (04)", messages
        )

        self.assertEqual(len(paired), 2)
        self.assertEqual(paired[0]["images"], photos_a332)
        self.assertIn("A332", paired[0]["raw_text"])
        self.assertEqual(paired[1]["images"], photos_a373)
        self.assertIn("A373", paired[1]["raw_text"])
        self.assertEqual(unmatched, [])

    def test_lan_gau_home_following_images_skips_full_room_quote_message(self):
        full_room_quote = (
            "Lan Gấu\n"
            "Hh 40 Số 1 ngõ 132 Hoa Bằng, Cầu Giấy 👉 Thiết kế: 6 tầng - thang máy\n"
            "132 Hoa Bằng full P"
        )
        videos_xuan_dinh = [
            {"url": "https://zalo.example/xd_v1.mp4", "path": "xd_v1.mp4"},
            {"url": "https://zalo.example/xd_v2.mp4", "path": "xd_v2.mp4"},
        ]
        photos_xuan_dinh = [
            {"url": f"https://zalo.example/xd_{i}.jpg", "path": f"xd_{i}.jpg"}
            for i in range(4)
        ]
        photos_tran_cung = [
            {"url": f"https://zalo.example/tc_{i}.jpg", "path": f"tc_{i}.jpg"}
            for i in range(6)
        ]

        messages = [
            # 1. Tin trích dẫn báo full phòng '132 Hoa Bằng full P' (không ảnh, ignorable)
            {
                "raw_text": full_room_quote,
                "images": [],
                "image_errors": [],
                "_is_text_candidate": False,
            },
            # 2. Tin text bài đăng 205 Xuân Đỉnh (gửi trước)
            {
                "raw_text": (
                    "HH 40\n"
                    "🆘 TÒA MỚI 1N1K 205 Xuân Đỉnh - BẮC TỪ LIÊM\n"
                    "💵Giá 6 Triệu\n"
                    "✨nhà thang máy,mỗi tầng 2p tổng 9 phòng 1 ngủ 1 khách 40m2\n"
                    "❣️phòng ban công riêng,máy giặt riêng full nội thất"
                ),
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
            },
            # 3. Video theo sau 205 Xuân Đỉnh
            {
                "raw_text": "00:44",
                "images": videos_xuan_dinh[:1],
                "image_errors": [],
                "_is_text_candidate": False,
            },
            # 4. Video thứ 2 và ảnh theo sau 205 Xuân Đỉnh
            {
                "raw_text": "01:02",
                "images": videos_xuan_dinh[1:] + photos_xuan_dinh,
                "image_errors": [],
                "_is_text_candidate": False,
            },
            # 5. Tin text bài đăng 352 Trần Cung (gửi trước)
            {
                "raw_text": (
                    "Hh 40\n"
                    "🏠 Địa chỉ: nhà mặt phố 352 trần cung\n"
                    "💰 Giá: 6,8tr\n"
                    "🚩Mô tả: phòng 1n1k 36m2 có 3 cửa sổ ban công to thoáng\n"
                    "💥Nội thất: Giường, tủ quần áo, 2 điều hòa"
                ),
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
            },
            # 6. Chùm ảnh theo sau 352 Trần Cung
            {
                "raw_text": "HD",
                "images": photos_tran_cung,
                "image_errors": [],
                "_is_text_candidate": False,
            },
        ]

        paired, unmatched = zalo_collector._prepare_group_messages(
            "NGUỒN HÀNG - LAN GẤU HOME", messages
        )

        self.assertEqual(len(paired), 2)
        # Bài 205 Xuân Đỉnh nhận đủ video và ảnh gửi theo sau
        self.assertIn("205 Xuân Đỉnh", paired[0]["raw_text"])
        self.assertEqual(len(paired[0]["images"]), len(videos_xuan_dinh) + len(photos_xuan_dinh))
        # Bài 352 Trần Cung nhận đủ ảnh gửi theo sau
        self.assertIn("352 trần cung", paired[1]["raw_text"])
        self.assertEqual(paired[1]["images"], photos_tran_cung)
        # Không có tin báo full nào bị sót hoặc trở thành phòng rác
        self.assertEqual(unmatched, [])

    def test_diamond_homes_3_following_images_handles_multi_axis_and_call_to_action(self):
        call_to_action_quote = (
            "Bùi Thu Hằng\n"
            "🌹9th 40% ( Sales tự dẫn chốt +5% 🌹 ) Mã : Ts975 🏡 Địa chỉ : 122/97 Do Nha, Xuân Phương - Nam Từ Liêm\n"
            "Căn hộ mới Khai Trương 11pkk tại Do Nha. 25/11 ở được mọi người đẩy mạnh nhé ! @All"
        )
        photos_truc_01 = [
            {"url": f"https://zalo.example/t975_01_{i}.jpg", "path": f"t975_01_{i}.jpg"}
            for i in range(6)
        ]
        photos_truc_02 = [
            {"url": f"https://zalo.example/t975_02_{i}.jpg", "path": f"t975_02_{i}.jpg"}
            for i in range(6)
        ]

        messages = [
            # 1. Tin text chính Ts975 Do Nha
            {
                "raw_text": (
                    "🌹9th 40%\n"
                    "Mã : Ts975\n"
                    "🏡 Địa chỉ : 122/97 Do Nha, Xuân Phương - Nam Từ Liêm\n"
                    "⏰ 25/11 Trống : 11p\n"
                    "🎋 giá : Trục 01 - 3tr9\n"
                    "         Trục 02 - 3tr7\n"
                    "🎋 Phòng : Studio ( 25-27m2 )\n"
                    "🎋 Thang Máy"
                ),
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
            },
            # 2. Bubble tiêu đề Trục 01 (ngắn < 15 ký tự)
            {
                "raw_text": "Trục 01 - 3tr9",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": False,
            },
            # 3. Chùm ảnh Trục 01
            {
                "raw_text": "HD",
                "images": photos_truc_01,
                "image_errors": [],
                "_is_text_candidate": False,
            },
            # 4. Bubble tiêu đề Trục 02
            {
                "raw_text": "Trục 02 - 3tr7",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": False,
            },
            # 5. Chùm ảnh Trục 02
            {
                "raw_text": "HD",
                "images": photos_truc_02,
                "image_errors": [],
                "_is_text_candidate": False,
            },
            # 6. Tin hô hào đôn đốc chốt khách (Call-to-action quote reply)
            {
                "raw_text": call_to_action_quote,
                "images": [],
                "image_errors": [],
                "_is_text_candidate": False,
            },
        ]

        paired, unmatched = zalo_collector._prepare_group_messages(
            "diamond homes 3", messages
        )

        self.assertEqual(len(paired), 1)
        self.assertIn("Ts975", paired[0]["raw_text"])
        # Gom đủ ảnh của cả Trục 01 và Trục 02
        self.assertEqual(len(paired[0]["images"]), len(photos_truc_01) + len(photos_truc_02))
        self.assertEqual(unmatched, [])

    def test_333land_following_images_skips_master_lease_solicitation(self):
        thau_toa_text = (
            "Mình chuyên đi thầu những tòa ccmn, các bạn sale, các bạn hỏi chủ xem "
            "họ có cho thầu cả tòa k, nếu có thì xin số chủ cho mình, chốt được mình "
            "gửi tối thiểu 5 đến 20tr mỗi tòa. lh: 0965553832, https://zalo.me/g/lylxuui8cz00ixcegxhc"
        )
        photos_xuan_dinh = [
            {"url": f"https://zalo.example/xd_{i}.jpg", "path": f"xd_{i}.jpg"}
            for i in range(4)
        ]
        video_xuan_dinh = [
            {"url": "https://zalo.example/xd_v1.mp4", "path": "xd_v1.mp4"}
        ]
        photos_tran_cung = [
            {"url": f"https://zalo.example/tc_{i}.jpg", "path": f"tc_{i}.jpg"}
            for i in range(5)
        ]
        video_tran_cung = [
            {"url": "https://zalo.example/tc_v1.mp4", "path": "tc_v1.mp4"}
        ]

        messages = [
            # 1. Tin text bài đăng số 9 ngõ 205/59 Xuân Đỉnh
            {
                "raw_text": (
                    "Trang Min\n"
                    "🌹40% ( 12th) KHAI TRƯƠNG CCMN ĐANG HOÀN THIỆN GẦN XONG\n"
                    "🏠Địa chỉ: số 9 ngõ 205/59 xuân đỉnh\n"
                    "💰Giá: 4,5 tr\n"
                    "🚩Mô tả: phòng studio ban công to, cửa sổ thoáng\n"
                    "🚩Diện tích: 23m2"
                ),
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
            },
            # 2. Chùm ảnh và video theo sau bài Xuân Đỉnh
            {
                "raw_text": "HD",
                "images": photos_xuan_dinh,
                "image_errors": [],
                "_is_text_candidate": False,
            },
            {
                "raw_text": "00:38",
                "images": video_xuan_dinh,
                "image_errors": [],
                "_is_text_candidate": False,
            },
            # 3. Tin text bài đăng số 14, 117/15/1 Trần Cung
            {
                "raw_text": (
                    "Trang Min\n"
                    "🌹 40% - 🚀🚀 HÀNG CỰC HOT NHÀ MỚI TRẦN CUNG 🚀🚀\n"
                    "🏠Địa chỉ: Số 14, 117/15/1 Trần Cung\n"
                    "💰 Giá: Trục 05 : 4tr7"
                ),
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
            },
            # 4. Chùm ảnh và video theo sau bài Trần Cung
            {
                "raw_text": "HD",
                "images": photos_tran_cung,
                "image_errors": [],
                "_is_text_candidate": False,
            },
            {
                "raw_text": "00:22",
                "images": video_tran_cung,
                "image_errors": [],
                "_is_text_candidate": False,
            },
            # 5. Tin tìm thầu cả tòa (bị loại bỏ, _is_text_candidate = False, không ảnh)
            {
                "raw_text": thau_toa_text,
                "images": [],
                "image_errors": [],
                "_is_text_candidate": False,
            },
        ]

        paired, unmatched = zalo_collector._prepare_group_messages(
            "nguồn trọ 333land", messages
        )

        self.assertEqual(len(paired), 2)
        # Bài Xuân Đỉnh nhận đủ ảnh + video
        self.assertIn("xuân đỉnh", paired[0]["raw_text"])
        self.assertEqual(len(paired[0]["images"]), len(photos_xuan_dinh) + len(video_xuan_dinh))
        # Bài Trần Cung nhận đủ ảnh + video
        self.assertIn("Trần Cung", paired[1]["raw_text"])
        self.assertEqual(len(paired[1]["images"]), len(photos_tran_cung) + len(video_tran_cung))
        # Tin thầu tòa không bị ghép thành phòng và không có ảnh thừa
        self.assertEqual(unmatched, [])

    def test_following_images_does_not_absorb_photos_after_different_listing_or_price_board(self):
        """Đảm bảo dứt điểm: Khi có tin bảng giá hoặc tin bài đăng khác (dù không thành room)
        xen giữa, các ảnh gửi sau đó KHÔNG BAO GIỜ bị gom nhầm vào phòng trước."""
        photos_nguyen_ngoc_vu = [
            {"url": f"https://zalo.example/nnv_{i}.jpg", "path": f"nnv_{i}.jpg"}
            for i in range(4)
        ]
        photos_pham_van_dong = [
            {"url": f"https://zalo.example/pvd_{i}.jpg", "path": f"pvd_{i}.jpg"}
            for i in range(6)
        ]

        messages = [
            # 1. Tin phòng Nguyễn Ngọc Vũ (text candidate)
            {
                "raw_text": (
                    "Nguyễn Minh Trí\n"
                    "🎯 KHU NGUYỄN NGỌC VŨ📡📡\n"
                    "🏠 Địa chỉ: ngõ 219 Nguyễn Ngọc Vũ\n"
                    "💰 P301,402 – 4TR\n"
                    "👉 Phòng rộng 30m2"
                ),
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
            },
            # 2. Ảnh phòng Nguyễn Ngọc Vũ
            {
                "raw_text": "HD",
                "images": photos_nguyen_ngoc_vu,
                "image_errors": [],
                "_is_text_candidate": False,
            },
            # 3. Tin Bảng giá dịch vụ 191 Phạm Văn Đồng (không phải text candidate vì là bảng giá dịch vụ)
            {
                "raw_text": (
                    "🏡 BẢNG GIÁ DỊCH VỤ 191 PHẠM VĂN ĐỒNG\n"
                    "🍀 Không giới hạn người ở - giá phòng k đổi\n"
                    "🍀 Điện : 3.9k/ số\n"
                    "🍀 Nước : 35k/ khối"
                ),
                "images": [],
                "image_errors": [],
                "_is_text_candidate": False,
            },
            # 4. Chùm ảnh của Phạm Văn Đồng (gửi sau bảng giá)
            {
                "raw_text": "HD",
                "images": photos_pham_van_dong,
                "image_errors": [],
                "_is_text_candidate": False,
            },
        ]

        paired, unmatched = zalo_collector._prepare_group_messages(
            "333 HOUSING- TỔNG KHO PHÒNG TRỌ HN", messages
        )

        self.assertEqual(len(paired), 1)
        # Phòng Nguyễn Ngọc Vũ CHỈ được nhận đúng 4 ảnh của mình, TUYỆT ĐỐI không bị gom 6 ảnh của Phạm Văn Đồng!
        self.assertEqual(paired[0]["images"], photos_nguyen_ngoc_vu)
        # 6 ảnh của Phạm Văn Đồng được giữ lại an toàn trong unmatched để không bị thất lạc
        self.assertEqual(len(unmatched), 1)
        self.assertEqual(unmatched[0]["images"], photos_pham_van_dong)

    def test_does_not_skip_embedded_image_with_zero_dimensions(self):
        request_context = MagicMock()
        bubble = MagicMock()
        # Ảnh blob/embedded dù có width/height = 0 (do layout ẩn/chưa render) vẫn không bị bỏ qua
        dummy_jpg = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x01\x00H\x00H\x00\x00\xff\xdb\x00C\x00" + b"\x00" * 20
        bubble.evaluate.return_value = [
            {
                "src": "blob:https://chat.zalo.me/test-uuid-zero-dim",
                "width": 0,
                "height": 0,
                "embeddedDataUrl": "data:image/jpeg;base64," + base64.b64encode(dummy_jpg).decode("ascii"),
            }
        ]
        with tempfile.TemporaryDirectory() as temp_dir:
            image_dir = Path(temp_dir) / "data" / "zalo_images"
            with patch.object(zalo_collector, "IMAGE_DIR", image_dir):
                collector = zalo_collector.ZaloCollector.__new__(
                    zalo_collector.ZaloCollector
                )
                images, errors = collector._save_message_images(
                    request_context, bubble, "DIAMOND HOMES 3", "Tin cho thuê phòng"
                )
        self.assertEqual(len(images), 1)
        self.assertEqual(errors, [])

    def test_saves_all_images_from_multi_photo_album_bubble(self):
        request_context = MagicMock()
        bubble = MagicMock()
        dummy_jpg = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x01\x00H\x00H\x00\x00\xff\xdb\x00C\x00" + b"\x00" * 20
        encoded_data = "data:image/jpeg;base64," + base64.b64encode(dummy_jpg).decode("ascii")
        # Giả lập cụm 6 ảnh (album) như phòng 759 (DIAMOND HOMES 3)
        bubble.evaluate.return_value = [
            {"src": f"blob:https://chat.zalo.me/test-album-{i}", "width": 400, "height": 300, "embeddedDataUrl": encoded_data}
            for i in range(6)
        ]
        with tempfile.TemporaryDirectory() as temp_dir:
            image_dir = Path(temp_dir) / "data" / "zalo_images"
            with patch.object(zalo_collector, "IMAGE_DIR", image_dir):
                collector = zalo_collector.ZaloCollector.__new__(zalo_collector.ZaloCollector)
                images, errors = collector._save_message_images(
                    request_context, bubble, "DIAMOND HOMES 3", "Tin cho thuê phòng"
                )
        self.assertEqual(len(images), 6)
        self.assertEqual(errors, [])

    def test_margot_sub_room_captions_mp4_cards_and_sticker_flush(self):
        from datetime import datetime, timedelta
        from src.database import VIETNAM_TIMEZONE
        from src.zalo_pairing import _attach_following_images, _is_image_attachment_metadata

        self.assertTrue(_is_image_attachment_metadata("Trụ c 01.mp4 10.02 MB Tải về để xem lâu dài"))
        self.assertFalse(zalo_collector.ZaloCollector._is_boundary_non_candidate("― 5tr5: P102 (1 khách 1 ngủ, 35m2, tầng 1) 👇"))
        self.assertFalse(zalo_collector.ZaloCollector._is_boundary_non_candidate("184 Hoa Bằng - P 101: - 3tr3 -> 3tr2 vskk, ở luôn"))

        base = datetime(2026, 12, 13, 13, 1, 0, tzinfo=VIETNAM_TIMEZONE)
        # Kịch bản 1: 12 Phạm Văn Đồng + sticker + 261 Khâm Thiên (có nhãn phụ dài > 40 ký tự)
        pvd_photos = [{"path": f"pvd_{i}.jpg"} for i in range(4)]
        kt_photos = [{"path": f"kt_{i}.jpg"} for i in range(4)]
        messages = [
            {
                "group_name": "MARGOT REALTY - NGUỒN PHÒNG",
                "sender": "Trà My",
                "_sender_uid": "uid:999",
                "_msg_time": base,
                "raw_text": "Mã Q24 🌷 30% HĐ 12TH\n🏠 Địa chỉ: Số 8, Ngách 9, Ngõ 12 Phạm Văn Đồng\n💰 Giá: 3tr3",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
            },
            {
                "group_name": "MARGOT REALTY - NGUỒN PHÒNG",
                "sender": "Trà My",
                "_sender_uid": "uid:999",
                "_msg_time": base + timedelta(seconds=35),
                "raw_text": "",
                "images": pvd_photos,
                "image_errors": [],
                "_is_text_candidate": False,
            },
            {
                "group_name": "MARGOT REALTY - NGUỒN PHÒNG",
                "sender": "Trà My",
                "_sender_uid": "uid:999",
                "_msg_time": base + timedelta(seconds=60),
                "raw_text": "",
                "images": [],
                "image_errors": [],
                "_is_sticker_separator": True,
                "_is_boundary_only": True,
            },
            {
                "group_name": "MARGOT REALTY - NGUỒN PHÒNG",
                "sender": "Trà My",
                "_sender_uid": "uid:999",
                "_msg_time": base + timedelta(seconds=63),
                "raw_text": "Mã Q24 🌷 30% HĐ 12TH\n🏠 Địa chỉ: 261 Khâm Thiên\n💰 Giá: 3tr8",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
            },
            {
                "group_name": "MARGOT REALTY - NGUỒN PHÒNG",
                "sender": "Trà My",
                "_sender_uid": "uid:999",
                "_msg_time": base + timedelta(seconds=72),
                "raw_text": "261 Khâm Thiên: P101: 4tr2 -> 3tr8 - hạ giá ở luôn",
                "images": [],
                "image_errors": [],
                "_is_boundary_only": True,
            },
            {
                "group_name": "MARGOT REALTY - NGUỒN PHÒNG",
                "sender": "Trà My",
                "_sender_uid": "uid:999",
                "_msg_time": base + timedelta(seconds=75),
                "raw_text": "",
                "images": kt_photos,
                "image_errors": [],
                "_is_text_candidate": False,
            },
        ]
        paired, unmatched = _attach_following_images(messages, "MARGOT REALTY - NGUỒN PHÒNG")
        self.assertEqual(len(paired), 2)
        self.assertEqual([i["path"] for i in paired[0]["images"]], [i["path"] for i in pvd_photos])
        self.assertEqual([i["path"] for i in paired[1]["images"]], [i["path"] for i in kt_photos])
        self.assertEqual(unmatched, [])

        # Kịch bản 2: Ảnh mồ côi trước sticker KHÔNG được ghép ngược qua sticker sang phòng sau
        orphan_before_sticker = [{"path": f"orp_{i}.jpg"} for i in range(3)]
        msgs_orphan = [
            {
                "group_name": "MARGOT REALTY - NGUỒN PHÒNG",
                "sender": "Trà My",
                "_sender_uid": "uid:999",
                "_msg_time": base + timedelta(seconds=35),
                "raw_text": "",
                "images": orphan_before_sticker,
                "image_errors": [],
                "_is_text_candidate": False,
            },
            {
                "group_name": "MARGOT REALTY - NGUỒN PHÒNG",
                "sender": "Trà My",
                "_sender_uid": "uid:999",
                "_msg_time": base + timedelta(seconds=60),
                "raw_text": "",
                "images": [],
                "image_errors": [],
                "_is_sticker_separator": True,
                "_is_boundary_only": True,
            },
            {
                "group_name": "MARGOT REALTY - NGUỒN PHÒNG",
                "sender": "Trà My",
                "_sender_uid": "uid:999",
                "_msg_time": base + timedelta(seconds=63),
                "raw_text": "Mã Q24 🌷 30% HĐ 12TH\n🏠 Địa chỉ: 261 Khâm Thiên\n💰 Giá: 3tr8",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
            },
        ]
        paired2, unmatched2 = _attach_following_images(msgs_orphan, "MARGOT REALTY - NGUỒN PHÒNG")
        self.assertEqual(len(paired2), 1)
        self.assertEqual(paired2[0]["images"], [])
        self.assertEqual(len(unmatched2), 1)
        self.assertEqual([i["path"] for i in unmatched2[0]["images"]], [i["path"] for i in orphan_before_sticker])


class ZaloViewerHdCaptureTests(unittest.TestCase):
    def _make_mock_bubble(self, img_count=1):
        first_img = MagicMock()
        first_img.count.return_value = 1 if img_count > 0 else 0
        imgs_loc = MagicMock()
        imgs_loc.count.return_value = img_count
        imgs_loc.first = first_img
        bubble = MagicMock()
        bubble.locator.return_value = imgs_loc
        return bubble, first_img

    def test_capture_viewer_uses_camelcase_selectors_and_excludes_thumbs(self):
        collector = zalo_collector.ZaloCollector.__new__(zalo_collector.ZaloCollector)
        bubble, first_img = self._make_mock_bubble(img_count=1)

        viewer_root = MagicMock()
        viewer_root.count.return_value = 1
        viewer_root.evaluate.return_value = {
            "mainSrc": "blob:https://chat.zalo.me/hd-main-1",
            "mainId": "img-123-IMAGE_VIEWER",
            "natW": 1200,
            "natH": 1600,
            "complete": True,
            "thumbUrls": ["blob:https://chat.zalo.me/strip-thumb-1"],
            "hasVideo": False,
        }
        close_btn = MagicMock()
        close_btn.count.return_value = 1
        close_btn.is_visible.return_value = True

        seen_selectors = []

        def page_locator(sel):
            seen_selectors.append(sel)
            loc = MagicMock()
            if "close" in sel or "STR_CLOSE" in sel:
                loc.first = close_btn
            else:
                loc.first = viewer_root
            return loc

        page = MagicMock()
        page.request = MagicMock()
        page.locator.side_effect = page_locator

        hd_img = {
            "url": "",
            "source_url": "blob:https://chat.zalo.me/hd-main-1",
            "path": "data/zalo_images/hd_1.jpg",
        }
        thumb_img = {
            "url": "",
            "source_url": "blob:https://chat.zalo.me/strip-thumb-1",
            "path": "data/zalo_images/thumb_1.jpg",
        }

        with patch.object(
            collector,
            "_save_message_images",
            return_value=([thumb_img, hd_img], []),
        ) as save_mock, patch.object(collector, "_wait_page_ms"):
            imgs, errs = collector._capture_viewer_hd_images(
                page=page,
                v_bubble=bubble,
                group_name="NHÓM TEST",
                v_text="Tin phòng",
                expected_count=1,
                video_count=0,
                max_room_imgs=12,
                viewer_seen_img_hashes=set(),
                own_bubble_hashes=set(),
            )

        self.assertEqual(errs, [])
        self.assertEqual(imgs, [hd_img])
        first_img.click.assert_called_once()
        waited_sel = page.wait_for_selector.call_args.args[0]
        self.assertIn(".imageShowMainImage img", waited_sel)
        self.assertIn("img[id$='-IMAGE_VIEWER']", waited_sel)
        self.assertIn(".imageShow", waited_sel)
        root_sel = seen_selectors[0]
        self.assertNotIn(".image-show__thumb", root_sel)
        self.assertIn(".photo-player-container__photo", root_sel)
        self.assertEqual(
            save_mock.call_args.kwargs.get("exclude_urls"),
            {"blob:https://chat.zalo.me/strip-thumb-1"},
        )
        page.keyboard.press.assert_any_call("Escape")
        close_btn.click.assert_called_once()

    def test_capture_viewer_allows_own_bubble_hash_without_false_boundary(self):
        collector = zalo_collector.ZaloCollector.__new__(zalo_collector.ZaloCollector)
        bubble, _ = self._make_mock_bubble(img_count=1)

        viewer_root = MagicMock()
        viewer_root.count.return_value = 1
        viewer_root.evaluate.return_value = {
            "mainSrc": "blob:https://chat.zalo.me/same-small-img",
            "mainId": "img-999-IMAGE_VIEWER",
            "natW": 600,
            "natH": 800,
            "complete": True,
            "thumbUrls": [],
            "hasVideo": False,
        }
        close_btn = MagicMock()
        close_btn.count.return_value = 0

        def page_locator(sel):
            loc = MagicMock()
            loc.first = close_btn if "STR_CLOSE" in sel else viewer_root
            return loc

        page = MagicMock()
        page.request = MagicMock()
        page.locator.side_effect = page_locator

        same_hash = "a" * 64
        same_img = {
            "url": "",
            "source_url": "blob:https://chat.zalo.me/same-small-img",
            "path": f"data/zalo_images/{same_hash}.jpg",
        }
        viewer_seen = {same_hash}

        with patch.object(
            collector, "_save_message_images", return_value=([same_img], [])
        ), patch.object(collector, "_wait_page_ms"):
            imgs, errs = collector._capture_viewer_hd_images(
                page=page,
                v_bubble=bubble,
                group_name="NHÓM TEST",
                v_text="Ảnh nhỏ gốc",
                expected_count=1,
                video_count=0,
                max_room_imgs=12,
                viewer_seen_img_hashes=viewer_seen,
                own_bubble_hashes={same_hash},
            )

        self.assertEqual(errs, [])
        self.assertEqual(imgs, [same_img])

    def test_capture_viewer_stops_on_foreign_seen_hash(self):
        collector = zalo_collector.ZaloCollector.__new__(zalo_collector.ZaloCollector)
        bubble, _ = self._make_mock_bubble(img_count=1)

        viewer_root = MagicMock()
        viewer_root.count.return_value = 1
        viewer_root.evaluate.side_effect = [
            {
                "mainSrc": "blob:https://chat.zalo.me/hd-own",
                "mainId": "img-1-IMAGE_VIEWER",
                "natW": 1200,
                "natH": 1600,
                "complete": True,
                "thumbUrls": [],
                "hasVideo": False,
            },
            {
                "mainSrc": "blob:https://chat.zalo.me/hd-other-room",
                "mainId": "img-2-IMAGE_VIEWER",
                "natW": 1200,
                "natH": 1600,
                "complete": True,
                "thumbUrls": [],
                "hasVideo": False,
            },
        ]
        close_btn = MagicMock()
        close_btn.count.return_value = 0

        def page_locator(sel):
            loc = MagicMock()
            loc.first = close_btn if "STR_CLOSE" in sel else viewer_root
            return loc

        page = MagicMock()
        page.request = MagicMock()
        page.locator.side_effect = page_locator

        own_img = {"url": "", "source_url": "blob:https://chat.zalo.me/hd-own", "path": f"data/zalo_images/{'b' * 64}.jpg"}
        foreign_hash = "c" * 64
        foreign_img = {"url": "", "source_url": "blob:https://chat.zalo.me/hd-other-room", "path": f"data/zalo_images/{foreign_hash}.jpg"}

        with patch.object(
            collector,
            "_save_message_images",
            side_effect=[([own_img], []), ([foreign_img], [])],
        ), patch.object(collector, "_wait_page_ms"):
            imgs, errs = collector._capture_viewer_hd_images(
                page=page,
                v_bubble=bubble,
                group_name="NHÓM TEST",
                v_text="Tin phòng",
                expected_count=2,
                video_count=0,
                max_room_imgs=12,
                viewer_seen_img_hashes={foreign_hash},
                own_bubble_hashes=set(),
            )

        self.assertEqual(errs, [])
        self.assertEqual(imgs, [own_img])

    def test_capture_viewer_returns_empty_on_open_failure_so_fallback_survives(self):
        collector = zalo_collector.ZaloCollector.__new__(zalo_collector.ZaloCollector)
        bubble, first_img = self._make_mock_bubble(img_count=1)
        first_img.click.side_effect = TimeoutError("click timed out")

        page = MagicMock()
        with patch.object(collector, "_wait_page_ms"):
            imgs, errs = collector._capture_viewer_hd_images(
                page=page,
                v_bubble=bubble,
                group_name="NHÓM TEST",
                v_text="Tin phòng",
                expected_count=1,
                video_count=0,
                max_room_imgs=12,
                viewer_seen_img_hashes=set(),
                own_bubble_hashes={"d" * 64},
            )

        self.assertEqual(imgs, [])
        self.assertEqual(errs, [])

    def test_capture_viewer_skips_video_tile_when_opening_album(self):
        collector = zalo_collector.ZaloCollector.__new__(zalo_collector.ZaloCollector)
        video_tile_img = MagicMock()
        video_tile_img.count.return_value = 1
        photo_tile_img = MagicMock()
        photo_tile_img.count.return_value = 1

        imgs_loc = MagicMock()
        imgs_loc.count.return_value = 2
        imgs_loc.first = video_tile_img
        imgs_loc.nth.side_effect = lambda idx: photo_tile_img if idx == 1 else video_tile_img

        bubble = MagicMock()
        bubble.locator.return_value = imgs_loc
        bubble.evaluate.return_value = 1  # tile 0 là video, tile 1 là ảnh thật

        viewer_root = MagicMock()
        viewer_root.count.return_value = 1
        viewer_root.evaluate.return_value = {
            "mainSrc": "blob:https://chat.zalo.me/hd-photo-1",
            "mainId": "img-101-IMAGE_VIEWER",
            "natW": 1920,
            "natH": 2560,
            "complete": True,
            "thumbUrls": [],
            "hasVideo": False,
        }
        close_btn = MagicMock()
        close_btn.count.return_value = 0

        def page_locator(sel):
            loc = MagicMock()
            loc.first = close_btn if "STR_CLOSE" in sel else viewer_root
            return loc

        page = MagicMock()
        page.request = MagicMock()
        page.locator.side_effect = page_locator
        page.evaluate.return_value = False

        hd_img = {
            "url": "",
            "source_url": "blob:https://chat.zalo.me/hd-photo-1",
            "path": f"data/zalo_images/{'e' * 64}.jpg",
        }
        with patch.object(
            collector, "_save_message_images", return_value=([hd_img], [])
        ), patch.object(collector, "_wait_page_ms"):
            imgs, errs = collector._capture_viewer_hd_images(
                page=page,
                v_bubble=bubble,
                group_name="NHÓM TEST",
                v_text="Album có video đầu",
                expected_count=1,
                video_count=1,
                max_room_imgs=12,
                viewer_seen_img_hashes=set(),
                own_bubble_hashes=set(),
            )

        self.assertEqual(errs, [])
        self.assertEqual(imgs, [hd_img])
        photo_tile_img.click.assert_called_once()
        video_tile_img.click.assert_not_called()

    def test_capture_viewer_skips_video_slide_with_poster_and_continues_to_hd_photos(self):
        collector = zalo_collector.ZaloCollector.__new__(zalo_collector.ZaloCollector)
        bubble, _ = self._make_mock_bubble(img_count=1)

        viewer_root = MagicMock()
        viewer_root.count.return_value = 1
        viewer_root.evaluate.side_effect = [
            # Slide 0: video có kèm ảnh poster 720x1280
            {
                "mainSrc": "blob:https://chat.zalo.me/video-poster",
                "mainId": "vid-poster-IMAGE_VIEWER",
                "natW": 720,
                "natH": 1280,
                "complete": True,
                "thumbUrls": [],
                "hasVideo": True,
            },
            # Slide 1: ảnh HD thật sau khi bấm Next qua video
            {
                "mainSrc": "blob:https://chat.zalo.me/hd-after-video",
                "mainId": "img-202-IMAGE_VIEWER",
                "natW": 2560,
                "natH": 1920,
                "complete": True,
                "thumbUrls": [],
                "hasVideo": False,
            },
        ]
        close_btn = MagicMock()
        close_btn.count.return_value = 0

        def page_locator(sel):
            loc = MagicMock()
            loc.first = close_btn if "STR_CLOSE" in sel else viewer_root
            return loc

        page = MagicMock()
        page.request = MagicMock()
        page.locator.side_effect = page_locator
        # Giả lập bấm được nút Next khi gặp video
        page.evaluate.return_value = True

        hd_img = {
            "url": "",
            "source_url": "blob:https://chat.zalo.me/hd-after-video",
            "path": f"data/zalo_images/{'f' * 64}.jpg",
        }
        with patch.object(
            collector, "_save_message_images", return_value=([hd_img], [])
        ), patch.object(collector, "_wait_page_ms"):
            imgs, errs = collector._capture_viewer_hd_images(
                page=page,
                v_bubble=bubble,
                group_name="NHÓM TEST",
                v_text="Album có video giữa",
                expected_count=1,
                video_count=0,
                max_room_imgs=12,
                viewer_seen_img_hashes=set(),
                own_bubble_hashes=set(),
            )

        self.assertEqual(errs, [])
        self.assertEqual(imgs, [hd_img])
        # Đã ưu tiên gọi nút Next (prefer_button=True) để vượt qua slide video
        self.assertTrue(
            any(call.args and len(call.args) >= 2 and call.args[1] is True for call in page.evaluate.call_args_list)
        )

    def test_capture_viewer_waits_multi_poll_for_preview_to_hd_upgrade_across_slides(self):
        collector = zalo_collector.ZaloCollector.__new__(zalo_collector.ZaloCollector)
        bubble, _ = self._make_mock_bubble(img_count=1)

        viewer_root = MagicMock()
        viewer_root.count.return_value = 1
        # Slide 0: trả preview 827x620 trong 4 lần poll (~320ms), lần thứ 5 nâng lên 2560x1920 HD
        # Slide 1: trả preview 828x620 trong 5 lần poll (~400ms), lần thứ 6 nâng lên 2560x1920 HD
        slide0_preview = {
            "mainSrc": "blob:https://chat.zalo.me/preview-0",
            "mainId": "img-0-IMAGE_VIEWER",
            "natW": 827,
            "natH": 620,
            "complete": True,
            "thumbUrls": [],
            "hasVideo": False,
        }
        slide0_hd = {
            "mainSrc": "blob:https://chat.zalo.me/hd-0",
            "mainId": "img-0-IMAGE_VIEWER",
            "natW": 2560,
            "natH": 1920,
            "complete": True,
            "thumbUrls": [],
            "hasVideo": False,
        }
        slide1_preview = {
            "mainSrc": "blob:https://chat.zalo.me/preview-1",
            "mainId": "img-1-IMAGE_VIEWER",
            "natW": 828,
            "natH": 620,
            "complete": True,
            "thumbUrls": [],
            "hasVideo": False,
        }
        slide1_hd = {
            "mainSrc": "blob:https://chat.zalo.me/hd-1",
            "mainId": "img-1-IMAGE_VIEWER",
            "natW": 2560,
            "natH": 1920,
            "complete": True,
            "thumbUrls": [],
            "hasVideo": False,
        }
        viewer_root.evaluate.side_effect = [
            slide0_preview,
            slide0_preview,
            slide0_preview,
            slide0_preview,
            slide0_hd,
            slide1_preview,
            slide1_preview,
            slide1_preview,
            slide1_preview,
            slide1_preview,
            slide1_hd,
        ]
        close_btn = MagicMock()
        close_btn.count.return_value = 0

        def page_locator(sel):
            loc = MagicMock()
            loc.first = close_btn if "STR_CLOSE" in sel else viewer_root
            return loc

        page = MagicMock()
        page.request = MagicMock()
        page.locator.side_effect = page_locator
        page.evaluate.return_value = False

        hd_img_0 = {
            "url": "",
            "source_url": "blob:https://chat.zalo.me/hd-0",
            "path": f"data/zalo_images/{'1' * 64}.jpg",
        }
        hd_img_1 = {
            "url": "",
            "source_url": "blob:https://chat.zalo.me/hd-1",
            "path": f"data/zalo_images/{'2' * 64}.jpg",
        }
        with patch.object(
            collector,
            "_save_message_images",
            side_effect=[([hd_img_0], []), ([hd_img_1], [])],
        ), patch.object(collector, "_wait_page_ms"):
            imgs, errs = collector._capture_viewer_hd_images(
                page=page,
                v_bubble=bubble,
                group_name="NHÓM TEST",
                v_text="Album nâng HD chậm",
                expected_count=2,
                video_count=0,
                max_room_imgs=12,
                viewer_seen_img_hashes=set(),
                own_bubble_hashes=set(),
            )

        self.assertEqual(errs, [])
        self.assertEqual(imgs, [hd_img_0, hd_img_1])
        self.assertEqual(viewer_root.evaluate.call_count, 11)

    def test_scan_replaces_lowres_thumbnails_with_viewer_hd_images(self):
        collector = zalo_collector.ZaloCollector.__new__(zalo_collector.ZaloCollector)
        collector.headless = True

        lowres_img = {"url": "", "source_url": "blob:low", "path": "data/zalo_images/low_1.jpg"}
        hd_img = {"url": "", "source_url": "blob:hd", "path": "data/zalo_images/hd_1.jpg"}

        # Simulate a minimal end-to-end scan_group_messages run with 1 photo bubble
        fake_page = MagicMock()
        fake_page.url = "https://chat.zalo.me"
        fake_page.is_closed.return_value = False
        fake_page.request = MagicMock()

        def fake_evaluate(script, *args):
            if "querySelectorAll" in script and "bb_msg_id_" in script and "albumTileCount" in script:
                return [
                    {
                        "uid": "bb_msg_id_1796545118527",
                        "qid": "1796545118527",
                        "frameId": "",
                        "domId": "bb_msg_id_1796545118527",
                        "rawText": "",
                        "sender": "Người bán",
                        "senderUid": "uid:1",
                        "timeStr": "12:00",
                        "hasMedia": True,
                        "hasSticker": False,
                        "hasPlusOverlay": False,
                        "plusCount": 0,
                        "albumTileCount": 1,
                        "videoCount": 0,
                        "groupedWithPrev": False,
                        "isRecalled": False,
                        "scanUid": "s1",
                        "dateLabel": "",
                        "cliMsgId": "1796545118527",
                    }
                ]
            if "scrollHeight" in script:
                return {"scrollTop": 0, "scrollHeight": 100, "clientHeight": 800}
            return None

        fake_page.evaluate.side_effect = fake_evaluate

        bubble_loc = MagicMock()
        bubble_loc.count.return_value = 1
        bubble_loc.inner_text.return_value = ""
        fake_locator_obj = MagicMock()
        fake_locator_obj.count.return_value = 1
        fake_locator_obj.is_visible.return_value = True
        fake_locator_obj.first = bubble_loc
        fake_locator_obj.bounding_box.return_value = {"x": 0, "y": 0, "width": 500, "height": 500}
        fake_page.locator.return_value = fake_locator_obj

        fake_ctx = MagicMock()
        fake_ctx.pages = [fake_page]
        fake_pw = MagicMock()
        fake_pw.__enter__.return_value = fake_pw
        fake_pw.__exit__.return_value = False

        unmatched_captured = []
        with patch("playwright.sync_api.sync_playwright", return_value=fake_pw), \
             patch.object(collector, "_get_browser_context", return_value=fake_ctx), \
             patch.object(collector, "_dismiss_popups"), \
             patch.object(collector, "_wait_page_ms"), \
             patch.object(zalo_collector, "_click_exact_group", return_value=True), \
             patch.object(zalo_collector, "load_config", return_value={"zalo_hd_images": True}), \
             patch.object(zalo_collector, "get_existing_message_hashes", return_value=set()), \
             patch.object(zalo_collector, "get_existing_cli_msg_ids", return_value=set()), \
             patch.object(zalo_collector, "get_existing_room_image_hashes", return_value=set()), \
             patch.object(zalo_collector, "get_last_scan_time", return_value=None), \
             patch.object(zalo_collector, "set_last_scan_time"), \
             patch.object(collector, "_save_message_images", return_value=([lowres_img], [])), \
             patch.object(collector, "_capture_viewer_hd_images", return_value=([hd_img], [])):
            collector.scan_group_messages(
                target_groups=["NHÓM TEST"],
                max_messages_per_group=5,
                on_unmatched_images=lambda m: unmatched_captured.append(m),
                skip_existing=False,
            )

        self.assertTrue(unmatched_captured, "Expected unmatched photo message to be emitted")
        all_paths = [
            im["path"]
            for m in unmatched_captured
            for im in m.get("images", [])
        ]
        self.assertEqual(all_paths, ["data/zalo_images/hd_1.jpg"])

    def _create_hd_and_thumb_pair(self, tmp_dir: Path, seed: int):
        from PIL import Image, ImageDraw

        hd_img = Image.new("RGB", (600, 800), color=(40 + (seed * 37) % 180, 90, 140))
        draw = ImageDraw.Draw(hd_img)
        draw.rectangle(
            [40 + seed * 30, 60 + seed * 25, 320 + seed * 20, 480 + seed * 20],
            fill=(220, 180 - (seed * 23) % 120, 60 + (seed * 41) % 150),
        )
        draw.ellipse(
            [120, 200 + seed * 40, 500, 700],
            fill=(30 + (seed * 53) % 170, 200, 90 + (seed * 29) % 140),
        )
        hd_path = tmp_dir / f"hd_{seed}.jpg"
        hd_img.save(hd_path, format="JPEG", quality=95)

        thumb_img = hd_img.resize((240, 320), Image.Resampling.LANCZOS)
        thumb_path = tmp_dir / f"thumb_{seed}.jpg"
        thumb_img.save(thumb_path, format="JPEG", quality=78)
        return str(hd_path), str(thumb_path)

    def test_dedupe_images_removes_lowres_thumbnail_duplicate_and_keeps_hd(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            hd1, th1 = self._create_hd_and_thumb_pair(tmp_dir, 1)
            hd2, th2 = self._create_hd_and_thumb_pair(tmp_dir, 2)

            # Case 1: HD trước, thumbnail sau (như lỗi room 406: 6 HD + 6 thumb = 12)
            deduped_hd_first = zalo_pairing._dedupe_images(
                [
                    {"path": hd1, "source_url": "blob:hd1"},
                    {"path": hd2, "source_url": "blob:hd2"},
                    {"path": th1, "source_url": "blob:th1"},
                    {"path": th2, "source_url": "blob:th2"},
                ],
                max_images=12,
            )
            self.assertEqual([im["path"] for im in deduped_hd_first], [hd1, hd2])

            # Case 2: Thumbnail trước, HD sau -> phải nâng cấp in-place lên bản HD
            deduped_thumb_first = zalo_pairing._dedupe_images(
                [
                    {"path": th1, "source_url": "blob:th1"},
                    {"path": th2, "source_url": "blob:th2"},
                    {"path": hd1, "source_url": "blob:hd1"},
                    {"path": hd2, "source_url": "blob:hd2"},
                ],
                max_images=2,
            )
            self.assertEqual([im["path"] for im in deduped_thumb_first], [hd1, hd2])

    def test_scan_does_not_reattach_replaced_thumbnails_during_page_fallback(self):
        collector = zalo_collector.ZaloCollector.__new__(zalo_collector.ZaloCollector)
        collector.headless = True

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            hd_path, thumb_path = self._create_hd_and_thumb_pair(tmp_dir, 3)

            lowres_img = {
                "url": "",
                "source_url": "blob:https://chat.zalo.me/thumb-orig-1",
                "path": thumb_path,
            }
            hd_img = {
                "url": "",
                "source_url": "blob:https://chat.zalo.me/hd-viewer-1",
                "path": hd_path,
            }
            # Mô phỏng page_fallback thấy lại đúng ảnh thumbnail với source_bubble_key của bubble cũ
            page_fallback_thumb = {
                "url": "",
                "source_url": "blob:https://chat.zalo.me/thumb-orig-1",
                "path": thumb_path,
                "source_text": "",
                "source_bubble_key": "bb_msg_id_1797925250512",
            }

            fake_page = MagicMock()
            fake_page.url = "https://chat.zalo.me"
            fake_page.is_closed.return_value = False
            fake_page.request = MagicMock()

            def fake_evaluate(script, *args):
                if "querySelectorAll" in script and "bb_msg_id_" in script and "albumTileCount" in script:
                    return [
                        {
                            "uid": "bb_msg_id_1797925250512",
                            "qid": "1797925250512",
                            "frameId": "",
                            "domId": "bb_msg_id_1797925250512",
                            "rawText": "",
                            "nonQuoteText": "",
                            "sender": "Nguyễn Hải Yến",
                            "senderUid": "2831448971144118899",
                            "domTime": "14:40",
                            "hasMedia": True,
                            "hasSticker": False,
                            "hasPlusOverlay": False,
                            "plusCount": 0,
                            "albumTileCount": 1,
                            "videoCount": 0,
                            "groupedWithPrev": False,
                            "isRecalled": False,
                            "scanUid": "s_media",
                            "dateLabel": "",
                            "inViewport": True,
                            "inScanBand": True,
                            "allImgsReady": True,
                            "imgSrcs": ["blob:https://chat.zalo.me/thumb-orig-1"],
                        },
                        {
                            "uid": "bb_msg_id_1797925286901",
                            "qid": "1797925286901",
                            "frameId": "",
                            "domId": "bb_msg_id_1797925286901",
                            "rawText": "Mã : ST509\nĐịa chỉ : Số 20 Ngõ 67 Yên Hòa, Cầu Giấy\nGiá : 4tr1\nFull đồ",
                            "nonQuoteText": "Mã : ST509\nĐịa chỉ : Số 20 Ngõ 67 Yên Hòa, Cầu Giấy\nGiá : 4tr1\nFull đồ",
                            "sender": "Nguyễn Hải Yến",
                            "senderUid": "2831448971144118899",
                            "domTime": "14:41",
                            "hasMedia": False,
                            "hasSticker": False,
                            "hasPlusOverlay": False,
                            "plusCount": 0,
                            "albumTileCount": 0,
                            "videoCount": 0,
                            "groupedWithPrev": True,
                            "isRecalled": False,
                            "scanUid": "s_text",
                            "dateLabel": "",
                            "inViewport": True,
                            "inScanBand": True,
                            "allImgsReady": True,
                            "imgSrcs": [],
                        },
                        {
                            # Một bài đăng khác không có ảnh để buộc kích hoạt needs_page_fallback = True
                            "uid": "bb_msg_id_1797925399999",
                            "qid": "1797925399999",
                            "frameId": "",
                            "domId": "bb_msg_id_1797925399999",
                            "rawText": "Mã : ST999\nĐịa chỉ : Số 18 Ngõ 277 Quan Hoa, Cầu Giấy\nGiá : 4tr5\nFull đồ",
                            "nonQuoteText": "Mã : ST999\nĐịa chỉ : Số 18 Ngõ 277 Quan Hoa, Cầu Giấy\nGiá : 4tr5\nFull đồ",
                            "sender": "Nguyễn Hải Yến",
                            "senderUid": "2831448971144118899",
                            "domTime": "14:45",
                            "hasMedia": False,
                            "hasSticker": False,
                            "hasPlusOverlay": False,
                            "plusCount": 0,
                            "albumTileCount": 0,
                            "videoCount": 0,
                            "groupedWithPrev": False,
                            "isRecalled": False,
                            "scanUid": "s_empty",
                            "dateLabel": "",
                            "inViewport": True,
                            "inScanBand": True,
                            "allImgsReady": True,
                            "imgSrcs": [],
                        },
                    ]
                if "scrollHeight" in script:
                    return {"scrollTop": 0, "scrollHeight": 100, "clientHeight": 800}
                return None

            fake_page.evaluate.side_effect = fake_evaluate

            bubble_loc = MagicMock()
            bubble_loc.count.return_value = 1
            bubble_loc.inner_text.return_value = ""
            bubble_loc.is_visible.return_value = True
            bubble_loc.evaluate.return_value = True
            fake_locator_obj = MagicMock()
            fake_locator_obj.count.return_value = 3
            fake_locator_obj.is_visible.return_value = True
            fake_locator_obj.first = bubble_loc
            fake_locator_obj.all.return_value = [bubble_loc, bubble_loc, bubble_loc]
            fake_locator_obj.bounding_box.return_value = {"x": 0, "y": 0, "width": 500, "height": 500}
            fake_page.locator.return_value = fake_locator_obj

            fake_ctx = MagicMock()
            fake_ctx.pages = [fake_page]
            fake_pw = MagicMock()
            fake_pw.__enter__.return_value = fake_pw
            fake_pw.__exit__.return_value = False

            seen_exclude_urls = []

            def fake_save_images(req, scope, grp, txt, exclude_urls=None, include_context=False):
                if include_context:
                    seen_exclude_urls.append(set(exclude_urls or set()))
                    return ([dict(page_fallback_thumb)], [])
                return ([dict(lowres_img)], [])

            emitted = []
            with patch("playwright.sync_api.sync_playwright", return_value=fake_pw), \
                 patch.object(collector, "_get_browser_context", return_value=fake_ctx), \
                 patch.object(collector, "_dismiss_popups"), \
                 patch.object(collector, "_wait_page_ms"), \
                 patch.object(zalo_collector, "_click_exact_group", return_value=True), \
                 patch.object(zalo_collector, "load_config", return_value={"zalo_hd_images": True}), \
                 patch.object(zalo_collector, "get_existing_message_hashes", return_value=set()), \
                 patch.object(zalo_collector, "get_existing_cli_msg_ids", return_value=set()), \
                 patch.object(zalo_collector, "get_existing_room_image_hashes", return_value=set()), \
                 patch.object(zalo_collector, "get_last_scan_time", return_value=None), \
                 patch.object(zalo_collector, "set_last_scan_time"), \
                 patch.object(collector, "_save_message_images", side_effect=fake_save_images), \
                 patch.object(collector, "_capture_viewer_hd_images", return_value=([dict(hd_img)], [])):
                collector.scan_group_messages(
                    target_groups=["STAR HOMES 3 - NGUỒN HÀNG"],
                    max_messages_per_group=5,
                    on_message=lambda m: emitted.append(m),
                    skip_existing=False,
                )

            self.assertTrue(seen_exclude_urls, "Expected page_fallback to run because ST999 has no images")
            self.assertIn(
                "blob:https://chat.zalo.me/thumb-orig-1",
                seen_exclude_urls[0],
                "Replaced thumbnail blob URL must be excluded from page fallback scan",
            )
            st509 = next((m for m in emitted if "ST509" in m.get("raw_text", "")), None)
            self.assertIsNotNone(st509)
            self.assertEqual([im["path"] for im in st509["images"]], [hd_path])

    def test_merge_raw_message_images_upgrades_thumbnails_to_hd_without_doubling(self):
        from src import database

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            hd_path, thumb_path = self._create_hd_and_thumb_pair(tmp_dir, 4)
            test_db = tmp_dir / "test_merge.db"
            orig_db_path = database.DB_PATH
            try:
                database.DB_PATH = test_db
                database.init_db()
                raw_text = "Mã ST509\nĐịa chỉ: Số 20 Ngõ 67 Yên Hòa\nGiá 4tr1"
                raw_id = database.insert_raw_message(
                    "STAR HOMES 3 - NGUỒN HÀNG",
                    "Nguyễn Hải Yến",
                    raw_text,
                    images=[{"url": "", "path": thumb_path, "source_url": "blob:th"}],
                    cli_msg_id="1797925286901",
                )
                room_id = database.insert_room(
                    raw_id,
                    "STAR HOMES 3 - NGUỒN HÀNG",
                    {
                        "title": "Test",
                        "price": "4.1 triệu",
                        "address": "Số 20 Ngõ 67 Yên Hòa",
                        "original_text": raw_text,
                        "images": [{"url": "", "path": thumb_path, "source_url": "blob:th"}],
                    },
                )
                database.merge_raw_message_images(
                    "STAR HOMES 3 - NGUỒN HÀNG",
                    raw_text,
                    images=[{"url": "", "path": hd_path, "source_url": "blob:hd"}],
                    cli_msg_id="1797925286901",
                )
                room = database.get_room_by_id(room_id)
                self.assertEqual([im["path"] for im in room["images"]], [hd_path])
            finally:
                database.DB_PATH = orig_db_path


if __name__ == "__main__":
    unittest.main()
