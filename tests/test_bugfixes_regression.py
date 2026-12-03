import sys
import types
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

from src.database import VIETNAM_TIMEZONE, compute_hash
from src.local_processor import (
    LocalProcessor,
    is_out_of_stock_message,
    parse_zalo_message_time,
)
from src.zalo_collector import ZaloCollector, _pair_page_images_with_messages, _prepare_group_messages


class BugfixRegressionTests(unittest.TestCase):
    def test_text_only_room_does_not_absorb_images_across_boundary_sender_or_time(self):
        t0 = datetime(2026, 12, 2, 22, 0, tzinfo=VIETNAM_TIMEZONE)
        # 1. Phòng A (chỉ có chữ, không ảnh) -> tiếp theo là tin ranh giới -> rồi ảnh phòng khác
        messages_boundary = [
            {
                "group_name": "NEW HOMES 03 🏡",
                "sender": "Sale A",
                "raw_text": "Mã NH2425\nĐịa chỉ: Số 10 Ngõ 68 Cầu Giấy\nGiá 4tr2",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
                "_msg_time": t0,
            },
            {
                "_is_boundary_only": True,
                "raw_text": "Mã NH2424\nĐịa chỉ: Ngõ 100 Trần Duy Hưng\nGiá 5tr",
                "sender": "Sale A",
                "_msg_time": t0 + timedelta(seconds=20),
            },
            {
                "group_name": "NEW HOMES 03 🏡",
                "sender": "Sale A",
                "raw_text": "HD",
                "images": [{"url": "https://zalo.example/other.jpg", "path": "other.jpg"}],
                "image_errors": [],
                "_is_text_candidate": False,
                "_msg_time": t0 + timedelta(seconds=30),
            },
        ]
        paired, unmatched = _prepare_group_messages("NEW HOMES 03 🏡", messages_boundary)
        self.assertEqual(len(paired), 1)
        self.assertEqual(paired[0]["images"], [])
        self.assertEqual(len(unmatched), 1)

        # 2. Phòng A (Sale A) -> ảnh của Sale B (khác người gửi) -> KHÔNG được ghép vào phòng A
        messages_diff_sender = [
            {
                "group_name": "NEW HOMES 03 🏡",
                "sender": "Sale A",
                "raw_text": "Mã NH2425\nĐịa chỉ: Số 10 Ngõ 68 Cầu Giấy\nGiá 4tr2",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
                "_msg_time": t0,
            },
            {
                "group_name": "NEW HOMES 03 🏡",
                "sender": "Sale B",
                "raw_text": "HD",
                "images": [{"url": "https://zalo.example/sale_b.jpg", "path": "sale_b.jpg"}],
                "image_errors": [],
                "_is_text_candidate": False,
                "_msg_time": t0 + timedelta(minutes=1),
            },
        ]
        paired2, unmatched2 = _prepare_group_messages("NEW HOMES 03 🏡", messages_diff_sender)
        self.assertEqual(paired2[0]["images"], [])
        self.assertEqual(len(unmatched2), 1)

        # 3. Phòng A lúc 22:00 -> ảnh lúc 22:15 (cách > 5 phút) -> KHÔNG được ghép vào phòng A
        messages_late_img = [
            {
                "group_name": "NEW HOMES 03 🏡",
                "sender": "Sale A",
                "raw_text": "Mã NH2425\nĐịa chỉ: Số 10 Ngõ 68 Cầu Giấy\nGiá 4tr2",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
                "_msg_time": t0,
            },
            {
                "group_name": "NEW HOMES 03 🏡",
                "sender": "Sale A",
                "raw_text": "HD",
                "images": [{"url": "https://zalo.example/late.jpg", "path": "late.jpg"}],
                "image_errors": [],
                "_is_text_candidate": False,
                "_msg_time": t0 + timedelta(minutes=15),
            },
        ]
        paired3, unmatched3 = _prepare_group_messages("NEW HOMES 03 🏡", messages_late_img)
        self.assertEqual(paired3[0]["images"], [])
        self.assertEqual(len(unmatched3), 1)

    def test_page_images_never_attach_across_duplicate_or_boundary_records(self):
        room1 = {
            "raw_text": "Mã NH2430\nĐịa chỉ: Ngõ 100 Xuân Thủy\nGiá 4tr",
            "images": [],
            "_bubble_index": 0,
        }
        room2 = {
            "raw_text": "Mã NH2431\nĐịa chỉ: Ngõ 200 Hồ Tùng Mậu\nGiá 5tr",
            "images": [],
            "_bubble_index": 3,
        }
        bubble_records = [
            {"bubble_index": 0, "bubble_key": "id:m0", "raw_text": room1["raw_text"], "is_text_candidate": True},
            {"bubble_index": 1, "bubble_key": "id:m1", "raw_text": "Tin trùng đã quét", "is_text_candidate": True, "is_duplicate": True, "is_boundary_only": True},
            {"bubble_index": 2, "bubble_key": "id:m2", "raw_text": "HD", "is_text_candidate": False},
            {"bubble_index": 3, "bubble_key": "id:m3", "raw_text": room2["raw_text"], "is_text_candidate": True},
            {"bubble_index": 4, "bubble_key": "id:m4", "raw_text": "HD", "is_text_candidate": False},
        ]
        page_images = [
            # Ảnh m2 nằm sau tin duplicate m1 -> không thể trượt ngược sang room1 (index 0)!
            {"url": "https://zalo.example/dup_img.jpg", "path": "dup_img.jpg", "source_text": "HD", "source_bubble_key": "id:m2"},
            # Ảnh m4 nằm sau room2 (index 3) -> gán đúng vào room2!
            {"url": "https://zalo.example/r2_img.jpg", "path": "r2_img.jpg", "source_text": "HD", "source_bubble_key": "id:m4"},
        ]

        unmatched = _pair_page_images_with_messages(
            "NEW HOMES 03 🏡",
            page_images,
            bubble_records,
            [room1, room2],
        )

        self.assertEqual(room1["images"], [])
        self.assertEqual([img["path"] for img in room2["images"]], ["r2_img.jpg"])
        self.assertEqual([img["path"] for img in unmatched], ["dup_img.jpg"])

    def test_parse_zalo_message_time_ignores_curfew_and_time_ranges_in_body(self):
        ref_dt = datetime(2026, 12, 2, 23, 50, tzinfo=VIETNAM_TIMEZONE)
        text = (
            "Mã NH2410\n"
            "Địa chỉ: Ngõ 58 Trần Bình\n"
            "Giá 4tr5\n"
            "Đóng cổng 22:00\n"
            "Giờ giấc tự do 06:00 - 23:00"
        )
        self.assertIsNone(parse_zalo_message_time(text, reference_dt=ref_dt))

        text_with_footer = text + "\n23:15"
        parsed = parse_zalo_message_time(text_with_footer, reference_dt=ref_dt)
        self.assertEqual(parsed.hour, 23)
        self.assertEqual(parsed.minute, 15)

    def test_out_of_stock_does_not_reject_detailed_listing_and_extracts_emoji_address(self):
        shorthand_listing = (
            "🏡 105 Xuân La, Tây Hồ\n"
            "4tr5\n"
            "1n1k ban công thoáng\n"
            "Nội thất mới full\n"
            "Bao hết dịch vụ chung\n"
            "Liên hệ xem phòng ngay"
        )
        self.assertFalse(is_out_of_stock_message(shorthand_listing))
        info = LocalProcessor().extract_room_info(shorthand_listing)
        self.assertEqual(info["district"], "Tây Hồ")
        self.assertIn("105 Xuân La", info["address"])
        self.assertEqual(info["price"], "4.5 triệu/tháng")

    def test_collector_keeps_shorthand_listing_and_does_not_hit_b_idx_nameerror(self):
        class FakeLoc:
            def __init__(self, sel, items):
                self.sel = sel
                self.items = items

            @property
            def first(self):
                return self

            def count(self):
                return 1 if self.sel == "#contact-search-input" else 0

            def is_visible(self):
                return self.sel == "#contact-search-input" or self.sel.startswith("exact:")

            def all(self):
                if self.sel.startswith("exact:"):
                    return [self]
                if self.sel.startswith(".message-view"):
                    return self.items
                return []

            def evaluate(self, *args, **kwargs):
                return []

            def locator(self, sel):
                return FakeLoc(sel, [])

            def click(self, **kwargs):
                return None

            def fill(self, *args, **kwargs):
                return None

        class MockBubble:
            def __init__(self, text):
                self._text = text

            def inner_text(self, **kwargs):
                return self._text

            def evaluate(self, *args, **kwargs):
                return []

            def scroll_into_view_if_needed(self, **kwargs):
                return None

            def locator(self, sel):
                return FakeLoc(sel, [])

        class MockPage:
            def __init__(self, bubbles):
                self.bubbles = bubbles
                self.keyboard = MagicMock()
                self.request = MagicMock()
                self.mouse = MagicMock()

            def goto(self, *args, **kwargs):
                return None

            def wait_for_timeout(self, ms):
                return None

            def evaluate(self, *args, **kwargs):
                return []

            def locator(self, sel):
                return FakeLoc(sel, self.bubbles)

            def get_by_text(self, text, exact=False):
                return FakeLoc(f"exact:{text}", self.bubbles)

            def screenshot(self, **kwargs):
                return None

        group = "NEW HOMES 03 🏡"
        dup_text = "Mã NH2411\n🏠 Địa chỉ: Ngõ 68 Cầu Giấy\n💰 Giá 5tr"
        # Tin giữa 2411 và 2410 viết tắt (không có chữ 'địa chỉ', giá '4tr5', '1n1k')
        mid_text = "🏡 105 Xuân La, Tây Hồ\n4tr5\n1n1k full đồ"
        photo_mid = MockBubble("HD")
        b_dup = MockBubble(dup_text)
        b_mid = MockBubble(mid_text)

        page = MockPage([b_dup, b_mid, photo_mid])
        browser = MagicMock()
        browser.pages = [page]
        playwright = MagicMock()
        playwright.chromium.launch_persistent_context.return_value = browser
        sync_playwright = MagicMock()
        sync_playwright.return_value.__enter__.return_value = playwright
        playwright_module = types.ModuleType("playwright")
        playwright_module.__path__ = []
        sync_module = types.ModuleType("playwright.sync_api")
        sync_module.sync_playwright = sync_playwright

        img_mid = {"url": "https://zalo.example/mid.jpg", "path": "mid.jpg"}
        existing = {compute_hash(dup_text, group)}

        with patch.dict(
            sys.modules,
            {"playwright": playwright_module, "playwright.sync_api": sync_module},
        ), patch("src.zalo_collector.time.sleep"), patch(
            "src.zalo_collector.get_existing_message_hashes", return_value=existing
        ), patch(
            "src.zalo_collector.get_last_scan_time", return_value=None
        ), patch.object(
            ZaloCollector,
            "_save_message_images",
            side_effect=lambda req, bubble, *args, **kwargs: (
                ([img_mid], []) if bubble is photo_mid else ([], [])
            ),
        ):
            collector = ZaloCollector.__new__(ZaloCollector)
            collector.headless = False
            msgs = collector.scan_group_messages([group])

        room_msgs = [m for m in msgs if m.get("_is_text_candidate")]
        self.assertEqual(len(room_msgs), 1)
        self.assertIn("105 Xuân La", room_msgs[0]["raw_text"])
        self.assertEqual([i["path"] for i in room_msgs[0]["images"]], ["mid.jpg"])

    def test_page_images_ignores_unmapped_dom_source_bubble_index(self):
        room0 = {
            "raw_text": "Mã NH2468\nĐịa chỉ: Ngõ 10 Xuân Thủy\nGiá 4tr",
            "images": [],
            "_bubble_index": 0,
        }
        room1 = {
            "raw_text": "Mã NH2470\nĐịa chỉ: Ngõ 20 Cầu Giấy\nGiá 5tr",
            "images": [],
            "_bubble_index": 1,
        }
        bubble_records = [
            {"bubble_index": 0, "bubble_key": "id:m0", "raw_text": room0["raw_text"], "is_text_candidate": True},
            {"bubble_index": 1, "bubble_key": "id:m1", "raw_text": room1["raw_text"], "is_text_candidate": True},
        ]
        # Giả lập ảnh từ DOM (có source_bubble_key rỗng hoặc không khớp record_by_key) nhưng mang raw DOM index 0
        page_images = [
            {
                "url": "https://zalo.example/wrong_room.jpg",
                "path": "wrong_room.jpg",
                "source_text": "HD",
                "source_bubble_index": 0,
                "source_bubble_key": "",
            },
            {
                "url": "https://zalo.example/unmapped_key.jpg",
                "path": "unmapped_key.jpg",
                "source_text": "10:25",
                "source_bubble_index": 1,
                "source_bubble_key": "id:dom_remounted_999",
            },
        ]

        unmatched = _pair_page_images_with_messages(
            "NEW HOMES 03 🏡",
            page_images,
            bubble_records,
            [room0, room1],
        )

        self.assertEqual(room0["images"], [])
        self.assertEqual(room1["images"], [])
        self.assertEqual(
            [img["path"] for img in unmatched],
            ["wrong_room.jpg", "unmapped_key.jpg"],
        )

    def test_page_images_blocks_sliding_across_intermediate_sender_or_time_mismatch(self):
        t0 = datetime(2026, 12, 3, 9, 0, tzinfo=VIETNAM_TIMEZONE)
        room0 = {
            "raw_text": "Mã NH2470\nĐịa chỉ: Ngõ 20 Cầu Giấy\nGiá 5tr",
            "sender": "Sale A",
            "_msg_time": t0,
            "images": [],
            "_bubble_index": 0,
        }
        bubble_records = [
            {
                "bubble_index": 0,
                "bubble_key": "id:m0",
                "raw_text": room0["raw_text"],
                "sender": "Sale A",
                "msg_time": t0,
                "is_text_candidate": True,
            },
            {
                "bubble_index": 1,
                "bubble_key": "id:m1",
                "raw_text": "/-heart",
                "sender": "Sale B",
                "msg_time": t0 + timedelta(seconds=30),
                "is_text_candidate": False,
            },
            {
                "bubble_index": 2,
                "bubble_key": "id:m2",
                "raw_text": "HD",
                "sender": "Thành viên nhóm",
                "msg_time": t0 + timedelta(seconds=35),
                "is_text_candidate": False,
            },
        ]
        page_images = [
            {
                "url": "https://zalo.example/sale_b_photo.jpg",
                "path": "sale_b_photo.jpg",
                "source_text": "HD",
                "source_bubble_key": "id:m2",
            }
        ]

        unmatched = _pair_page_images_with_messages(
            "NEW HOMES 03 🏡",
            page_images,
            bubble_records,
            [room0],
        )

        self.assertEqual(room0["images"], [])
        self.assertEqual([img["path"] for img in unmatched], ["sale_b_photo.jpg"])

    def test_following_images_closes_target_on_sender_marker_before_unattributed_photo(self):
        t0 = datetime(2026, 12, 3, 9, 0, tzinfo=VIETNAM_TIMEZONE)
        messages = [
            {
                "group_name": "NEW HOMES 03 🏡",
                "sender": "Sale A",
                "raw_text": "Mã NH2469\nĐịa chỉ: Số 5 Ngõ 68 Cầu Giấy\nGiá 4tr",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
                "_msg_time": t0,
            },
            {
                "_is_sender_marker": True,
                "sender": "Sale B",
                "raw_text": "/-strong",
                "_msg_time": t0 + timedelta(seconds=15),
            },
            {
                "group_name": "NEW HOMES 03 🏡",
                "sender": "Thành viên nhóm",
                "raw_text": "HD",
                "images": [{"url": "https://zalo.example/other_sale.jpg", "path": "other_sale.jpg"}],
                "image_errors": [],
                "_is_text_candidate": False,
                "_msg_time": t0 + timedelta(seconds=20),
            },
        ]

        paired, unmatched = _prepare_group_messages("NEW HOMES 03 🏡", messages)
        self.assertEqual(len(paired), 1)
        self.assertEqual(paired[0]["images"], [])
        self.assertEqual(len(unmatched), 1)
        self.assertEqual(unmatched[0]["images"][0]["path"], "other_sale.jpg")

    def test_bottom_scan_does_not_attach_newer_room_images_to_last_candidate(self):
        class FakeLoc:
            def __init__(self, sel, items):
                self.sel = sel
                self.items = items

            @property
            def first(self):
                return self

            def count(self):
                return 1 if self.sel == "#contact-search-input" else 0

            def is_visible(self):
                return self.sel == "#contact-search-input" or self.sel.startswith("exact:")

            def all(self):
                if self.sel.startswith("exact:"):
                    return [self]
                if self.sel.startswith(".message-view"):
                    return self.items
                return []

            def evaluate(self, *args, **kwargs):
                return []

            def locator(self, sel):
                return FakeLoc(sel, [])

            def click(self, **kwargs):
                return None

            def fill(self, *args, **kwargs):
                return None

        class MockBubble:
            def __init__(self, text, suid):
                self._text = text
                self._suid = suid

            def inner_text(self, **kwargs):
                return self._text

            def evaluate(self, script, *args, **kwargs):
                if "extra_dom_id" in script or "data-zalo-scan-uid" in script:
                    return [self._suid, self._suid, ""]
                return []

            def scroll_into_view_if_needed(self, **kwargs):
                return None

            def locator(self, sel):
                return FakeLoc(sel, [])

        class DynamicBottomPage:
            def __init__(self, initial_bubbles, bottom_bubbles):
                self.initial_bubbles = initial_bubbles
                self.bottom_bubbles = bottom_bubbles
                self.calls = 0
                self.keyboard = MagicMock()
                self.request = MagicMock()
                self.mouse = MagicMock()

            def goto(self, *args, **kwargs):
                return None

            def wait_for_timeout(self, ms):
                return None

            def evaluate(self, *args, **kwargs):
                return []

            def locator(self, sel):
                if sel.startswith(".message-view"):
                    self.calls += 1
                    # Lần all() cuối cùng ở đáy chat trả về thêm tin mới + ảnh mới
                    if self.calls >= 2:
                        return FakeLoc(sel, self.bottom_bubbles)
                    return FakeLoc(sel, self.initial_bubbles)
                return FakeLoc(sel, [])

            def get_by_text(self, text, exact=False):
                return FakeLoc(f"exact:{text}", self.initial_bubbles)

            def screenshot(self, **kwargs):
                return None

        b_room_a = MockBubble("Mã NH2469\n🏠 Địa chỉ: Ngõ 68 Cầu Giấy\n💰 Giá 4tr2", "u_a")
        b_room_b = MockBubble("Mã NH2470\n🏠 Địa chỉ: Ngõ 100 Trần Duy Hưng\n💰 Giá 5tr5", "u_b")
        b_photo_b = MockBubble("HD", "u_pb")

        page = DynamicBottomPage([b_room_a], [b_room_a, b_room_b, b_photo_b])
        browser = MagicMock()
        browser.pages = [page]
        playwright = MagicMock()
        playwright.chromium.launch_persistent_context.return_value = browser
        sync_playwright = MagicMock()
        sync_playwright.return_value.__enter__.return_value = playwright
        playwright_module = types.ModuleType("playwright")
        playwright_module.__path__ = []
        sync_module = types.ModuleType("playwright.sync_api")
        sync_module.sync_playwright = sync_playwright

        img_b = {"url": "https://zalo.example/room_b.jpg", "path": "room_b.jpg"}

        with patch.dict(
            sys.modules,
            {"playwright": playwright_module, "playwright.sync_api": sync_module},
        ), patch("src.zalo_collector.time.sleep"), patch(
            "src.zalo_collector.get_existing_message_hashes", return_value=set()
        ), patch(
            "src.zalo_collector.get_last_scan_time", return_value=None
        ), patch.object(
            ZaloCollector,
            "_save_message_images",
            side_effect=lambda req, bubble, *args, **kwargs: (
                ([img_b], []) if bubble is b_photo_b else ([], [])
            ),
        ):
            collector = ZaloCollector.__new__(ZaloCollector)
            collector.headless = False
            msgs = collector.scan_group_messages(["NEW HOMES 03 🏡"])

        room_msgs = [m for m in msgs if m.get("_is_text_candidate")]
        self.assertEqual(len(room_msgs), 1)
        self.assertIn("NH2469", room_msgs[0]["raw_text"])
        # Ảnh của NH2470 tuyệt đối không được ghép nhầm vào NH2469
        self.assertEqual(room_msgs[0]["images"], [])


if __name__ == "__main__":
    unittest.main()
