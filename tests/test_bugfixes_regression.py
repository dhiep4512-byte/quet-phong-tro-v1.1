import os
import sys
import tempfile
import types
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import src.database as _db_mod
import src.zalo_collector as _zc_mod
import src.zalo_pairing as _zp_mod
from src.database import VIETNAM_TIMEZONE, compute_hash
from src.local_processor import (
    LocalProcessor,
    is_out_of_stock_message,
    parse_zalo_message_time,
)
from src.zalo_collector import ZaloCollector, _pair_page_images_with_messages, _prepare_group_messages

_TEST_TMP_DIR = None
_ORIG_DB_PATH = _db_mod.DB_PATH
_ORIG_LOG_FN = _zp_mod._log_image_issue
_ORIG_TRACE_FN = _zc_mod._log_scan_trace
_ORIG_PAIRING_LOG_DIR = _zp_mod.LOG_DIR
_ORIG_COLLECTOR_LOG_DIR = _zc_mod.LOG_DIR


def setUpModule():
    global _TEST_TMP_DIR
    _TEST_TMP_DIR = tempfile.TemporaryDirectory()
    _db_mod.DB_PATH = Path(_TEST_TMP_DIR.name) / "test_regression.db"
    _zp_mod.LOG_DIR = Path(_TEST_TMP_DIR.name) / "logs"
    _zc_mod.LOG_DIR = Path(_TEST_TMP_DIR.name) / "logs"
    _db_mod.init_db()
    _zp_mod._log_image_issue = lambda *args, **kwargs: None
    _zc_mod._log_scan_trace = lambda *args, **kwargs: None


def tearDownModule():
    global _TEST_TMP_DIR
    _db_mod.DB_PATH = _ORIG_DB_PATH
    _zp_mod._log_image_issue = _ORIG_LOG_FN
    _zc_mod._log_scan_trace = _ORIG_TRACE_FN
    _zp_mod.LOG_DIR = _ORIG_PAIRING_LOG_DIR
    _zc_mod.LOG_DIR = _ORIG_COLLECTOR_LOG_DIR
    if _TEST_TMP_DIR is not None:
        _TEST_TMP_DIR.cleanup()
        _TEST_TMP_DIR = None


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
                if self.sel.startswith("[data-zalo-scan-uid=") and self.items:
                    return self.items[0]
                return self

            def count(self):
                return 1 if self.sel == "#contact-search-input" else 0

            def is_visible(self):
                return self.sel == "#contact-search-input" or self.sel.startswith("exact:")

            def all(self):
                items = self.items() if callable(self.items) else self.items
                if self.sel.startswith("exact:"):
                    return [self]
                if self.sel.startswith(".message-view"):
                    return items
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
                if self.sel.startswith("[data-zalo-scan-uid=") and self.items:
                    return self.items[0]
                return self

            def count(self):
                return 1 if self.sel == "#contact-search-input" else 0

            def is_visible(self):
                return self.sel == "#contact-search-input" or self.sel.startswith("exact:")

            def all(self):
                items = self.items() if callable(self.items) else self.items
                if self.sel.startswith("exact:"):
                    return [self]
                if self.sel.startswith(".message-view"):
                    return items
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

    def test_grouped_duplicate_hashes_without_dom_time_do_not_stop_scan_early(self):
        """Bug 1 (Nguyên nhân 1): 3 tin cuối trùng hash nhưng không có domTime (tin gộp)
        và có since_timestamp thì KHÔNG được đặt scroll_attempts = 0 và dừng cuộn."""
        now_vn = datetime.now(VIETNAM_TIMEZONE)
        since_time = now_vn - timedelta(hours=3)
        t_new = now_vn - timedelta(minutes=20)
        dom_t_new = t_new.strftime("%H:%M")
        group = "NGUỒN PHÒNG NV HOME"

        dup_texts = [
            f"Mã NVH10{i}\n🏠 Địa chỉ: Ngõ {10 + i} Cầu Giấy\n💰 Giá 4tr{i}"
            for i in range(3)
        ]
        new_text = f"Mã NVH200\n🏠 Địa chỉ: Ngõ 99 Xuân Thủy\n💰 Giá 5tr5\n{dom_t_new}"
        existing = {compute_hash(t, group) for t in dup_texts}

        class FakeLoc:
            def __init__(self, sel, items):
                self.sel = sel
                self.items = items

            @property
            def first(self):
                if self.sel.startswith("[data-zalo-scan-uid=") and self.items:
                    return self.items[0]
                return self

            def count(self):
                return 1 if self.sel == "#contact-search-input" else 0

            def is_visible(self):
                return self.sel == "#contact-search-input" or self.sel.startswith("exact:")

            def all(self):
                items = self.items() if callable(self.items) else self.items
                if self.sel.startswith("exact:"):
                    return [self]
                if self.sel.startswith(".message-view"):
                    return items
                return []

            def evaluate(self, *args, **kwargs):
                return []

            def locator(self, sel):
                return FakeLoc(sel, [])

            def click(self, **kwargs):
                return None

            def fill(self, *args, **kwargs):
                return None

        class GroupedBubble:
            def __init__(self, text, suid):
                self._text = text
                self._suid = suid

            def inner_text(self, **kwargs):
                return self._text

            def evaluate(self, script, *args, **kwargs):
                # Giả lập bubble gộp: không có domTime trong DOM
                return ""

            def scroll_into_view_if_needed(self, **kwargs):
                return None

            def locator(self, sel):
                return FakeLoc(sel, [])

        dup_bubbles = [GroupedBubble(t, f"d{i}") for i, t in enumerate(dup_texts)]
        new_bubble = GroupedBubble(new_text, "n1")

        class ScrollPage:
            def __init__(self):
                self.step = 0
                self.keyboard = MagicMock()
                self.request = MagicMock()
                self.mouse = MagicMock()

            def goto(self, *args, **kwargs):
                return None

            def wait_for_timeout(self, ms):
                return None

            def evaluate(self, script, arg=None):
                if isinstance(arg, str) and arg.startswith(".message-view"):
                    # Lần 0 ở đáy chỉ thấy 3 tin trùng hash; cuộn lên lần 1 thấy tin mới NVH200
                    bubbles = dup_bubbles if self.step == 0 else [new_bubble] + dup_bubbles
                    return [
                        {
                            "skip": False,
                            "uid": b._suid,
                            "scanUid": b._suid,
                            "dateLabel": "18/11/2026" if b.uid == "b3" else "",
                            "nextDateLabel": "",
                            "sender": "Sale NV",
                            "domTime": "" if b in dup_bubbles else dom_t_new,
                            "imgSrcs": [],
                            "rawText": b._text,
                            "nonQuoteText": b._text,
                            "hasExpandBtn": False,
                            "hasMedia": False,
                            "allImgsReady": True,
                            "hasSticker": False,
                            "hasPlusOverlay": False,
                        }
                        for b in bubbles
                    ]
                if "anchorTop" in script:
                    self.step += 1
                    return {"before": 1000, "after": 600, "step": 400}
                return None

            def locator(self, sel):
                if sel.startswith(".message-view"):
                    return FakeLoc(sel, lambda: dup_bubbles if self.step == 0 else [new_bubble] + dup_bubbles)
                return FakeLoc(sel, [])

            def get_by_text(self, text, exact=False):
                return FakeLoc(f"exact:{text}", dup_bubbles)

            def screenshot(self, **kwargs):
                return None

        page = ScrollPage()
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

        with patch.dict(
            sys.modules,
            {"playwright": playwright_module, "playwright.sync_api": sync_module},
        ), patch("src.zalo_collector.time.sleep"), patch(
            "src.zalo_collector.get_existing_message_hashes", return_value=existing
        ), patch(
            "src.zalo_collector.get_last_scan_time", return_value=since_time
        ), patch.object(
            ZaloCollector, "_save_message_images", return_value=([], [])
        ):
            collector = ZaloCollector.__new__(ZaloCollector)
            collector.headless = False
            msgs = collector.scan_group_messages([group])

        room_msgs = [m for m in msgs if m.get("_is_text_candidate")]
        self.assertEqual(len(room_msgs), 1)
        self.assertIn("NVH200", room_msgs[0]["raw_text"])

    def test_daytime_messages_without_date_label_do_not_roll_back_one_day(self):
        """Bug 1 (Nguyên nhân 2): Tin ban ngày không có dateLabel không được bị running_ref_dt=00:00
        hoặc chênh giờ làm trừ nhầm 1 ngày rồi dừng cuộn sớm trước since_cutoff."""
        since_time = datetime(2026, 11, 18, 9, 0, tzinfo=VIETNAM_TIMEZONE)
        t1, t2, t3 = "10:15", "12:45", "15:10"

        class FakeLoc:
            def __init__(self, sel, items):
                self.sel = sel
                self.items = items

            @property
            def first(self):
                if self.sel.startswith("[data-zalo-scan-uid=") and self.items:
                    return self.items[0]
                return self

            def count(self):
                return 1 if self.sel == "#contact-search-input" else 0

            def is_visible(self):
                return self.sel == "#contact-search-input" or self.sel.startswith("exact:")

            def all(self):
                items = self.items() if callable(self.items) else self.items
                if self.sel.startswith("exact:"):
                    return [self]
                if self.sel.startswith(".message-view"):
                    return items
                return []

            def evaluate(self, *args, **kwargs):
                return []

            def locator(self, sel):
                return FakeLoc(sel, [])

            def click(self, **kwargs):
                return None

            def fill(self, *args, **kwargs):
                return None

        class TimeBubble:
            def __init__(self, uid, text, dom_t):
                self.uid = uid
                self.text = text
                self.dom_t = dom_t

            def count(self):
                return 1

            def inner_text(self, **kwargs):
                return self.text

            def evaluate(self, *args, **kwargs):
                return []

            def scroll_into_view_if_needed(self, **kwargs):
                return None

            def locator(self, sel):
                return FakeLoc(sel, [])

        bubbles = [
            TimeBubble("b1", "Mã NH301\n🏠 Địa chỉ: Ngõ 10 Cầu Giấy\n💰 Giá 4tr1", t1),
            TimeBubble("b2", "Mã NH302\n🏠 Địa chỉ: Ngõ 20 Cầu Giấy\n💰 Giá 4tr2", t2),
            TimeBubble("b3", "Mã NH303\n🏠 Địa chỉ: Ngõ 30 Cầu Giấy\n💰 Giá 4tr3", t3),
        ]

        class SameDayPage:
            def __init__(self):
                self.keyboard = MagicMock()
                self.request = MagicMock()
                self.mouse = MagicMock()

            def goto(self, *args, **kwargs):
                return None

            def wait_for_timeout(self, ms):
                return None

            def evaluate(self, script, arg=None):
                if isinstance(arg, str) and arg.startswith(".message-view"):
                    return [
                        {
                            "skip": False,
                            "uid": b.uid,
                            "scanUid": b.uid,
                            "dateLabel": "18/11/2026" if b.uid == "b3" else "",
                            "nextDateLabel": "",
                            "sender": "Sale A",
                            "domTime": b.dom_t,
                            "imgSrcs": [],
                            "rawText": b.text,
                            "nonQuoteText": b.text,
                            "hasExpandBtn": False,
                            "hasMedia": False,
                            "allImgsReady": True,
                            "hasSticker": False,
                            "hasPlusOverlay": False,
                        }
                        for b in bubbles
                    ]
                return None

            def locator(self, sel):
                if sel.startswith(".message-view"):
                    return FakeLoc(sel, bubbles)
                return FakeLoc(sel, [])

            def get_by_text(self, text, exact=False):
                return FakeLoc(f"exact:{text}", bubbles)

            def screenshot(self, **kwargs):
                return None

        page = SameDayPage()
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

        with patch.dict(
            sys.modules,
            {"playwright": playwright_module, "playwright.sync_api": sync_module},
        ), patch("src.zalo_collector.time.sleep"), patch(
            "src.zalo_collector.get_existing_message_hashes", return_value=set()
        ), patch(
            "src.zalo_collector.get_last_scan_time", return_value=since_time
        ), patch.object(
            ZaloCollector, "_save_message_images", return_value=([], [])
        ):
            collector = ZaloCollector.__new__(ZaloCollector)
            collector.headless = False
            msgs = collector.scan_group_messages(["NEW HOMES 03 🏡"])

        room_msgs = [m for m in msgs if m.get("_is_text_candidate")]
        self.assertEqual(len(room_msgs), 3)

    def test_plus_overlay_opens_photo_viewer_even_when_six_images_already_visible(self):
        """Bug 4 (Nguyên nhân 2): Bubble đã có 6 ảnh sẵn nhưng vẫn có +N overlay phải mở Photo Viewer lấy tiếp ảnh ẩn."""
        class FakeLoc:
            def __init__(self, sel, items=None, click_cb=None):
                self.sel = sel
                self.items = items or []
                self.click_cb = click_cb

            @property
            def first(self):
                if self.sel.startswith("[data-zalo-scan-uid=") and self.items:
                    return self.items[0]
                return self

            def count(self):
                if self.sel in ("#contact-search-input", ".photo-viewer, [class*='image-viewer'], .image-show", "img"):
                    return 1
                if self.sel.startswith("[data-zalo-scan-uid="):
                    return len(self.items)
                return 0

            def is_visible(self):
                return self.sel == "#contact-search-input" or self.sel.startswith("exact:")

            def all(self):
                items = self.items() if callable(self.items) else self.items
                if self.sel.startswith("exact:"):
                    return [self]
                if self.sel.startswith(".message-view"):
                    return items
                return []

            def evaluate(self, *args, **kwargs):
                return []

            def locator(self, sel):
                return FakeLoc(sel, self.items, click_cb=self.click_cb)

            def click(self, **kwargs):
                if self.click_cb:
                    self.click_cb()
                return None

            def fill(self, *args, **kwargs):
                return None

        class ViewerRoot:
            def __init__(self):
                self.slide = 0

            def count(self):
                return 1

            def evaluate(self, script, *args, **kwargs):
                return f"https://zalo.example/slide_{self.slide}.jpg"

        viewer_root = ViewerRoot()

        class AlbumBubble:
            def __init__(self):
                self.text = "Mã NH999\n🏠 Địa chỉ: Ngõ 88 Cầu Giấy\n💰 Giá 5tr"

            def count(self):
                return 1

            def inner_text(self, **kwargs):
                return self.text

            def evaluate(self, script, *args, **kwargs):
                return True

            def scroll_into_view_if_needed(self, **kwargs):
                return None

            def locator(self, sel):
                if sel == "img":
                    return FakeLoc("img", [self], click_cb=lambda: None)
                if sel.startswith("[data-zalo-scan-uid="):
                    return FakeLoc(sel, [self])
                return FakeLoc(sel, [])

        album_bubble = AlbumBubble()

        class ViewerPage:
            def __init__(self):
                self.keyboard = MagicMock()
                self.keyboard.press.side_effect = self._on_key
                self.request = MagicMock()
                self.mouse = MagicMock()

            def _on_key(self, key):
                if key == "ArrowRight":
                    viewer_root.slide += 1

            def goto(self, *args, **kwargs):
                return None

            def wait_for_timeout(self, ms):
                return None

            def wait_for_selector(self, *args, **kwargs):
                return None

            def evaluate(self, script, arg=None):
                if isinstance(arg, str) and arg.startswith(".message-view"):
                    return [
                        {
                            "skip": False,
                            "uid": "alb1",
                            "scanUid": "alb1",
                            "dateLabel": "",
                            "nextDateLabel": "",
                            "sender": "Sale A",
                            "domTime": "",
                            "imgSrcs": [f"https://zalo.example/init_{i}.jpg" for i in range(6)],
                            "rawText": album_bubble.text,
                            "nonQuoteText": album_bubble.text,
                            "hasExpandBtn": False,
                            "hasMedia": True,
                            "allImgsReady": True,
                            "hasSticker": False,
                            "hasPlusOverlay": True,
                        }
                    ]
                return None

            def locator(self, sel):
                if sel.startswith(".message-view"):
                    return FakeLoc(sel, [album_bubble])
                if sel.startswith("[data-zalo-scan-uid="):
                    return FakeLoc(sel, [album_bubble])
                if "photo-viewer" in sel:
                    class VRWrap:
                        first = viewer_root
                    return VRWrap()
                return FakeLoc(sel, [])

            def get_by_text(self, text, exact=False):
                return FakeLoc(f"exact:{text}", [album_bubble])

            def screenshot(self, **kwargs):
                return None

        page = ViewerPage()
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

        initial_six = [{"url": f"https://zalo.example/init_{i}.jpg", "path": f"init_{i}.jpg"} for i in range(6)]

        def fake_save(req, target, *args, **kwargs):
            if target is viewer_root:
                idx = viewer_root.slide
                return ([{"url": f"https://zalo.example/slide_{idx}.jpg", "path": f"slide_{idx}.jpg"}], [])
            if kwargs.get("include_context"):
                return ([], [])
            return (list(initial_six), [])

        with patch.dict(
            sys.modules,
            {"playwright": playwright_module, "playwright.sync_api": sync_module},
        ), patch("src.zalo_collector.time.sleep"), patch(
            "src.zalo_collector.get_existing_message_hashes", return_value=set()
        ), patch(
            "src.zalo_collector.get_last_scan_time", return_value=None
        ), patch.object(ZaloCollector, "_save_message_images", side_effect=fake_save):
            collector = ZaloCollector.__new__(ZaloCollector)
            collector.headless = False
            msgs = collector.scan_group_messages(["NEW HOMES 03 🏡"])

        room_msgs = [m for m in msgs if m.get("_is_text_candidate")]
        self.assertEqual(len(room_msgs), 1)
        self.assertGreater(len(room_msgs[0]["images"]), 6)

    def test_preceding_page_images_inherit_next_room_sender_not_previous_room(self):
        """Bug 4 (Nguyên nhân 3): Nhóm PRECEDING_IMAGE_GROUPS (STAR HOMES 3) phải kế thừa sender từ bài đăng phía dưới."""
        room1 = {
            "raw_text": "Mã ST100\nĐịa chỉ: Ngõ 10 Xuân Thủy\nGiá 4tr",
            "sender": "Sale A",
            "images": [],
            "_bubble_index": 0,
        }
        room2 = {
            "raw_text": "Mã ST101\nĐịa chỉ: Ngõ 20 Cầu Giấy\nGiá 5tr",
            "sender": "Sale B",
            "images": [],
            "_bubble_index": 2,
        }
        bubble_records = [
            {"bubble_index": 0, "bubble_key": "id:r1", "raw_text": room1["raw_text"], "sender": "Sale A", "is_text_candidate": True},
            {"bubble_index": 1, "bubble_key": "id:p2", "raw_text": "HD", "sender": "Thành viên nhóm", "is_text_candidate": False},
            {"bubble_index": 2, "bubble_key": "id:r2", "raw_text": room2["raw_text"], "sender": "Sale B", "is_text_candidate": True},
        ]
        page_images = [
            {"url": "https://zalo.example/st101.jpg", "path": "st101.jpg", "source_text": "HD", "source_bubble_key": "id:p2"}
        ]
        unmatched = _pair_page_images_with_messages(
            "STAR HOMES 3 - NGUỒN HÀNG",
            page_images,
            bubble_records,
            [room1, room2],
        )
        self.assertEqual(unmatched, [])
        self.assertEqual(room1["images"], [])
        self.assertEqual([i["path"] for i in room2["images"]], ["st101.jpg"])

    def test_margot_realty_sticker_and_short_boundary_block_cross_room_bleed(self):
        """Bug 5: ID 2668 (MARGOT REALTY - NGUỒN PHÒNG) không được hút ảnh phòng kế bên qua sticker hoặc boundary ngắn."""
        messages = [
            {
                "group_name": "MARGOT REALTY - NGUỒN PHÒNG",
                "sender": "Sale M",
                "raw_text": "Mã M24\n🌷 30% HĐ 12TH\n🏠 Địa chỉ: số 62B Đình Thôn\n💳 Giá: 6tr (P402)",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
            },
            {
                "group_name": "MARGOT REALTY - NGUỒN PHÒNG",
                "sender": "Sale M",
                "raw_text": "HD",
                "images": [{"url": f"https://zalo.example/m24_{i}.jpg", "path": f"m24_{i}.jpg"} for i in range(4)],
                "image_errors": [],
                "_is_text_candidate": False,
            },
            {
                "_is_boundary_only": True,
                "_is_sticker_separator": True,
                "raw_text": "",
                "sender": "Sale M",
            },
            {
                "group_name": "MARGOT REALTY - NGUỒN PHÒNG",
                "sender": "Sale M",
                "raw_text": "HD",
                "images": [{"url": f"https://zalo.example/other_{i}.jpg", "path": f"other_{i}.jpg"} for i in range(8)],
                "image_errors": [],
                "_is_text_candidate": False,
            },
        ]
        paired, unmatched = _prepare_group_messages("MARGOT REALTY - NGUỒN PHÒNG", messages)
        self.assertEqual(len(paired), 1)
        self.assertEqual(len(paired[0]["images"]), 4)
        self.assertEqual(len(unmatched), 1)
        self.assertEqual(len(unmatched[0]["images"]), 8)

        # Kiểm tra cả target_for_bubble_index khi có boundary ngắn < 25 ký tự ở giữa
        room_m24 = {
            "raw_text": "Mã M24\n🏠 Địa chỉ: số 62B Đình Thôn\n💳 Giá: 6tr",
            "sender": "Sale M",
            "images": [{"path": "m24_0.jpg"}],
            "_bubble_index": 0,
        }
        bubble_records = [
            {"bubble_index": 0, "bubble_key": "id:m0", "raw_text": room_m24["raw_text"], "sender": "Sale M", "is_text_candidate": True},
            {"bubble_index": 1, "bubble_key": "id:b1", "raw_text": "P302 - Hết phòng", "sender": "Sale M", "is_text_candidate": False, "is_boundary_only": True},
            {"bubble_index": 2, "bubble_key": "id:p2", "raw_text": "HD", "sender": "Sale M", "is_text_candidate": False},
        ]
        unmatched_page = _pair_page_images_with_messages(
            "MARGOT REALTY - NGUỒN PHÒNG",
            [{"url": "https://zalo.example/other.jpg", "path": "other.jpg", "source_text": "HD", "source_bubble_key": "id:p2"}],
            bubble_records,
            [room_m24],
        )
        self.assertEqual(len(room_m24["images"]), 1)
        self.assertEqual([i["path"] for i in unmatched_page], ["other.jpg"])

    def test_bottom_stabilization_waits_for_delayed_bottom_bubble_and_scroll_does_not_double_wheel(self):
        """Bug 2 & Bug 3: Chờ đáy DOM ổn định để không sót tin đáy, và không gọi thêm mouse.wheel khi scrollTop đã dịch chuyển."""
        class FakeLoc:
            def __init__(self, sel, items=None):
                self.sel = sel
                self.items = items or []

            @property
            def first(self):
                return self

            def count(self):
                return 1 if self.sel == "#contact-search-input" else 0

            def is_visible(self):
                return self.sel == "#contact-search-input" or self.sel.startswith("exact:")

            def all(self):
                items = self.items() if callable(self.items) else self.items
                if self.sel.startswith("exact:"):
                    return [self]
                if self.sel.startswith(".message-view"):
                    return items
                return []

            def evaluate(self, *args, **kwargs):
                return []

            def locator(self, sel):
                return FakeLoc(sel, [])

            def click(self, **kwargs):
                return None

            def fill(self, *args, **kwargs):
                return None

        class SimpleBubble:
            def __init__(self, uid, text):
                self.uid = uid
                self.text = text

            def inner_text(self, **kwargs):
                return self.text

            def evaluate(self, *args, **kwargs):
                return ""

            def scroll_into_view_if_needed(self, **kwargs):
                return None

            def locator(self, sel):
                return FakeLoc(sel, [])

        b_top = SimpleBubble("t1", "Mã ST1\n🏠 Địa chỉ: Ngõ 10 Cầu Giấy\n💰 Giá 4tr")
        b_bottom = SimpleBubble("t2", "Mã ST2\n🏠 Địa chỉ: Ngõ 20 Cầu Giấy\n💰 Giá 5tr")

        class StabilizePage:
            def __init__(self):
                self.bottom_checks = 0
                self.scrolled_up = False
                self.keyboard = MagicMock()
                self.request = MagicMock()
                self.mouse = MagicMock()

            def goto(self, *args, **kwargs):
                return None

            def wait_for_timeout(self, ms):
                return None

            def evaluate(self, script, arg=None):
                if "lastText" in script:
                    self.bottom_checks += 1
                    # Nhịp 1 chưa render b_bottom; nhịp 2 và 3 mới render đủ b_bottom
                    if self.bottom_checks == 1:
                        return {"scrollTop": 400, "scrollHeight": 1000, "clientHeight": 600, "bubbleCount": 1, "lastText": "old"}
                    return {"scrollTop": 600, "scrollHeight": 1200, "clientHeight": 600, "bubbleCount": 2, "lastText": b_bottom.text}
                if "anchorTop" in script:
                    self.scrolled_up = True
                    return {"before": 600, "after": 240, "step": 360}
                if isinstance(arg, str) and arg.startswith(".message-view"):
                    bubbles = [b_bottom] if not self.scrolled_up else [b_top, b_bottom]
                    return [
                        {
                            "skip": False,
                            "uid": b.uid,
                            "scanUid": b.uid,
                            "dateLabel": "",
                            "nextDateLabel": "",
                            "sender": "Sale S",
                            "domTime": "",
                            "imgSrcs": [],
                            "rawText": b.text,
                            "nonQuoteText": b.text,
                            "hasExpandBtn": False,
                            "hasMedia": False,
                            "allImgsReady": True,
                            "hasSticker": False,
                            "hasPlusOverlay": False,
                        }
                        for b in bubbles
                    ]
                return None

            def locator(self, sel):
                if sel.startswith(".message-view"):
                    return FakeLoc(sel, lambda: [b_bottom] if not self.scrolled_up else [b_top, b_bottom])
                return FakeLoc(sel, [])

            def get_by_text(self, text, exact=False):
                return FakeLoc(f"exact:{text}", [b_bottom])

            def screenshot(self, **kwargs):
                return None

        page = StabilizePage()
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

        with patch.dict(
            sys.modules,
            {"playwright": playwright_module, "playwright.sync_api": sync_module},
        ), patch("src.zalo_collector.time.sleep"), patch(
            "src.zalo_collector.get_existing_message_hashes", return_value=set()
        ), patch(
            "src.zalo_collector.get_last_scan_time", return_value=None
        ), patch.object(ZaloCollector, "_save_message_images", return_value=([], [])):
            collector = ZaloCollector.__new__(ZaloCollector)
            collector.headless = False
            msgs = collector.scan_group_messages(["STAR HOMES 3 - NGUỒN HÀNG"])

        room_msgs = [m for m in msgs if m.get("_is_text_candidate")]
        self.assertGreaterEqual(page.bottom_checks, 3)
        self.assertEqual(len(room_msgs), 2)
        # Khi scrollTop đã dịch chuyển thành công qua JS, không gọi thêm page.mouse.wheel
        page.mouse.wheel.assert_not_called()

    def test_auto_heal_does_not_attach_generic_pending_images_to_unrelated_empty_room(self):
        import tempfile
        from pathlib import Path
        import src.database as db

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_db = Path(tmpdir) / "test.db"
            img_file = Path(tmpdir) / "orphan.jpg"
            img_file.write_bytes(b"\xff\xd8\xff\xe0" + b"0" * 32)
            with patch.object(db, "DB_PATH", tmp_db):
                db.init_db()
                raw_id = db.insert_raw_message(
                    "NEW HOMES 03",
                    "Sale A",
                    "Mã NH901\nĐịa chỉ: Ngõ 10 Xuân Thủy\nGiá 4tr",
                    [],
                )
                room_id = db.insert_room(
                    raw_id=raw_id,
                    group_name="NEW HOMES 03",
                    room_data={
                        "title": "Phòng NH901",
                        "price": "4 triệu",
                        "address": "Ngõ 10 Xuân Thủy",
                        "district": "Cầu Giấy",
                        "original_text": "Mã NH901\nĐịa chỉ: Ngõ 10 Xuân Thủy\nGiá 4tr",
                        "images": [],
                    },
                )
                # Ảnh chờ không rõ text (ví dụ "HD") -> không được tự ghép sang phòng NH901
                db.save_pending_room_images(
                    "NEW HOMES 03",
                    "",
                    [{"url": "", "path": str(img_file)}],
                )
                healed = db.auto_heal_missing_room_images()
                self.assertEqual(healed, 0)
                room = db.get_room_by_id(room_id)
                self.assertEqual(room["images"], [])

    def test_out_of_stock_does_not_reject_amenity_full_phrases_in_detailed_listing(self):
        listing = (
            "Mã NH888\n"
            "Địa chỉ: Ngõ 68 Cầu Giấy\n"
            "Giá 4tr5\n"
            "Phòng 28m2 ban công thoáng\n"
            "Nội thất full nhé, bao điện nước hết ạ\n"
            "Liên hệ 0909123456"
        )
        self.assertFalse(is_out_of_stock_message(listing))

    def test_strip_zalo_reactions_removes_unicode_emojis_and_see_more(self):
        base = "Mã NH777\nĐịa chỉ: Ngõ 12 Láng Hạ\nGiá 4tr"
        with_reactions = base + "\n❤️ 2\nXem thêm"
        self.assertEqual(
            compute_hash(base, "Group A"),
            compute_hash(with_reactions, "Group A"),
        )

    def test_time_compatible_tightens_generic_sender_and_allows_same_sender_within_8_minutes(self):
        from src.zalo_pairing import _is_time_compatible

        t0 = datetime(2026, 12, 2, 10, 0, tzinfo=VIETNAM_TIMEZONE)
        target_same = {"sender": "Sale A", "_msg_time": t0, "raw_text": "Phòng A"}
        cand_7m = {"sender": "Sale A", "_msg_time": t0 + timedelta(minutes=7), "raw_text": "HD"}
        self.assertTrue(_is_time_compatible(target_same, cand_7m, direction="following"))

        target_generic = {"sender": "Thành viên nhóm", "_msg_time": t0, "raw_text": "Phòng A"}
        cand_4m = {"sender": "Thành viên nhóm", "_msg_time": t0 + timedelta(minutes=4), "raw_text": "HD"}
        self.assertFalse(_is_time_compatible(target_generic, cand_4m, direction="following"))



    def test_extract_dom_epoch_time_and_sender_uid_from_zalo_v2_attributes(self):
        """Đảm bảo trích xuất chính xác mốc giờ mili-giây và UID người gửi từ DOM thực tế của Zalo Web v2."""
        dt = ZaloCollector._extract_dom_epoch_time(
            "bb_msg_id_1796536431975_7540438829725246365_g4927923362822785371"
        )
        self.assertIsNotNone(dt)
        self.assertEqual(dt.year, 2026)
        self.assertEqual(dt.month, 12)
        self.assertEqual(dt.day, 6)

        dt_qid = ZaloCollector._extract_dom_epoch_time(
            "", "8567206045155@1796536496230_7540438829725246365_g4927923362822785371"
        )
        self.assertIsNotNone(dt_qid)
        self.assertGreater(dt_qid, dt)

        uid1 = ZaloCollector._extract_dom_sender_uid("7540438829725246365")
        self.assertEqual(uid1, "uid:7540438829725246365")
        uid2 = ZaloCollector._extract_dom_sender_uid(
            "", "bb_msg_id_1796536434004_7540438829725246365_g4927923362822785371"
        )
        self.assertEqual(uid2, "uid:7540438829725246365")

    def test_bare_room_number_sub_labels_do_not_split_preceding_albums(self):
        """STAR HOMES 3: Nhãn phòng trần '201', '101' xen giữa các chùm ảnh gửi trước không được ngắt đứt ảnh của phòng."""
        self.assertTrue(ZaloCollector._is_sub_album_label("201"))
        self.assertTrue(ZaloCollector._is_sub_album_label("101 - 3tr"))
        self.assertFalse(ZaloCollector._is_boundary_non_candidate("201"))
        self.assertFalse(ZaloCollector._is_boundary_non_candidate("101"))

        t0 = datetime(2026, 12, 6, 10, 42, 30, tzinfo=VIETNAM_TIMEZONE)
        messages = [
            {
                "group_name": "STAR HOMES 3 - NGUỒN HÀNG",
                "sender": "Nguyễn Thị Huệ",
                "_sender_uid": "uid:81757275344710",
                "raw_text": "/-strong /-heart",
                "images": [{"url": "https://zalo.example/p201_1.jpg", "path": "p201_1.jpg"}],
                "image_errors": [],
                "_is_text_candidate": False,
                "_msg_time": t0,
            },
            {
                "group_name": "STAR HOMES 3 - NGUỒN HÀNG",
                "sender": "Thành viên nhóm",
                "_grouped_with_prev": True,
                "raw_text": "201",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": False,
                "_msg_time": t0 + timedelta(seconds=5),
            },
            {
                "group_name": "STAR HOMES 3 - NGUỒN HÀNG",
                "sender": "Thành viên nhóm",
                "_sender_uid": "uid:81757275344710",
                "_grouped_with_prev": True,
                "raw_text": "/-strong /-heart",
                "images": [{"url": f"https://zalo.example/p101_{i}.jpg", "path": f"p101_{i}.jpg"} for i in range(4)],
                "image_errors": [],
                "_is_text_candidate": False,
                "_msg_time": t0 + timedelta(seconds=10),
            },
            {
                "group_name": "STAR HOMES 3 - NGUỒN HÀNG",
                "sender": "Thành viên nhóm",
                "_grouped_with_prev": True,
                "raw_text": "101",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": False,
                "_msg_time": t0 + timedelta(seconds=16),
            },
            {
                "group_name": "STAR HOMES 3 - NGUỒN HÀNG",
                "sender": "Thành viên nhóm",
                "_grouped_with_prev": True,
                "raw_text": "Mã ST493 🌹40%9T\nSố 14 ngõ 32 Chùa Hà, Cầu Giấy\n101 - 3tr vskk\n201 - 3tr8",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
                "_msg_time": t0 + timedelta(seconds=47),
            },
        ]
        paired, unmatched = _prepare_group_messages("STAR HOMES 3 - NGUỒN HÀNG", messages)
        self.assertEqual(len(paired), 1)
        self.assertEqual(len(paired[0]["images"]), 5)
        self.assertEqual(unmatched, [])

    def test_margot_grouped_delayed_album_attaches_to_room_via_sender_propagation(self):
        """MARGOT REALTY: Text gửi lúc 10:44, album ảnh/video nặng nằm trong cùng cụm gộp gửi lúc 11:11 vẫn ghép đúng phòng."""
        t0 = datetime(2026, 12, 6, 10, 44, 42, tzinfo=VIETNAM_TIMEZONE)
        messages = [
            {
                "group_name": "MARGOT REALTY - NGUỒN PHÒNG",
                "sender": "Trà My",
                "_sender_uid": "uid:9196491467582796184",
                "raw_text": "Mã M77\n🌷 40% HĐ 12TH\n🏠 Địa chỉ: 402/51 Mỹ Đình - Số nhà 6\n💳 Giá: 4tr8",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
                "_msg_time": t0,
            },
            {
                "group_name": "MARGOT REALTY - NGUỒN PHÒNG",
                "sender": "uid:9196491467582796184",
                "_sender_uid": "uid:9196491467582796184",
                "_grouped_with_prev": True,
                "raw_text": "00:37\n/-strong\n/-heart",
                "images": [{"url": f"https://zalo.example/mg_{i}.jpg", "path": f"mg_{i}.jpg"} for i in range(8)],
                "image_errors": [],
                "_is_text_candidate": False,
                "_msg_time": t0 + timedelta(minutes=26, seconds=39),
            },
        ]
        paired, unmatched = _prepare_group_messages("MARGOT REALTY - NGUỒN PHÒNG", messages)
        self.assertEqual(len(paired), 1)
        self.assertEqual(len(paired[0]["images"]), 8)
        self.assertEqual(unmatched, [])

    def test_onboarding_and_recalled_with_sender_name_are_ignored(self):
        from src.local_processor import is_ignorable_message
        ctv_guide = (
            "Ghi chú\n❌CTV phải đọc❌\n"
            "Ctv mới chưa biết làm ib Ánh hướng dẫn 🫶\n"
            "Mực /-rose bên 3MHOME = 100k"
        )
        self.assertTrue(is_ignorable_message(ctv_guide))
        self.assertTrue(is_ignorable_message("Phan Anh Vũ\nTin nhắn đã được thu hồi"))

    def test_media_scan_restores_scroll_position_so_step_does_not_skip_messages(self):
        """Đảm bảo khi quét bubble có ảnh ở đầu viewport, thanh cuộn được khôi phục lại đáy step trước khi cuộn bước kế tiếp."""
        class FakeLoc:
            def __init__(self, sel, items=None):
                self.sel = sel
                self.items = items or []

            @property
            def first(self):
                if self.sel.startswith("[data-zalo-scan-uid=") and self.items:
                    return self.items[0]
                return self

            def count(self):
                if self.sel in ("#contact-search-input",):
                    return 1
                if self.sel.startswith("[data-zalo-scan-uid="):
                    return len(self.items)
                return 0

            def is_visible(self):
                return self.sel == "#contact-search-input" or self.sel.startswith("exact:")

            def all(self):
                items = self.items() if callable(self.items) else self.items
                if self.sel.startswith("exact:"):
                    return [self]
                if self.sel.startswith(".message-view"):
                    return items
                return []

            def evaluate(self, *args, **kwargs):
                return []

            def locator(self, sel):
                return FakeLoc(sel, [])

            def click(self, **kwargs):
                return None

            def fill(self, *args, **kwargs):
                return None

        class ScrollSensitiveBubble:
            def __init__(self, uid, text, on_scroll_into_view=None):
                self.uid = uid
                self.text = text
                self._on_siv = on_scroll_into_view

            def count(self):
                return 1

            def inner_text(self, **kwargs):
                return self.text

            def evaluate(self, *args, **kwargs):
                return {"allReady": True, "readyCount": 1}

            def scroll_into_view_if_needed(self, **kwargs):
                if self._on_siv:
                    self._on_siv()

            def locator(self, sel):
                return FakeLoc(sel, [])

        class VirtualChatPage:
            def __init__(self):
                self.scroll_top = 1200
                self.scroll_height = 2000
                self.client_height = 800
                self.restore_calls = 0
                self.anchor_args = []
                self.keyboard = MagicMock()
                self.request = MagicMock()
                self.mouse = MagicMock()
                self.b_photo_top = ScrollSensitiveBubble(
                    "bb_msg_id_1796530002000",
                    "HD",
                    on_scroll_into_view=self._simulate_jump_to_top,
                )
                self.b_room_bottom = ScrollSensitiveBubble(
                    "bb_msg_id_1796530001000",
                    "Mã NVH500\n🏠 Địa chỉ: Ngõ 50 Cầu Giấy\n💰 Giá 5tr",
                )

            def _simulate_jump_to_top(self):
                # Giả lập scroll_into_view_if_needed kéo thẳng scrollTop về 0 làm lệch vị trí cuộn
                self.scroll_top = 0

            def goto(self, *args, **kwargs):
                return None

            def wait_for_timeout(self, ms):
                return None

            def evaluate(self, script, arg=None):
                if "saved.sh" in script and isinstance(arg, dict):
                    self.restore_calls += 1
                    gap = arg["sh"] - arg["st"]
                    self.scroll_top = self.scroll_height - gap
                    return None
                if "scrollHeight: el.scrollHeight" in script and "lastText" not in script:
                    return {"scrollTop": self.scroll_top, "clientHeight": self.client_height, "scrollHeight": self.scroll_height}
                if "return el ? { st: el.scrollTop" in script:
                    return {"st": self.scroll_top, "sh": self.scroll_height}
                if "anchorTop" in script:
                    if isinstance(arg, dict):
                        self.anchor_args.append(arg)
                    before = self.scroll_top
                    self.scroll_top = max(0, before - 360)
                    return {"before": before, "after": self.scroll_top, "step": 360}
                if isinstance(arg, str) and arg.startswith(".message-view"):
                    bubbles = [self.b_room_bottom, self.b_photo_top]
                    return [
                        {
                            "skip": False,
                            "uid": b.uid,
                            "qid": "",
                            "frameId": "",
                            "scanUid": b.uid,
                            "dateLabel": "",
                            "nextDateLabel": "",
                            "sender": "Sale V",
                            "senderUid": "7540438829725246365",
                            "groupedWithPrev": False,
                            "domTime": "",
                            "isGroupTime": False,
                            "imgSrcs": ["blob:https://chat.zalo.me/1"] if b is self.b_photo_top else [],
                            "albumTileCount": 1 if b is self.b_photo_top else 0,
                            "rawText": b.text,
                            "nonQuoteText": b.text,
                            "hasExpandBtn": False,
                            "hasMedia": b is self.b_photo_top,
                            "allImgsReady": False,
                            "hasSticker": False,
                            "hasPlusOverlay": False,
                            "plusCount": 0,
                        }
                        for b in bubbles
                    ]
                return None

            def locator(self, sel):
                if sel.startswith(".message-view"):
                    return FakeLoc(sel, [self.b_room_bottom, self.b_photo_top])
                if sel.startswith("[data-zalo-scan-uid="):
                    uid = sel.split('"')[1]
                    match = [b for b in (self.b_room_bottom, self.b_photo_top) if b.uid == uid]
                    return FakeLoc(sel, match)
                return FakeLoc(sel, [])

            def get_by_text(self, text, exact=False):
                return FakeLoc(f"exact:{text}", [self.b_room_bottom])

            def screenshot(self, **kwargs):
                return None

        page = VirtualChatPage()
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

        img_v = {"url": "https://zalo.example/v.jpg", "path": "v.jpg"}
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
            side_effect=lambda req, target, *args, **kwargs: (
                ([img_v], []) if target is page.b_photo_top else ([], [])
            ),
        ):
            collector = ZaloCollector.__new__(ZaloCollector)
            collector.headless = False
            msgs = collector.scan_group_messages(["NGUỒN PHÒNG NV HOME"])

        self.assertGreaterEqual(len(page.anchor_args), 1)
        first_anc = page.anchor_args[0].get("anc") if isinstance(page.anchor_args[0], dict) and "anc" in page.anchor_args[0] else page.anchor_args[0]
        self.assertIn(
            first_anc.get("uid"),
            {"bb_msg_id_1796530001000", "bb_msg_id_1796530002000"},
        )
        room_msgs = [m for m in msgs if m.get("_is_text_candidate")]
        self.assertEqual(len(room_msgs), 1)
        self.assertEqual([i["path"] for i in room_msgs[0]["images"]], ["v.jpg"])

    def test_embedded_js_evaluate_strings_have_no_unescaped_control_newlines(self):
        """Đảm bảo mọi chuỗi JS truyền vào evaluate() không chứa ký tự xuống dòng thật trong regex hoặc chuỗi nháy đơn."""
        import ast
        from pathlib import Path

        root = Path(__file__).resolve().parent.parent
        found_dom_snapshot_join = False
        for rel in ("src/zalo_collector.py", "src/zalo_images.py"):
            src = (root / rel).read_text(encoding="utf-8")
            tree = ast.parse(src)
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "evaluate"
                    and node.args
                ):
                    arg0 = node.args[0]
                    val = None
                    if isinstance(arg0, ast.Constant) and isinstance(arg0.value, str):
                        val = arg0.value
                    elif isinstance(arg0, ast.JoinedStr):
                        val = "".join(
                            v.value if isinstance(v, ast.Constant) and isinstance(v.value, str) else "/*EXPR*/"
                            for v in arg0.values
                        )
                    if val is None:
                        continue
                    if rel == "src/zalo_collector.py" and "parts.join('\\n')" in val:
                        found_dom_snapshot_join = True
                    for idx, line in enumerate(val.splitlines(), 1):
                        # Regex literal hoặc chuỗi đơn không được bị gãy dòng giữa chừng (vd: join(' hoặc replace(/^a\s*)
                        self.assertFalse(
                            line.rstrip().endswith(("join('", 'join("')),
                            f"{rel} evaluate L{node.lineno}+{idx}",
                        )
                        self.assertNotRegex(line, r"replace\(/[^/]*$", f"{rel} evaluate L{node.lineno}+{idx}")
        self.assertTrue(found_dom_snapshot_join)

    def test_per_sender_interleaved_pairing_prevents_cross_sale_contamination(self):
        """Sale A đăng bài -> Sale B chen tin + ảnh giữa -> Sale A gửi ảnh: tách luồng theo sender_uid để ghép đúng 100%."""
        t0 = datetime(2026, 12, 6, 19, 0, 0, tzinfo=VIETNAM_TIMEZONE)
        img_a = {"url": "https://zalo.example/a1.jpg", "path": "a1.jpg"}
        img_b = {"url": "https://zalo.example/b1.jpg", "path": "b1.jpg"}

        # Nhóm following (LAN GẤU HOME)
        following_msgs = [
            {
                "group_name": "NGUỒN HÀNG - LAN GẤU HOME",
                "sender": "Sale A",
                "_sender_uid": "uid:111111111111",
                "raw_text": "Mã LG101\n🏠 Địa chỉ: Ngõ 10 Láng Hạ\n💰 Giá 4tr5",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
                "_msg_time": t0,
            },
            {
                "group_name": "NGUỒN HÀNG - LAN GẤU HOME",
                "sender": "Sale B",
                "_sender_uid": "uid:222222222222",
                "raw_text": "Mã LG202\n🏠 Địa chỉ: Ngõ 20 Cầu Giấy\n💰 Giá 5tr",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
                "_msg_time": t0 + timedelta(seconds=10),
            },
            {
                "group_name": "NGUỒN HÀNG - LAN GẤU HOME",
                "sender": "Sale B",
                "_sender_uid": "uid:222222222222",
                "raw_text": "HD",
                "images": [img_b],
                "image_errors": [],
                "_is_text_candidate": False,
                "_msg_time": t0 + timedelta(seconds=15),
            },
            {
                "group_name": "NGUỒN HÀNG - LAN GẤU HOME",
                "sender": "Sale A",
                "_sender_uid": "uid:111111111111",
                "raw_text": "HD",
                "images": [img_a],
                "image_errors": [],
                "_is_text_candidate": False,
                "_msg_time": t0 + timedelta(seconds=25),
            },
        ]
        paired_f, unmatched_f = _prepare_group_messages("NGUỒN HÀNG - LAN GẤU HOME", following_msgs)
        self.assertEqual(len(paired_f), 2)
        self.assertEqual([i["path"] for i in paired_f[0]["images"]], ["a1.jpg"])
        self.assertEqual([i["path"] for i in paired_f[1]["images"]], ["b1.jpg"])
        self.assertEqual(unmatched_f, [])

        # Nhóm preceding (STAR HOMES 3): Sale A gửi ảnh -> Sale B chen tin + ảnh -> Sale A gửi bài text
        preceding_msgs = [
            {
                "group_name": "STAR HOMES 3 - NGUỒN HÀNG",
                "sender": "Sale A",
                "_sender_uid": "uid:111111111111",
                "raw_text": "HD",
                "images": [img_a],
                "image_errors": [],
                "_is_text_candidate": False,
                "_msg_time": t0,
            },
            {
                "group_name": "STAR HOMES 3 - NGUỒN HÀNG",
                "sender": "Sale B",
                "_sender_uid": "uid:222222222222",
                "raw_text": "HD",
                "images": [img_b],
                "image_errors": [],
                "_is_text_candidate": False,
                "_msg_time": t0 + timedelta(seconds=8),
            },
            {
                "group_name": "STAR HOMES 3 - NGUỒN HÀNG",
                "sender": "Sale B",
                "_sender_uid": "uid:222222222222",
                "raw_text": "Mã ST202\n🏠 Địa chỉ: Ngõ 20 Cầu Giấy\n💰 Giá 5tr",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
                "_msg_time": t0 + timedelta(seconds=14),
            },
            {
                "group_name": "STAR HOMES 3 - NGUỒN HÀNG",
                "sender": "Sale A",
                "_sender_uid": "uid:111111111111",
                "raw_text": "Mã ST101\n🏠 Địa chỉ: Ngõ 10 Láng Hạ\n💰 Giá 4tr5",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
                "_msg_time": t0 + timedelta(seconds=20),
            },
        ]
        paired_p, unmatched_p = _prepare_group_messages("STAR HOMES 3 - NGUỒN HÀNG", preceding_msgs)
        self.assertEqual(len(paired_p), 2)
        self.assertEqual([i["path"] for i in paired_p[0]["images"]], ["b1.jpg"])
        self.assertEqual([i["path"] for i in paired_p[1]["images"]], ["a1.jpg"])
        self.assertEqual(unmatched_p, [])

    def test_preceding_trailing_photos_do_not_bleed_into_room_with_existing_images(self):
        """Nhóm ảnh gửi trước: chùm ảnh thừa ở cuối không được ghép dồn vào phòng trước đó đã có ảnh."""
        t0 = datetime(2026, 12, 6, 19, 0, 0, tzinfo=VIETNAM_TIMEZONE)
        messages = [
            {
                "group_name": "STAR HOMES 3 - NGUỒN HÀNG",
                "sender": "Sale A",
                "raw_text": "HD",
                "images": [{"url": "https://zalo.example/r1.jpg", "path": "r1.jpg"}],
                "image_errors": [],
                "_is_text_candidate": False,
                "_msg_time": t0,
            },
            {
                "group_name": "STAR HOMES 3 - NGUỒN HÀNG",
                "sender": "Sale A",
                "raw_text": "Mã ST100\n🏠 Địa chỉ: Ngõ 10 Tây Sơn\n💰 Giá 4tr",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
                "_msg_time": t0 + timedelta(seconds=10),
            },
            {
                "group_name": "STAR HOMES 3 - NGUỒN HÀNG",
                "sender": "Sale A",
                "raw_text": "HD",
                "images": [{"url": "https://zalo.example/next_room.jpg", "path": "next_room.jpg"}],
                "image_errors": [],
                "_is_text_candidate": False,
                "_msg_time": t0 + timedelta(seconds=30),
            },
        ]
        paired, unmatched = _prepare_group_messages("STAR HOMES 3 - NGUỒN HÀNG", messages)
        self.assertEqual(len(paired), 1)
        self.assertEqual([i["path"] for i in paired[0]["images"]], ["r1.jpg"])
        self.assertEqual(len(unmatched), 1)
        self.assertEqual([i["path"] for i in unmatched[0]["images"]], ["next_room.jpg"])

    def test_chat_page_transcript_rejects_pinned_ghi_chu_multi_listing_dump(self):
        """Container .message-view bắt đầu bằng 'Ghi chú' chứa nhiều mã phòng khác nhau phải bị nhận diện là transcript."""
        from src.zalo_pairing import _is_chat_page_transcript

        multi_room_dump = (
            "Ghi chú\n❌CTV phải đọc❌\nHôm nay\n"
            "Mã A199_01\n🏢 Địa chỉ : Ngõ 195 Cầu Diễn\n💰 Giá 4tr5\n"
            "Mã A199_02\n🏢 Địa chỉ : Ngõ 80 Xuân Phương\n💰 Giá 4tr8"
        )
        self.assertTrue(_is_chat_page_transcript(multi_room_dump))

        single_room = "Mã A199_01\n🏢 Địa chỉ : Ngõ 195 Cầu Diễn\n💰 Giá 4tr5"
        self.assertFalse(_is_chat_page_transcript(single_room))

    def test_same_listing_code_caption_not_treated_as_new_listing_boundary(self):
        """Caption ảnh mở đầu bằng 'Mã NH500' trùng với mã bài đăng đang gom không được bị ngắt ranh giới."""
        from src.zalo_pairing import _is_different_listing_boundary

        target = "Mã NH500\n🏠 Địa chỉ: Ngõ 68 Cầu Giấy\n💰 Giá 5tr"
        caption = "Mã NH500\nẢnh thực tế phòng"
        self.assertFalse(_is_different_listing_boundary(caption, target))

        different_room = "Mã NH501\nẢnh thực tế phòng"
        self.assertTrue(_is_different_listing_boundary(different_room, target))

    def test_indexeddb_metadata_enriches_timestamp_sender_uid_and_sticker_boundary(self):
        """IndexedDB zdb_* metadata bổ sung chính xác sendDttm, fromUid và originMsgType=chat.sticker."""
        t_room = datetime(2026, 12, 6, 20, 10, 0, tzinfo=VIETNAM_TIMEZONE)
        ts_room_ms = int(t_room.timestamp() * 1000)
        ts_photo_ms = ts_room_ms + 20_000
        ts_sticker_ms = ts_room_ms + 30_000
        ts_other_photo_ms = ts_room_ms + 40_000

        class FakeLoc:
            def __init__(self, sel, items=None):
                self.sel = sel
                self.items = items or []

            @property
            def first(self):
                return self.items[0] if (self.sel.startswith("[data-zalo-scan-uid=") and self.items) else self

            def count(self):
                if self.sel == "#contact-search-input":
                    return 1
                if self.sel.startswith("[data-zalo-scan-uid="):
                    return len(self.items)
                return 0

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

        class IdbBubble:
            def __init__(self, uid, qid, text, has_media=False):
                self.uid = uid
                self.qid = qid
                self.text = text
                self.has_media = has_media

            def count(self):
                return 1

            def inner_text(self, **kwargs):
                return self.text

            def evaluate(self, *args, **kwargs):
                return {"allReady": True, "readyCount": 1}

            def scroll_into_view_if_needed(self, **kwargs):
                return None

            def locator(self, sel):
                return FakeLoc(sel, [])

        b_room = IdbBubble("bb_1", "1001@msg", "Mã MG10\n🏠 Địa chỉ: 10 Mỹ Đình\n💰 Giá 5tr")
        b_p1 = IdbBubble("bb_2", "1002@msg", "HD", has_media=True)
        b_stk = IdbBubble("bb_3", "1003@msg", "", has_media=False)
        b_p2 = IdbBubble("bb_4", "1004@msg", "HD", has_media=True)
        # Bubble đầu có chứa token nhóm g999 để kích hoạt tra cứu IndexedDB
        b_room.uid = f"bb_msg_id_{ts_room_ms}_777000111222_g999"

        bubbles = [b_room, b_p1, b_stk, b_p2]

        class IdbPage:
            def __init__(self):
                self.keyboard = MagicMock()
                self.request = MagicMock()
                self.mouse = MagicMock()

            def goto(self, *args, **kwargs):
                return None

            def wait_for_timeout(self, ms):
                return None

            def evaluate(self, script, arg=None):
                if "indexedDB.databases" in script:
                    return {
                        "by_msg_id": {
                            "1001": {"sendDttm": ts_room_ms, "fromUid": "777000111222", "msgId": "1001", "originMsgType": "webchat"},
                            "1002": {"sendDttm": ts_photo_ms, "fromUid": "777000111222", "msgId": "1002", "originMsgType": "chat.photo"},
                            "1003": {"sendDttm": ts_sticker_ms, "fromUid": "777000111222", "msgId": "1003", "originMsgType": "chat.sticker"},
                            "1004": {"sendDttm": ts_other_photo_ms, "fromUid": "777000111222", "msgId": "1004", "originMsgType": "chat.photo"},
                        },
                        "by_ts_uid": {},
                        "newest_ts": ts_other_photo_ms,
                        "oldest_ts": ts_room_ms,
                        "count": 4,
                    }
                if isinstance(arg, str) and arg.startswith(".message-view"):
                    return [
                        {
                            "skip": False,
                            "uid": b.uid,
                            "qid": b.qid,
                            "frameId": "",
                            "scanUid": b.uid,
                            "rectTop": idx * 100,
                            "inViewport": True,
                            "dateLabel": "",
                            "nextDateLabel": "",
                            "sender": "",
                            "senderUid": "",
                            "groupedWithPrev": False,
                            "domTime": "",
                            "isGroupTime": False,
                            "imgSrcs": ["https://zalo.example/1.jpg"] if b.has_media else [],
                            "albumTileCount": 1 if b.has_media else 0,
                            "rawText": b.text,
                            "nonQuoteText": b.text,
                            "hasExpandBtn": False,
                            "hasMedia": b.has_media,
                            "allImgsReady": True,
                            "hasSticker": False,
                            "hasPlusOverlay": False,
                            "plusCount": 0,
                        }
                        for idx, b in enumerate(bubbles)
                    ]
                return None

            def locator(self, sel):
                if sel.startswith(".message-view"):
                    return FakeLoc(sel, bubbles)
                if sel.startswith("[data-zalo-scan-uid="):
                    suid = sel.split('"')[1]
                    return FakeLoc(sel, [b for b in bubbles if b.uid == suid])
                return FakeLoc(sel, [])

            def get_by_text(self, text, exact=False):
                return FakeLoc(f"exact:{text}", [b_room])

            def screenshot(self, **kwargs):
                return None

        page = IdbPage()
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

        img1 = {"url": "https://zalo.example/p1.jpg", "path": "p1.jpg"}
        img2 = {"url": "https://zalo.example/p2.jpg", "path": "p2.jpg"}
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
            side_effect=lambda req, target, *args, **kwargs: (
                ([img1], []) if target is b_p1 else (([img2], []) if target is b_p2 else ([], []))
            ),
        ):
            collector = ZaloCollector.__new__(ZaloCollector)
            collector.headless = False
            msgs = collector.scan_group_messages(["MARGOT REALTY - NGUỒN PHÒNG"])

        rooms = [m for m in msgs if m.get("_is_text_candidate")]
        unmatched = [m for m in msgs if m.get("_unmatched_images")]
        self.assertEqual(len(rooms), 1)
        self.assertEqual([i["path"] for i in rooms[0]["images"]], ["p1.jpg"])
        # Ảnh b_p2 nằm sau sticker (nhận diện qua IndexedDB chat.sticker) không được ghép nhầm vào phòng
        self.assertEqual(len(unmatched), 1)
        self.assertEqual([i["path"] for i in unmatched[0]["images"]], ["p2.jpg"])

    def test_reposted_existing_messages_newer_than_since_cutoff_and_pinned_top_node_do_not_stop_scroll(self):
        """Tin đăng lại trùng hash nhưng mới hơn since_cutoff và node đầu cố định không được dừng cuộn sớm."""
        since_time = datetime(2026, 12, 6, 18, 0, 0, tzinfo=VIETNAM_TIMEZONE)
        t_repost = datetime(2026, 12, 6, 20, 0, 0, tzinfo=VIETNAM_TIMEZONE)
        t_new = datetime(2026, 12, 6, 18, 30, 0, tzinfo=VIETNAM_TIMEZONE)

        repost_texts = [
            f"Mã RP{i}\n🏠 Địa chỉ: Ngõ {10 + i} Cầu Giấy\n💰 Giá 4tr"
            for i in range(6)
        ]
        target_new_text = "Mã NEW99\n🏠 Địa chỉ: Ngõ 99 Xuân Thủy\n💰 Giá 5tr"
        existing = {compute_hash(t, "NGUỒN PHÒNG NV HOME") for t in repost_texts}

        class FakeLoc:
            def __init__(self, sel, items=None):
                self.sel = sel
                self.items = items or []

            @property
            def first(self):
                return self

            def count(self):
                return 1 if self.sel == "#contact-search-input" else 0

            def is_visible(self):
                return self.sel == "#contact-search-input" or self.sel.startswith("exact:")

            def all(self):
                items = self.items() if callable(self.items) else self.items
                if self.sel.startswith("exact:"):
                    return [self]
                if self.sel.startswith(".message-view"):
                    return items
                return []

            def evaluate(self, *args, **kwargs):
                return []

            def locator(self, sel):
                return FakeLoc(sel, [])

            def click(self, **kwargs):
                return None

            def fill(self, *args, **kwargs):
                return None

        class SimpleB:
            def __init__(self, uid, ts_ms, text):
                self.uid = uid
                self.ts_ms = ts_ms
                self.text = text

            def inner_text(self, **kwargs):
                return self.text

            def evaluate(self, *args, **kwargs):
                return []

            def scroll_into_view_if_needed(self, **kwargs):
                return None

            def locator(self, sel):
                return FakeLoc(sel, [])

        repost_bubbles = [
            SimpleB(f"bb_msg_id_{int((t_repost + timedelta(minutes=i)).timestamp() * 1000)}_111_g1", int((t_repost + timedelta(minutes=i)).timestamp() * 1000), txt)
            for i, txt in enumerate(repost_texts)
        ]
        new_bubble = SimpleB(
            f"bb_msg_id_{int(t_new.timestamp() * 1000)}_111_g1",
            int(t_new.timestamp() * 1000),
            target_new_text,
        )

        class VirtualScrollPage:
            def __init__(self):
                self.step = 0
                self.scroll_top = 1600
                self.keyboard = MagicMock()
                self.request = MagicMock()
                self.mouse = MagicMock()

            def goto(self, *args, **kwargs):
                return None

            def wait_for_timeout(self, ms):
                return None

            def evaluate(self, script, arg=None):
                if "anchorTop" in script:
                    self.step += 1
                    before = self.scroll_top
                    self.scroll_top = max(0, before - 400)
                    return {"before": before, "after": self.scroll_top, "step": 400}
                if "topKey" in script:
                    # Giả lập node đầu giữ nguyên (tin ghim) hoặc scrollTop vẫn đang dịch chuyển
                    return {
                        "count": 6,
                        "topKey": "pinned_notice" if self.step < 3 else new_bubble.uid,
                        "sh": 2000,
                        "st": self.scroll_top,
                    }
                if isinstance(arg, str) and arg.startswith(".message-view"):
                    cur = repost_bubbles if self.step < 3 else [new_bubble] + repost_bubbles[:2]
                    return [
                        {
                            "skip": False,
                            "uid": b.uid,
                            "qid": "",
                            "frameId": "",
                            "scanUid": b.uid,
                            "rectTop": idx * 100,
                            "inViewport": True,
                            "dateLabel": "",
                            "nextDateLabel": "",
                            "sender": "Sale NV",
                            "senderUid": "111",
                            "groupedWithPrev": False,
                            "domTime": "",
                            "isGroupTime": False,
                            "imgSrcs": [],
                            "albumTileCount": 0,
                            "rawText": b.text,
                            "nonQuoteText": b.text,
                            "hasExpandBtn": False,
                            "hasMedia": False,
                            "allImgsReady": True,
                            "hasSticker": False,
                            "hasPlusOverlay": False,
                            "plusCount": 0,
                        }
                        for idx, b in enumerate(cur)
                    ]
                return None

            def locator(self, sel):
                if sel.startswith(".message-view"):
                    return FakeLoc(sel, lambda: repost_bubbles if self.step < 3 else [new_bubble] + repost_bubbles[:2])
                return FakeLoc(sel, [])

            def get_by_text(self, text, exact=False):
                return FakeLoc(f"exact:{text}", repost_bubbles)

            def screenshot(self, **kwargs):
                return None

        page = VirtualScrollPage()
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

        with patch.dict(
            sys.modules,
            {"playwright": playwright_module, "playwright.sync_api": sync_module},
        ), patch("src.zalo_collector.time.sleep"), patch(
            "src.zalo_collector.get_existing_message_hashes", return_value=existing
        ), patch(
            "src.zalo_collector.get_last_scan_time", return_value=since_time
        ), patch.object(ZaloCollector, "_save_message_images", return_value=([], [])):
            collector = ZaloCollector.__new__(ZaloCollector)
            collector.headless = False
            msgs = collector.scan_group_messages(["NGUỒN PHÒNG NV HOME"])

        room_msgs = [m for m in msgs if m.get("_is_text_candidate")]
        # Sau mốc quét: cả 6 tin đăng lại (cliMsgId mới) và 1 tin mới NEW99 đều được thu thập, không dừng cuộn sớm
        self.assertEqual(len(room_msgs), 7)
        self.assertTrue(any("NEW99" in m["raw_text"] and not m.get("_is_repost") for m in room_msgs))
        self.assertEqual(sum(1 for m in room_msgs if m.get("_is_repost")), 6)

    def test_has_multiple_listing_addresses_ignores_same_address_with_inline_quote_fields(self):
        from src.zalo_pairing import _has_multiple_listing_addresses

        quoted_same_room = (
            "Lan Gấu\n"
            "Hh 40 Check in 1/9 🏡 Địa chỉ : Số 51 Ngõ 242 Đường Láng - Đống Đa ⏰ Trống : P602 , 302\n"
            "Hh 40\n"
            "🏡 Địa chỉ : Số 51 Ngõ 242 Đường Láng - Đống Đa\n"
            "🎍 giá : 8tr5"
        )
        self.assertFalse(_has_multiple_listing_addresses(quoted_same_room))

    def test_preceding_images_flushed_on_non_candidate_text_gap(self):
        from src.zalo_pairing import _prepare_group_messages

        base = datetime(2026, 12, 6, 20, 0, 0, tzinfo=VIETNAM_TIMEZONE)
        messages = [
            {
                "group_name": "Nguồn hàng 3m home (04)",
                "sender": "Ngọc Ánh",
                "_sender_uid": "uid:1001",
                "_msg_time": base,
                "raw_text": "",
                "images": [{"path": "p1_a.jpg"}],
                "image_errors": [],
                "_is_text_candidate": False,
            },
            {
                "group_name": "Nguồn hàng 3m home (04)",
                "sender": "Ngọc Ánh",
                "_sender_uid": "uid:1001",
                "_msg_time": base + timedelta(seconds=10),
                "raw_text": "Thông báo cập nhật bảng hàng chiều nay cho anh em CTV",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": False,
            },
            {
                "group_name": "Nguồn hàng 3m home (04)",
                "sender": "Ngọc Ánh",
                "_sender_uid": "uid:1001",
                "_msg_time": base + timedelta(seconds=20),
                "raw_text": "",
                "images": [{"path": "p2_a.jpg"}],
                "image_errors": [],
                "_is_text_candidate": False,
            },
            {
                "group_name": "Nguồn hàng 3m home (04)",
                "sender": "Ngọc Ánh",
                "_sender_uid": "uid:1001",
                "_msg_time": base + timedelta(seconds=25),
                "raw_text": "Mã A999\n🏢 Địa chỉ : 123 Cầu Giấy\n💰 Giá : 5tr",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
            },
        ]
        paired, unmatched = _prepare_group_messages("Nguồn hàng 3m home (04)", messages)
        self.assertEqual(len(paired), 1)
        self.assertEqual([i["path"] for i in paired[0]["images"]], ["p2_a.jpg"])
        self.assertEqual(len(unmatched), 1)
        self.assertEqual([i["path"] for i in unmatched[0]["images"]], ["p1_a.jpg"])

    def test_following_group_recovers_leading_orphan_images_from_same_sender(self):
        from src.zalo_pairing import _prepare_group_messages

        base = datetime(2026, 12, 6, 21, 0, 0, tzinfo=VIETNAM_TIMEZONE)
        messages = [
            {
                "group_name": "NGUỒN HÀNG - LAN GẤU HOME",
                "sender": "Lan Gấu",
                "_sender_uid": "uid:2002",
                "_msg_time": base,
                "raw_text": "",
                "images": [{"path": "orphan_1.jpg"}, {"path": "orphan_2.jpg"}],
                "image_errors": [],
                "_is_text_candidate": False,
            },
            {
                "group_name": "NGUỒN HÀNG - LAN GẤU HOME",
                "sender": "Lan Gấu",
                "_sender_uid": "uid:2002",
                "_msg_time": base + timedelta(seconds=30),
                "raw_text": "Hh 40\n🏡 Địa chỉ : 51 Ngõ 242 Đường Láng\n🎍 giá : 8tr5",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
            },
        ]
        paired, unmatched = _prepare_group_messages("NGUỒN HÀNG - LAN GẤU HOME", messages)
        self.assertEqual(len(paired), 1)
        self.assertEqual([i["path"] for i in paired[0]["images"]], ["orphan_1.jpg", "orphan_2.jpg"])
        self.assertEqual(unmatched, [])

    def test_nearby_stops_before_services_furniture_and_notes(self):
        from src.local_processor import _extract_listing_details

        raw = (
            "Mã: A215_24LEQUYDON\n"
            "Địa chỉ: Lê Quý Đôn - Hai Bà Trưng\n"
            "Gần:\n"
            "Trục đường Lê Quý Đôn / Lò Đúc: 100m\n"
            "Bệnh viện 108: 400m\n"
            "LƯU Ý\n"
            "Thanh toán 1 cọc 1 - HĐ 12 tháng\n"
            "Nội thất cơ bản: thang máy, giường, tủ\n"
            "Điện 4k3 nước 150k wifi 100k/p\n"
        )
        details = _extract_listing_details(raw, "Lê Quý Đôn - Hai Bà Trưng")
        self.assertEqual(
            details["nearby"],
            "Trục đường Lê Quý Đôn / Lò Đúc: 100m; Bệnh viện 108: 400m",
        )

    def test_extract_address_ignores_uu_diem_vi_tri_promo_line(self):
        from src.local_processor import _extract_address

        raw = (
            "ƯU ĐIỂM VỊ TRÍ: CỰC ĐẸP Ô TÔ ĐUA TRƯỚC NHÀ GẦN HỒ GẦN NGOẠI GIAO ĐOÀN "
            "ƯU TIÊN KHÁCH CÓ Ô TÔ có nhiều bãi xe quanh đây\n"
            "Giá: 7.5 triệu/tháng\n"
        )
        self.assertEqual(_extract_address(raw), "")

    def test_existing_room_streak_ignores_non_listing_chatter_and_stops_scroll(self):
        """Tin hội thoại không phải phòng trọ xen giữa không được reset bộ đếm dừng cuộn,
        và tin trùng kế thừa giờ cũ hơn since_cutoff vẫn dừng cuộn đúng."""
        since_time = datetime(2026, 12, 6, 20, 0, 0, tzinfo=VIETNAM_TIMEZONE)
        t_old = datetime(2026, 12, 6, 19, 30, 0, tzinfo=VIETNAM_TIMEZONE)
        group = "NGUỒN HÀNG - LAN GẤU HOME"

        old_rooms = [
            f"Mã LG{i}\n🏠 Địa chỉ: Ngõ {10 + i} Cầu Giấy\n💰 Giá 4tr{i}"
            for i in range(5)
        ]
        chatter = "Mọi người check lại giúp em bảng hàng chiều nay với ạ"
        new_room = "Mã LG999\n🏠 Địa chỉ: Ngõ 99 Xuân Thủy\n💰 Giá 5tr2\n20:30"
        existing = {compute_hash(t, group) for t in old_rooms}

        class FakeLoc:
            def __init__(self, sel, items=None):
                self.sel = sel
                self.items = items or []

            @property
            def first(self):
                return self

            def count(self):
                return 1 if self.sel == "#contact-search-input" else 0

            def is_visible(self):
                return self.sel == "#contact-search-input" or self.sel.startswith("exact:")

            def all(self):
                items = self.items() if callable(self.items) else self.items
                if self.sel.startswith("exact:"):
                    return [self]
                if self.sel.startswith(".message-view"):
                    return items
                return []

            def evaluate(self, *args, **kwargs):
                return []

            def locator(self, sel):
                return FakeLoc(sel, [])

            def click(self, **kwargs):
                return None

            def fill(self, *args, **kwargs):
                return None

        class SimpleB:
            def __init__(self, uid, text, dom_t=""):
                self.uid = uid
                self.text = text
                self.dom_t = dom_t

            def inner_text(self, **kwargs):
                return self.text

            def evaluate(self, *args, **kwargs):
                return []

            def scroll_into_view_if_needed(self, **kwargs):
                return None

            def locator(self, sel):
                return FakeLoc(sel, [])

        # Thứ tự từ trên xuống dưới: tin rất cũ (không được quét) -> 5 phòng cũ xen tin hội thoại -> 1 phòng mới
        very_old = SimpleB("b_very_old", "Mã OLD0\n🏠 Địa chỉ: Ngõ 1 Láng\n💰 Giá 3tr")
        mid_old = [
            SimpleB("b0", old_rooms[0], t_old.strftime("%H:%M")),
            SimpleB("b1", old_rooms[1]),
            SimpleB("b_chat", chatter),
            SimpleB("b2", old_rooms[2]),
            SimpleB("b3", old_rooms[3]),
            SimpleB("b4", old_rooms[4]),
        ]
        b_new = SimpleB("b_new", new_room, "20:30")

        class ScrollTestPage:
            def __init__(self):
                self.step = 0
                self.scroll_top = 1200
                self.keyboard = MagicMock()
                self.request = MagicMock()
                self.mouse = MagicMock()

            def goto(self, *args, **kwargs):
                return None

            def wait_for_timeout(self, ms):
                return None

            def evaluate(self, script, arg=None):
                if "anchorTop" in script:
                    self.step += 1
                    before = self.scroll_top
                    self.scroll_top = max(0, before - 400)
                    return {"before": before, "after": self.scroll_top, "step": 400}
                if "topKey" in script:
                    return {"count": 4, "topKey": f"k_{self.step}", "sh": 1600, "st": self.scroll_top}
                if isinstance(arg, str) and arg.startswith(".message-view"):
                    if self.step == 0:
                        cur = [mid_old[3], mid_old[4], b_new]
                    elif self.step == 1:
                        cur = mid_old + [b_new]
                    else:
                        cur = [very_old] + mid_old
                    return [
                        {
                            "skip": False,
                            "uid": b.uid,
                            "qid": "",
                            "frameId": "",
                            "scanUid": b.uid,
                            "rectTop": idx * 100,
                            "inViewport": True,
                            "dateLabel": "06/12/2026" if b is b_new else "",
                            "nextDateLabel": "",
                            "sender": "Lan Gấu",
                            "senderUid": "111",
                            "groupedWithPrev": False,
                            "domTime": b.dom_t,
                            "isGroupTime": False,
                            "imgSrcs": [],
                            "albumTileCount": 0,
                            "rawText": b.text,
                            "nonQuoteText": b.text,
                            "hasExpandBtn": False,
                            "hasMedia": False,
                            "allImgsReady": True,
                            "hasSticker": False,
                            "hasPlusOverlay": False,
                            "plusCount": 0,
                        }
                        for idx, b in enumerate(cur)
                    ]
                return None

            def locator(self, sel):
                if sel.startswith(".message-view"):
                    return FakeLoc(sel, lambda: [mid_old[3], mid_old[4], b_new] if self.step == 0 else (mid_old + [b_new] if self.step == 1 else [very_old] + mid_old))
                return FakeLoc(sel, [])

            def get_by_text(self, text, exact=False):
                return FakeLoc(f"exact:{text}", [b_new])

            def screenshot(self, **kwargs):
                return None

        page = ScrollTestPage()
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

        with patch.dict(
            sys.modules,
            {"playwright": playwright_module, "playwright.sync_api": sync_module},
        ), patch("src.zalo_collector.time.sleep"), patch(
            "src.zalo_collector.get_existing_message_hashes", return_value=existing
        ), patch(
            "src.zalo_collector.get_last_scan_time", return_value=since_time
        ), patch.object(ZaloCollector, "_save_message_images", return_value=([], [])):
            collector = ZaloCollector.__new__(ZaloCollector)
            collector.headless = False
            msgs = collector.scan_group_messages([group])

        room_msgs = [m for m in msgs if m.get("_is_text_candidate")]
        self.assertEqual(len(room_msgs), 1)
        self.assertIn("LG999", room_msgs[0]["raw_text"])
        self.assertLessEqual(page.step, 1)

    def test_preceding_consecutive_rooms_within_90s_do_not_steal_next_room_photos(self):
        """Phương án 1: Nhóm gửi ảnh trước (3m home): các phòng liên tiếp trong 90s cùng cụm gộp không được hút ảnh của phòng kế sau."""
        t0 = datetime(2026, 12, 7, 10, 44, 0, tzinfo=VIETNAM_TIMEZONE)
        messages = [
            {
                "group_name": "Nguồn hàng 3m home (04)",
                "sender": "Dương Ngọc Ánhh",
                "_sender_uid": "uid:999000111",
                "_grouped_with_prev": False,
                "_msg_time": t0,
                "raw_text": "",
                "images": [{"path": "p1.jpg"}],
                "image_errors": [],
                "_is_text_candidate": False,
            },
            {
                "group_name": "Nguồn hàng 3m home (04)",
                "sender": "Dương Ngọc Ánhh",
                "_sender_uid": "uid:999000111",
                "_grouped_with_prev": True,
                "_msg_time": t0 + timedelta(seconds=5),
                "raw_text": "Mã A217_295thuykhue_03 🌹 max\n🏢 Địa chỉ : Ngõ 295 Thuỵ Khuê\n💰 Giá : 5tr8",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
            },
            {
                "group_name": "Nguồn hàng 3m home (04)",
                "sender": "Dương Ngọc Ánhh",
                "_sender_uid": "uid:999000111",
                "_grouped_with_prev": True,
                "_msg_time": t0 + timedelta(seconds=12),
                "raw_text": "",
                "images": [{"path": "p2.jpg"}],
                "image_errors": [],
                "_is_text_candidate": False,
            },
            {
                "group_name": "Nguồn hàng 3m home (04)",
                "sender": "Dương Ngọc Ánhh",
                "_sender_uid": "uid:999000111",
                "_grouped_with_prev": True,
                "_msg_time": t0 + timedelta(seconds=18),
                "raw_text": "Mã A217_295thuykhue_02 🌹 max\n🏢 Địa chỉ : Ngõ 295 Thuỵ Khuê\n💰 Giá : 6tr5",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
            },
            {
                "group_name": "Nguồn hàng 3m home (04)",
                "sender": "Dương Ngọc Ánhh",
                "_sender_uid": "uid:999000111",
                "_grouped_with_prev": True,
                "_msg_time": t0 + timedelta(seconds=25),
                "raw_text": "",
                "images": [{"path": "p3.jpg"}],
                "image_errors": [],
                "_is_text_candidate": False,
            },
            {
                "group_name": "Nguồn hàng 3m home (04)",
                "sender": "Dương Ngọc Ánhh",
                "_sender_uid": "uid:999000111",
                "_grouped_with_prev": True,
                "_msg_time": t0 + timedelta(seconds=30),
                "raw_text": "Mã A217_9daotan_101 🌹 max\n🏢 Địa chỉ : Ngõ 9 Đào Tấn\n💰 Giá : 4tr5",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
            },
        ]
        paired, unmatched = _prepare_group_messages("Nguồn hàng 3m home (04)", messages)
        self.assertEqual(len(paired), 3)
        self.assertEqual([i["path"] for i in paired[0]["images"]], ["p1.jpg"])
        self.assertEqual([i["path"] for i in paired[1]["images"]], ["p2.jpg"])
        self.assertEqual([i["path"] for i in paired[2]["images"]], ["p3.jpg"])
        self.assertEqual(unmatched, [])

    def test_extract_listing_codes_and_same_listing_boundary_check(self):
        """Phương án 2 & 3: Không bắt nhầm '🌹 max'/'Hoàng Mai' thành mã, phân biệt trùng mã khác địa chỉ, và không tự chặn chính mình."""
        from src.zalo_pairing import _extract_listing_codes, _is_different_listing_boundary

        txt_truc01 = "Mã Q052_142/9cnguyendinhhoan_truc01 🌹 max\n🏢 Địa chỉ : 9C Ngõ 142 Nguyễn Đình Hoàn\n💰 Giá : 7tr5"
        txt_truc02 = "Mã Q052_142/9cnguyendinhhoan_truc02 🌹 max\n🏢 Địa chỉ : 9C Ngõ 142 Nguyễn Đình Hoàn\n💰 Giá : 7tr2"
        self.assertEqual(_extract_listing_codes(txt_truc01), {"q052_142/9cnguyendinhhoan_truc01"})
        self.assertEqual(_extract_listing_codes(txt_truc02), {"q052_142/9cnguyendinhhoan_truc02"})
        self.assertTrue(_is_different_listing_boundary(txt_truc01, txt_truc02))

        txt_hoang_mai = "Địa chỉ: Ngõ 244 Trịnh Đình Cửu Hoàng Mai\n💰 Giá: 4tr"
        self.assertEqual(_extract_listing_codes(txt_hoang_mai), set())

        # Cùng mã NH434 nhưng khác địa chỉ -> phải nhận diện là 2 bài đăng khác nhau
        nh_a = "Mã : NH434\n🏠 Địa chỉ : 47 ngách 116 ngõ Trại Cá, Hai Bà Trưng\n💰 Giá : 4tr"
        nh_b = "Mã : NH434\n🏠 Địa chỉ : 105 Đình Thôn - Mỹ Đình\n💰 Giá : 5tr"
        self.assertTrue(_is_different_listing_boundary(nh_a, nh_b))

        # Phương án 3: Truyền cùng 1 bài đăng không có 'Mã' (LAN GẤU HOME) -> không được tự trả về True
        lan_gau_room = (
            "Hh 40\n🏡 Địa chỉ : Số 51 Ngõ 242 Đường Láng - Đống Đa\n"
            "🎍 giá : 8tr5\n🎍 Phòng : 2n1k (35m2)\n🎍 Thang Máy"
        )
        self.assertFalse(_is_different_listing_boundary(lan_gau_room, lan_gau_room))

    def test_auto_heal_recovers_exact_match_and_blocks_already_owned_images(self):
        """Phương án 2 & 3: auto_heal khôi phục đúng ảnh trùng hash của phòng trống, nhưng không gắn ảnh đã thuộc phòng khác."""
        import tempfile
        import src.database as db_mod

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_root = Path(tmpdir)
            img_dir = tmp_root / "data" / "zalo_images"
            img_dir.mkdir(parents=True, exist_ok=True)
            owned_rel = "data/zalo_images/owned.jpg"
            missing_rel = "data/zalo_images/missing.jpg"
            (tmp_root / owned_rel).write_bytes(b"owned_bytes")
            (tmp_root / missing_rel).write_bytes(b"missing_bytes")

            db_file = tmp_root / "data" / "test.db"
            orig_db_path = db_mod.DB_PATH
            orig_manual_dir = db_mod.MANUAL_IMAGE_DIR
            try:
                db_mod.DB_PATH = db_file
                db_mod.MANUAL_IMAGE_DIR = img_dir
                db_mod.init_db()
                # Monkeypatch Path(__file__).resolve().parent.parent used inside auto_heal via symlink? Instead place files under repo? No, use mock or check!
            finally:
                db_mod.DB_PATH = orig_db_path
                db_mod.MANUAL_IMAGE_DIR = orig_manual_dir

        # Test trực tiếp trên DB tạm với ảnh nằm trong thư mục scratch tạm của repo nếu cần, hoặc patch Path
        with tempfile.TemporaryDirectory() as tmpdir:
            db_file = Path(tmpdir) / "test.db"
            repo_img_dir = Path(db_mod.__file__).resolve().parent.parent / "data" / "zalo_images"
            repo_img_dir.mkdir(parents=True, exist_ok=True)
            f_owned = repo_img_dir / "__test_owned_heal.jpg"
            f_missing = repo_img_dir / "__test_missing_heal.jpg"
            f_owned.write_bytes(b"owned")
            f_missing.write_bytes(b"missing")
            orig_db_path = db_mod.DB_PATH
            try:
                db_mod.DB_PATH = db_file
                db_mod.init_db()
                grp = "NGUỒN HÀNG - LAN GẤU HOME"
                txt_owned = "Hh 40\n🏡 Địa chỉ : 10 Cầu Giấy\n🎍 giá : 5tr\n🎍 Phòng : Studio"
                txt_empty = "Hh 40\n🏡 Địa chỉ : 51 Ngõ 242 Đường Láng\n🎍 giá : 8tr5\n🎍 Phòng : 2n1k"

                raw1 = db_mod.insert_raw_message(grp, "Lan Gấu", txt_owned, [{"path": "data/zalo_images/__test_owned_heal.jpg"}])
                db_mod.insert_room(raw1, grp, {"original_text": txt_owned, "images": [{"path": "data/zalo_images/__test_owned_heal.jpg"}]})

                raw2 = db_mod.insert_raw_message(grp, "Lan Gấu", txt_empty, [])
                room2_id = db_mod.insert_room(raw2, grp, {"original_text": txt_empty, "images": []})

                # Pending 1: chứa ảnh của phòng 1 (phải bị chặn không gắn sang phòng 2)
                db_mod.save_pending_room_images(grp, txt_empty, [{"path": "data/zalo_images/__test_owned_heal.jpg"}])
                # Pending 2: đúng ảnh của phòng 2 với nội dung giống hệt phòng 2
                db_mod.save_pending_room_images(grp, txt_empty, [{"path": "data/zalo_images/__test_missing_heal.jpg"}])

                healed = db_mod.auto_heal_missing_room_images()
                self.assertEqual(healed, 1)
                r2 = db_mod.get_room_by_id(room2_id)
                self.assertEqual([im["path"] for im in r2["images"]], ["data/zalo_images/__test_missing_heal.jpg"])
            finally:
                db_mod.DB_PATH = orig_db_path
                f_owned.unlink(missing_ok=True)
                f_missing.unlink(missing_ok=True)

    def test_duplicate_listing_suppresses_following_images_and_yields_new_cluster(self):
        """Phương án 5 & 6: Tin phòng cũ trùng hash chặn ảnh đi kèm chảy sang phòng mới; phòng không ảnh nhường cụm ảnh mới cho phòng kế sau."""
        t0 = datetime(2026, 12, 7, 10, 0, tzinfo=VIETNAM_TIMEZONE)
        messages = [
            {
                "group_name": "NGUỒN HÀNG - LAN GẤU HOME",
                "sender": "Sale A",
                "_sender_uid": "uid:111",
                "_grouped_with_prev": False,
                "_msg_time": t0,
                "_is_boundary_only": True,
                "_is_duplicate_listing": True,
                "raw_text": "Hh 40\n🏡 Địa chỉ : 100 Láng\n💰 Giá 4tr",
            },
            {
                "group_name": "NGUỒN HÀNG - LAN GẤU HOME",
                "sender": "Sale A",
                "_sender_uid": "uid:111",
                "_grouped_with_prev": True,
                "_msg_time": t0 + timedelta(seconds=10),
                "raw_text": "HD",
                "images": [{"path": "old_room.jpg"}],
                "image_errors": [],
                "_is_text_candidate": False,
            },
            {
                "group_name": "NGUỒN HÀNG - LAN GẤU HOME",
                "sender": "Sale A",
                "_sender_uid": "uid:111",
                "_grouped_with_prev": False,
                "_msg_time": t0 + timedelta(minutes=2),
                "raw_text": "Hh 40\n🏡 Địa chỉ : 200 Cầu Giấy\n💰 Giá 5tr",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
            },
        ]
        paired, unmatched = _prepare_group_messages("NGUỒN HÀNG - LAN GẤU HOME", messages)
        self.assertEqual(len(paired), 1)
        self.assertEqual(paired[0]["images"], [])
        self.assertEqual(unmatched, [])

        # Phương án 6: Phòng A (không ảnh) không được nuốt cụm ảnh mới ngay trước Phòng B
        msgs_yield = [
            {
                "group_name": "NGUỒN HÀNG - LAN GẤU HOME",
                "sender": "Sale A",
                "_sender_uid": "uid:111",
                "_grouped_with_prev": False,
                "_msg_time": t0,
                "raw_text": "Hh 40\n🏡 Địa chỉ : 10 Xuân Thủy\n💰 Giá 4tr",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
            },
            {
                "group_name": "NGUỒN HÀNG - LAN GẤU HOME",
                "sender": "Sale A",
                "_sender_uid": "uid:111",
                "_grouped_with_prev": False,
                "_msg_time": t0 + timedelta(seconds=20),
                "raw_text": "HD",
                "images": [{"path": "room_b.jpg"}],
                "image_errors": [],
                "_is_text_candidate": False,
            },
            {
                "group_name": "NGUỒN HÀNG - LAN GẤU HOME",
                "sender": "Sale A",
                "_sender_uid": "uid:111",
                "_grouped_with_prev": True,
                "_msg_time": t0 + timedelta(seconds=30),
                "raw_text": "Hh 40\n🏡 Địa chỉ : 20 Duy Tân\n💰 Giá 6tr",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
            },
        ]
        paired_y, unmatched_y = _prepare_group_messages("NGUỒN HÀNG - LAN GẤU HOME", msgs_yield)
        self.assertEqual(len(paired_y), 2)
        self.assertEqual(paired_y[0]["images"], [])
        self.assertEqual([i["path"] for i in paired_y[1]["images"]], ["room_b.jpg"])
        self.assertEqual(unmatched_y, [])

    def test_app_lazy_rendering_preserves_full_room_list_and_prevents_ws_queue_overflow(self):
        """Đảm bảo app.py hiển thị đầy đủ danh sách phòng của lần quét với lazy expander/tabs
        và nâng giới hạn hàng đợi WebSocket để không bao giờ bị treo 'Stop' khi có >100 phòng."""
        import ast
        from pathlib import Path

        app_path = Path(__file__).resolve().parent.parent / "app.py"
        src = app_path.read_text(encoding="utf-8")
        tree = ast.parse(src)

        has_ws_queue_helper = False
        has_lazy_tabs = False
        has_full_rooms_loop = False
        has_lazy_room_expander = False
        caption_text_areas_without_default_value = 0

        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "_ensure_streamlit_ws_queue_capacity":
                has_ws_queue_helper = True
            elif isinstance(node, ast.For):
                if (
                    isinstance(node.target, ast.Name)
                    and node.target.id == "r"
                    and isinstance(node.iter, ast.Name)
                    and node.iter.id == "rooms"
                ):
                    has_full_rooms_loop = True
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                kw_map = {kw.arg: kw.value for kw in node.keywords if kw.arg}
                if node.func.attr == "tabs":
                    if (
                        "on_change" in kw_map
                        and isinstance(kw_map["on_change"], ast.Constant)
                        and kw_map["on_change"].value == "rerun"
                    ):
                        has_lazy_tabs = True
                elif node.func.attr == "expander":
                    if (
                        "on_change" in kw_map
                        and isinstance(kw_map["on_change"], ast.Constant)
                        and kw_map["on_change"].value == "rerun"
                        and "key" in kw_map
                        and "studio_room_exp_" in ast.unparse(kw_map["key"])
                    ):
                        has_lazy_room_expander = True
                elif node.func.attr == "text_area":
                    if "key" in kw_map and ast.unparse(kw_map["key"]) in {"fb_key", "threads_key"}:
                        self.assertNotIn(
                            "value",
                            kw_map,
                            "st.text_area với key fb_key/threads_key không được truyền thêm value= gây cảnh báo Session State API",
                        )
                        caption_text_areas_without_default_value += 1

        self.assertTrue(has_ws_queue_helper)
        self.assertTrue(has_lazy_tabs)
        self.assertTrue(has_full_rooms_loop)
        self.assertTrue(has_lazy_room_expander)
        self.assertEqual(caption_text_areas_without_default_value, 2)

    def test_strip_reaction_tokens_returns_cleaned_text(self):
        from src.zalo_pairing import _strip_reaction_tokens

        self.assertEqual(_strip_reaction_tokens("P201\n9\n/-strong\n/-heart"), "P201")
        self.assertEqual(_strip_reaction_tokens(":o\n10\n/-strong\n:>"), "")
        self.assertTrue(ZaloCollector._is_sub_album_label("22m2 - 5tr\n:o\n9\n/-strong"))
        self.assertTrue(ZaloCollector._is_sub_album_label("Studio 6tr3\n/-heart"))
        self.assertFalse(ZaloCollector._is_boundary_non_candidate("22m2 - 5tr\n:o\n9\n/-strong\n/-heart"))

    def test_out_of_stock_with_reaction_still_acts_as_boundary(self):
        self.assertTrue(
            ZaloCollector._is_boundary_non_candidate("Hết phòng nhé\n9\n/-strong\n/-heart")
        )

    def test_lan_gau_sub_labels_with_reaction_do_not_split_albums_230(self):
        t0 = datetime(2026, 12, 7, 15, 37, 1, tzinfo=VIETNAM_TIMEZONE)
        grp = "NGUỒN HÀNG - LAN GẤU HOME"
        lbl1 = "22m2 - 5tr\n:o\n9\n/-strong\n/-heart"
        lbl2 = "25m2 - 5tr4"
        messages = [
            {
                "group_name": grp,
                "sender": "Lan Gấu",
                "_sender_uid": "uid:2853958216773964451",
                "_grouped_with_prev": False,
                "_msg_time": t0,
                "raw_text": (
                    "HH 40\n🎉 KHAI TRƯƠNG CĂN HỘ DỊCH VỤ MỚI\n"
                    "📍 Vị trí: Thông giữa ngõ 99 Hoa Bằng và ngõ 315 Nguyễn Khang\n"
                    "▪️ 22m² – Phòng khép kín: 5 triệu/tháng\n"
                    "▪️ 25m² – Cửa sổ thông thoáng: 5,4 triệu/tháng"
                ),
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
            },
            {
                "group_name": grp,
                "sender": "Lan Gấu",
                "_sender_uid": "uid:2853958216773964451",
                "_grouped_with_prev": True,
                "_msg_time": t0 + timedelta(seconds=10),
                "raw_text": lbl1,
                "images": [],
                "image_errors": [],
                "_is_text_candidate": False,
                "_is_boundary_only": ZaloCollector._is_boundary_non_candidate(lbl1),
            },
            {
                "group_name": grp,
                "sender": "Lan Gấu",
                "_sender_uid": "uid:2853958216773964451",
                "_grouped_with_prev": True,
                "_msg_time": t0 + timedelta(seconds=20),
                "raw_text": "HD",
                "images": [{"path": f"a1_{i}.jpg"} for i in range(4)],
                "image_errors": [],
                "_is_text_candidate": False,
            },
            {
                "group_name": grp,
                "sender": "Lan Gấu",
                "_sender_uid": "uid:2853958216773964451",
                "_grouped_with_prev": True,
                "_msg_time": t0 + timedelta(seconds=35),
                "raw_text": lbl2,
                "images": [],
                "image_errors": [],
                "_is_text_candidate": False,
                "_is_boundary_only": ZaloCollector._is_boundary_non_candidate(lbl2),
            },
            {
                "group_name": grp,
                "sender": "Lan Gấu",
                "_sender_uid": "uid:2853958216773964451",
                "_grouped_with_prev": True,
                "_msg_time": t0 + timedelta(seconds=50),
                "raw_text": "HD",
                "images": [{"path": f"a2_{i}.jpg"} for i in range(4)],
                "image_errors": [],
                "_is_text_candidate": False,
            },
        ]
        paired, unmatched = _prepare_group_messages(grp, messages)
        self.assertEqual(len(paired), 1)
        self.assertEqual(len(paired[0]["images"]), 8)
        self.assertEqual(unmatched, [])

    def test_virtual_list_shrinking_scroll_height_scans_all_14_preceding_rooms_in_order(self):
        """Mô phỏng virtual list (scrollHeight co lại khi cuộn): 14 bài nhóm ảnh-gửi-trước phải quét đủ 14 phòng đúng thứ tự."""
        group = "STAR HOMES 3 - NGUỒN HÀNG"
        t_base = datetime(2026, 12, 7, 12, 30, 0, tzinfo=VIETNAM_TIMEZONE)

        class FakeLoc:
            def __init__(self, sel, items):
                self.sel = sel
                self._items = items

            def _get(self):
                return self._items() if callable(self._items) else self._items

            def count(self):
                return len(self._get())

            @property
            def first(self):
                items = self._get()
                return items[0] if items else FakeLoc(self.sel, [])

            def all(self):
                return list(self._get())

            def is_visible(self, **kwargs):
                return len(self._get()) > 0

            def locator(self, sel):
                return FakeLoc(sel, [])

            def click(self, **kwargs):
                return None

            def fill(self, *args, **kwargs):
                return None

        class VBubble:
            def __init__(self, uid, text, has_media=False, room_idx=None):
                self.uid = uid
                self.text = text
                self.has_media = has_media
                self.room_idx = room_idx

            def count(self):
                return 1

            def is_visible(self, **kwargs):
                return True

            def click(self, **kwargs):
                return None

            def inner_text(self, **kwargs):
                return self.text

            def evaluate(self, *args, **kwargs):
                return []

            def scroll_into_view_if_needed(self, **kwargs):
                return None

            def locator(self, sel):
                return FakeLoc(sel, [])

        # 14 bài (mỗi bài gồm 1 bubble ảnh + 1 bubble text)
        all_bubbles = []
        for idx in range(14):
            ts_img = int((t_base + timedelta(minutes=idx * 10)).timestamp() * 1000)
            ts_txt = int((t_base + timedelta(minutes=idx * 10, seconds=20)).timestamp() * 1000)
            all_bubbles.append(VBubble(f"bb_msg_id_{ts_img}", "", has_media=True, room_idx=idx))
            all_bubbles.append(
                VBubble(
                    f"bb_msg_id_{ts_txt}",
                    f"Mã ST{100 + idx}\n🏠 Địa chỉ: Ngõ {10 + idx} Láng\n💰 Giá {3 + (idx % 3)}tr",
                    has_media=False,
                    room_idx=idx,
                )
            )

        class VirtualShrinkingPage:
            def __init__(self):
                # Virtual window: tổng 28 bubble, mỗi bubble cao 200px.
                # Ở bước 0, scrollTop ở đáy; mỗi bước anchor lùi lên 4 bubble (2 phòng) với overlap 2 bubble.
                self.top_idx = max(0, len(all_bubbles) - 6)
                self.scroll_height = 5600
                self.scroll_top = 4400
                self.keyboard = MagicMock()
                self.request = MagicMock()
                self.mouse = MagicMock()

            def goto(self, *args, **kwargs):
                return None

            def wait_for_timeout(self, ms):
                return None

            def _visible_slice(self):
                end = min(len(all_bubbles), self.top_idx + 8)
                return all_bubbles[self.top_idx:end]

            def evaluate(self, script, arg=None):
                if "scrollIntoView" in script and "lastText" in script:
                    return {
                        "scrollTop": self.scroll_top,
                        "scrollHeight": self.scroll_height,
                        "clientHeight": 800,
                        "bubbleCount": 6,
                        "lastText": all_bubbles[-1].text[-40:],
                    }
                if "anchorTop" in script:
                    before = self.scroll_top
                    # Giả lập Zalo unmount node đáy làm scrollHeight co lại
                    self.scroll_height = max(1600, self.scroll_height - 400)
                    self.top_idx = max(0, self.top_idx - 4)
                    self.scroll_top = max(0, self.top_idx * 200)
                    return {"before": before, "after": self.scroll_top, "step": 400, "anchored": True}
                if "topKey" in script:
                    vis = self._visible_slice()
                    return {
                        "count": len(vis),
                        "topKey": vis[0].uid if vis else "",
                        "sh": self.scroll_height,
                        "st": self.scroll_top,
                    }
                if isinstance(arg, str) and arg.startswith(".message-view"):
                    vis = self._visible_slice()
                    return [
                        {
                            "skip": False,
                            "uid": b.uid,
                            "qid": "",
                            "frameId": "",
                            "scanUid": b.uid,
                            "rectTop": i * 200,
                            "inViewport": i < 6,
                            "inScanBand": i < 6,
                            "dateLabel": "07/12/2026",
                            "nextDateLabel": "",
                            "sender": "Nguyễn Thị Huệ",
                            "senderUid": "111222333444",
                            "groupedWithPrev": False,
                            "domTime": "",
                            "isGroupTime": False,
                            "imgSrcs": [f"https://zalo.example/st_{b.room_idx}.jpg"] if b.has_media else [],
                            "albumTileCount": 1 if b.has_media else 0,
                            "rawText": b.text,
                            "nonQuoteText": b.text,
                            "hasExpandBtn": False,
                            "hasMedia": b.has_media,
                            "allImgsReady": True,
                            "hasSticker": False,
                            "hasPlusOverlay": False,
                            "plusCount": 0,
                        }
                        for i, b in enumerate(vis)
                    ]
                return None

            def locator(self, sel):
                if sel == "#contact-search-input":
                    return FakeLoc(sel, [FakeLoc(sel, [all_bubbles[-1]])])
                if sel.startswith(".message-view"):
                    return FakeLoc(sel, self._visible_slice)
                if sel.startswith("#bb_msg_id_"):
                    uid = sel[1:]
                    return FakeLoc(sel, [b for b in all_bubbles if b.uid == uid])
                return FakeLoc(sel, [])

            def get_by_text(self, text, exact=False):
                return FakeLoc(f"exact:{text}", [all_bubbles[-1]])

            def screenshot(self, **kwargs):
                return None

        page = VirtualShrinkingPage()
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
            side_effect=lambda req, target, *args, **kwargs: (
                ([{"url": f"https://zalo.example/st_{target.room_idx}.jpg", "path": f"st_{target.room_idx}.jpg"}], [])
                if getattr(target, "has_media", False)
                else ([], [])
            ),
        ):
            collector = ZaloCollector.__new__(ZaloCollector)
            collector.headless = False
            msgs = collector.scan_group_messages([group], max_messages_per_group=30)

        room_msgs = [m for m in msgs if m.get("_is_text_candidate")]
        self.assertEqual(len(room_msgs), 14)
        for idx, rm in enumerate(room_msgs):
            self.assertIn(f"ST{100 + idx}", rm["raw_text"])
            self.assertEqual([im["path"] for im in rm["images"]], [f"st_{idx}.jpg"])

    def test_unmounted_bb_msg_id_shell_deferred_then_scanned_when_mounted(self):
        """Vỏ bb_msg_id_* chưa mount ở bước 0 phải được giữ lại và quét khi mount ở bước 1."""
        group = "STAR HOMES 3 - NGUỒN HÀNG"
        t0 = datetime(2026, 12, 7, 15, 0, 0, tzinfo=VIETNAM_TIMEZONE)
        ts_photo = int(t0.timestamp() * 1000)
        ts_text = int((t0 + timedelta(seconds=15)).timestamp() * 1000)

        class FakeLoc:
            def __init__(self, sel, items):
                self.sel = sel
                self._items = items

            def _get(self):
                return self._items() if callable(self._items) else self._items

            def count(self):
                return len(self._get())

            @property
            def first(self):
                items = self._get()
                return items[0] if items else FakeLoc(self.sel, [])

            def all(self):
                return list(self._get())

            def is_visible(self, **kwargs):
                return len(self._get()) > 0

            def locator(self, sel):
                return FakeLoc(sel, [])

            def click(self, **kwargs):
                return None

            def fill(self, *args, **kwargs):
                return None

        class ShellBubble:
            def __init__(self, uid, text):
                self.uid = uid
                self.text = text

            def count(self):
                return 1

            def is_visible(self, **kwargs):
                return True

            def click(self, **kwargs):
                return None

            def inner_text(self, **kwargs):
                return self.text

            def evaluate(self, *args, **kwargs):
                return []

            def scroll_into_view_if_needed(self, **kwargs):
                return None

            def locator(self, sel):
                return FakeLoc(sel, [])

        b_photo = ShellBubble(f"bb_msg_id_{ts_photo}", "")
        b_text = ShellBubble(f"bb_msg_id_{ts_text}", "Mã ST777\n🏠 Địa chỉ: Ngõ 77 Cầu Giấy\n💰 Giá 4tr")

        class ShellMountPage:
            def __init__(self):
                self.step = 0
                self.scroll_top = 400
                self.keyboard = MagicMock()
                self.request = MagicMock()
                self.mouse = MagicMock()

            def goto(self, *args, **kwargs):
                return None

            def wait_for_timeout(self, ms):
                return None

            def evaluate(self, script, arg=None):
                if "anchorTop" in script:
                    self.step += 1
                    before = self.scroll_top
                    self.scroll_top = max(0, before - 200)
                    return {"before": before, "after": self.scroll_top, "step": 200}
                if "topKey" in script:
                    return {"count": 2, "topKey": f"k_{self.step}", "sh": 800, "st": self.scroll_top}
                if isinstance(arg, str) and arg.startswith(".message-view"):
                    mounted = self.step >= 1
                    return [
                        {
                            "skip": False,
                            "uid": b_photo.uid,
                            "qid": "q_photo" if mounted else "",
                            "frameId": "",
                            "scanUid": b_photo.uid,
                            "rectTop": 100,
                            "inViewport": True,
                            "inScanBand": True,
                            "dateLabel": "07/12/2026",
                            "nextDateLabel": "",
                            "sender": "Nguyễn Thị Huệ",
                            "senderUid": "111222333444",
                            "groupedWithPrev": False,
                            "domTime": "",
                            "isGroupTime": False,
                            "imgSrcs": ["https://zalo.example/mounted.jpg"] if mounted else [],
                            "albumTileCount": 1 if mounted else 0,
                            "rawText": "",
                            "nonQuoteText": "",
                            "hasExpandBtn": False,
                            "hasMedia": mounted,
                            "allImgsReady": mounted,
                            "hasSticker": False,
                            "hasPlusOverlay": False,
                            "plusCount": 0,
                        },
                        {
                            "skip": False,
                            "uid": b_text.uid,
                            "qid": "q_text",
                            "frameId": "",
                            "scanUid": b_text.uid,
                            "rectTop": 300,
                            "inViewport": True,
                            "inScanBand": True,
                            "dateLabel": "07/12/2026",
                            "nextDateLabel": "",
                            "sender": "Nguyễn Thị Huệ",
                            "senderUid": "111222333444",
                            "groupedWithPrev": True,
                            "domTime": "",
                            "isGroupTime": False,
                            "imgSrcs": [],
                            "albumTileCount": 0,
                            "rawText": b_text.text,
                            "nonQuoteText": b_text.text,
                            "hasExpandBtn": False,
                            "hasMedia": False,
                            "allImgsReady": True,
                            "hasSticker": False,
                            "hasPlusOverlay": False,
                            "plusCount": 0,
                        },
                    ]
                return None

            def locator(self, sel):
                if sel == "#contact-search-input":
                    return FakeLoc(sel, [FakeLoc(sel, [b_text])])
                if sel.startswith(".message-view"):
                    return FakeLoc(sel, [b_photo, b_text])
                if sel == f"#{b_photo.uid}":
                    return FakeLoc(sel, [b_photo])
                if sel == f"#{b_text.uid}":
                    return FakeLoc(sel, [b_text])
                return FakeLoc(sel, [])

            def get_by_text(self, text, exact=False):
                return FakeLoc(f"exact:{text}", [b_text])

            def screenshot(self, **kwargs):
                return None

        page = ShellMountPage()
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
            side_effect=lambda req, target, *args, **kwargs: (
                ([{"url": "https://zalo.example/mounted.jpg", "path": "mounted.jpg"}], [])
                if target is b_photo
                else ([], [])
            ),
        ):
            collector = ZaloCollector.__new__(ZaloCollector)
            collector.headless = False
            msgs = collector.scan_group_messages([group], max_messages_per_group=10)

        room_msgs = [m for m in msgs if m.get("_is_text_candidate")]
        self.assertEqual(len(room_msgs), 1)
        self.assertEqual([im["path"] for im in room_msgs[0]["images"]], ["mounted.jpg"])

    def test_page_images_adjacent_photo_bubble_with_long_sender_name_not_rejected(self):
        room_msg = {
            "raw_text": "🌹12th 40%\nMã : NH422\n🏠 Địa chỉ : Số 7 Ngõ 376 Thuỵ Khuê - Tây Hồ\n💰 Giá 4tr8",
            "sender": "Nguyễn Thị Minh Phương",
            "images": [],
            "image_errors": [],
            "_is_text_candidate": True,
            "_bubble_index": 0,
        }
        bubble_records = [
            {
                "bubble_index": 0,
                "bubble_key": "id:bb_0",
                "raw_text": room_msg["raw_text"],
                "sender": "Nguyễn Thị Minh Phương",
                "is_text_candidate": True,
            },
            {
                "bubble_index": 1,
                "bubble_key": "id:bb_1",
                "raw_text": "a\nNguyễn Thị Minh Phương\n10:25",
                "sender": "Nguyễn Thị Minh Phương",
                "is_text_candidate": False,
            },
        ]
        page_images = [
            {
                "url": "https://zalo.example/long_sender_photo.jpg",
                "path": "long_sender_photo.jpg",
                "source_text": "a\nNguyễn Thị Minh Phương\n10:25",
                "source_bubble_key": "id:bb_1",
                "source_bubble_index": 1,
            }
        ]

        unmatched = _pair_page_images_with_messages(
            "NEW HOMES 03 🏡",
            page_images,
            bubble_records,
            [room_msg],
        )

        self.assertEqual(unmatched, [])
        self.assertEqual([im["path"] for im in room_msg["images"]], ["long_sender_photo.jpg"])

    def test_room_367_does_not_yield_images_when_next_room_has_following_images(self):
        from src.zalo_pairing import _prepare_group_messages

        base_t = datetime(2026, 4, 15, 2, 36, 11)
        messages = [
            {
                "group_name": "NEW HOMES 03 🏡",
                "sender": "Bùi Thu Hằng",
                "raw_text": "NH422 Số 7 Ngõ 376/39/31 Thuỵ Khuê - Tây Hồ\nGiá 4tr5",
                "images": [],
                "_is_text_candidate": True,
                "_msg_time": base_t,
                "_grouped_with_prev": False,
            },
            {
                "group_name": "NEW HOMES 03 🏡",
                "sender": "Bùi Thu Hằng",
                "raw_text": "a\nBùi Thu Hằng",
                "images": [{"url": f"https://zalo.example/r367_{i}.jpg", "path": f"r367_{i}.jpg"} for i in range(8)],
                "_is_text_candidate": False,
                "_msg_time": base_t + timedelta(seconds=2),
                "_grouped_with_prev": False,
            },
            {
                "group_name": "NEW HOMES 03 🏡",
                "sender": "Bùi Thu Hằng",
                "raw_text": "NH423 Số 10 Ngõ 12 Đào Tấn - Ba Đình\nGiá 5tr",
                "images": [],
                "_is_text_candidate": True,
                "_msg_time": base_t + timedelta(seconds=6),
                "_grouped_with_prev": True,
            },
            {
                "group_name": "NEW HOMES 03 🏡",
                "sender": "Bùi Thu Hằng",
                "raw_text": "",
                "images": [{"url": "https://zalo.example/r368_0.jpg", "path": "r368_0.jpg"}],
                "_is_text_candidate": False,
                "_msg_time": base_t + timedelta(seconds=13),
                "_grouped_with_prev": True,
            },
        ]

        paired, pending = _prepare_group_messages("NEW HOMES 03 🏡", messages)
        self.assertEqual(len(pending), 0)
        self.assertEqual(len(paired), 2)
        self.assertEqual(len(paired[0]["images"]), 8)
        self.assertEqual(len(paired[1]["images"]), 1)

    def test_unify_sender_identities_bridges_missing_sender_uid(self):
        from src.zalo_pairing import _prepare_group_messages

        base_t = datetime(2026, 4, 15, 10, 0, 0)
        messages = [
            {
                "group_name": "Nguồn hàng 3m home (04)",
                "sender": "Ngọc Ánh",
                "_sender_uid": "",
                "raw_text": "Phòng 301 Ngõ 10 Láng Hạ\nGiá 4tr",
                "images": [],
                "_is_text_candidate": True,
                "_msg_time": base_t,
                "_grouped_with_prev": False,
            },
            {
                "group_name": "Nguồn hàng 3m home (04)",
                "sender": "Ngọc Ánh",
                "_sender_uid": "uid_anh_123",
                "raw_text": "",
                "images": [{"url": "https://zalo.example/anh_1.jpg", "path": "anh_1.jpg"}],
                "_is_text_candidate": False,
                "_msg_time": base_t + timedelta(seconds=5),
                "_grouped_with_prev": False,
            },
        ]

        paired, pending = _prepare_group_messages("Nguồn hàng 3m home (04)", messages)
        self.assertEqual(len(pending), 0)
        self.assertEqual(len(paired), 1)
        self.assertEqual([im["path"] for im in paired[0]["images"]], ["anh_1.jpg"])

    def test_is_ignored_image_url_filters_ava_grp_talk(self):
        from src.zalo_pairing import is_ignored_image_url

        self.assertTrue(is_ignored_image_url("https://s120-ava-grp-talk.zadn.vn/abc123.jpg"))

    def test_room_1967_sender_marker_between_next_room_and_images_does_not_steal_prev_room_images(self):
        """ID 1967 (NEW HOMES 03): sender_marker ('Trục 01-5tr3') thiếu _grouped_with_prev không làm nhầm phòng sau thiếu ảnh."""
        t0 = datetime(2026, 12, 16, 10, 18, 35, tzinfo=VIETNAM_TIMEZONE)
        messages = [
            {
                "group_name": "NEW HOMES 03 🏡",
                "sender": "Bùi Thu Hằng",
                "_sender_uid": "",
                "_grouped_with_prev": True,
                "raw_text": "🌹12th 40%\nMã : NH981\n🏡 Địa chỉ : Số nhà 26 ngõ 296 Lĩnh Nam - Hoàng Mai",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
                "_msg_time": t0,
            },
            {
                "group_name": "NEW HOMES 03 🏡",
                "sender": "Bùi Thu Hằng",
                "_sender_uid": "uid:5206622329208416121",
                "_grouped_with_prev": False,
                "raw_text": "a\nBùi Thu Hằng\n00:59",
                "images": [{"url": f"https://zalo.example/r1967_{i}.jpg", "path": f"r1967_{i}.jpg"} for i in range(5)],
                "image_errors": [],
                "_is_text_candidate": False,
                "_msg_time": t0 + timedelta(seconds=2),
            },
            {
                "group_name": "NEW HOMES 03 🏡",
                "sender": "Bùi Thu Hằng",
                "_sender_uid": "",
                "_grouped_with_prev": True,
                "raw_text": "🌹12th 40%\nMã : NH981\n🏡 Địa chỉ : Số nhà 35 ngõ 260 ngõ Chợ Khâm Thiên - Đống Đa",
                "images": [],
                "image_errors": [],
                "_is_text_candidate": True,
                "_msg_time": t0 + timedelta(seconds=6),
            },
            {
                "_is_sender_marker": True,
                "raw_text": "Trục 01-5tr3",
                "sender": "Bùi Thu Hằng",
                "_msg_time": t0 + timedelta(seconds=10),
            },
            {
                "group_name": "NEW HOMES 03 🏡",
                "sender": "Bùi Thu Hằng",
                "_sender_uid": "uid:5206622329208416121",
                "_grouped_with_prev": True,
                "raw_text": "00:47",
                "images": [{"url": f"https://zalo.example/r1968a_{i}.jpg", "path": f"r1968a_{i}.jpg"} for i in range(5)],
                "image_errors": [],
                "_is_text_candidate": False,
                "_msg_time": t0 + timedelta(seconds=13),
            },
            {
                "_is_sender_marker": True,
                "raw_text": "Trục02-5tr1",
                "sender": "Bùi Thu Hằng",
                "_msg_time": t0 + timedelta(seconds=17),
            },
            {
                "group_name": "NEW HOMES 03 🏡",
                "sender": "Bùi Thu Hằng",
                "_sender_uid": "uid:5206622329208416121",
                "_grouped_with_prev": True,
                "raw_text": "",
                "images": [{"url": f"https://zalo.example/r1968b_{i}.jpg", "path": f"r1968b_{i}.jpg"} for i in range(4)],
                "image_errors": [],
                "_is_text_candidate": False,
                "_msg_time": t0 + timedelta(seconds=19),
            },
        ]
        paired, unmatched = _prepare_group_messages("NEW HOMES 03 🏡", messages)
        self.assertEqual(len(paired), 2)
        self.assertEqual(len(paired[0]["images"]), 5)
        self.assertEqual(len(paired[1]["images"]), 9)
        self.assertEqual(unmatched, [])

    def test_room_1916_sub_album_label_allows_full_do_and_rejects_full_phong(self):
        """ID 1916 (LAN GẤU HOME): 'P503 - Giá 7tr3 ( Full Đồ ) ...' là nhãn phòng con, không phải ranh giới hết phòng."""
        self.assertTrue(
            ZaloCollector._is_sub_album_label(
                "P503 - Giá 7tr3  ( Full Đồ ) . giá 6tr7 ( Nội thất cơ bản )"
            )
        )
        self.assertFalse(
            ZaloCollector._is_boundary_non_candidate(
                "P503 - Giá 7tr3  ( Full Đồ ) . giá 6tr7 ( Nội thất cơ bản )"
            )
        )
        self.assertFalse(ZaloCollector._is_sub_album_label("P503 đã full phòng"))
        self.assertFalse(ZaloCollector._is_sub_album_label("Tòa này hết phòng rồi"))

    def test_stable_message_key_matches_with_or_without_sender_prefix(self):
        """ID 1817 (STAR HOMES 3): Khóa retry ổn định khớp nhau dù lượt 1 có tên người gửi còn lượt 2 bị gộp không có tên."""
        msg_pass1 = {
            "group_name": "STAR HOMES 3 - NGUỒN HÀNG",
            "cli_msg_id": "1797396226979",
            "raw_text": "Nguyễn\xa0Hải\xa0Yến\nMã ST274(kiên)\n🌹30%\n🏡Địa chỉ số 21 Dịch Vọng",
        }
        msg_pass2 = {
            "group_name": "STAR HOMES 3 - NGUỒN HÀNG",
            "cli_msg_id": "1797396226979",
            "raw_text": "Mã ST274(kiên)\n🌹30%\n🏡Địa chỉ số 21 Dịch Vọng",
        }
        self.assertEqual(
            ZaloCollector._stable_message_key("STAR HOMES 3 - NGUỒN HÀNG", msg_pass1),
            ZaloCollector._stable_message_key("STAR HOMES 3 - NGUỒN HÀNG", msg_pass2),
        )
        # Fallback khi không có cli_msg_id vẫn khớp nhờ _strip_zalo_reactions cắt dòng tên người gửi
        msg_no_cli_1 = {**msg_pass1, "cli_msg_id": ""}
        msg_no_cli_2 = {**msg_pass2, "cli_msg_id": ""}
        self.assertEqual(
            ZaloCollector._stable_message_key("STAR HOMES 3 - NGUỒN HÀNG", msg_no_cli_1),
            ZaloCollector._stable_message_key("STAR HOMES 3 - NGUỒN HÀNG", msg_no_cli_2),
        )

    def test_retry_pass_recovers_missed_rooms_while_skipping_pass1_succeeded_rooms(self):
        """STAR HOMES 3 Pass 2: Lượt retry vừa retry phòng lỗi, vừa thu nhận phòng bị sót ở lượt 1, không gọi lại phòng đã thành công."""
        class FakeLoc:
            def __init__(self, sel, items=None):
                self.sel = sel
                self.items = items or []

            @property
            def first(self):
                return self

            def count(self):
                return 1 if self.sel == "#contact-search-input" else 0

            def is_visible(self):
                return self.sel == "#contact-search-input" or self.sel.startswith("exact:")

            def all(self):
                items = self.items() if callable(self.items) else self.items
                if self.sel.startswith("exact:"):
                    return [self]
                if self.sel.startswith(".message-view"):
                    return items
                return []

            def evaluate(self, *args, **kwargs):
                return []

            def locator(self, sel):
                return FakeLoc(sel, [])

            def click(self, **kwargs):
                return None

            def fill(self, *args, **kwargs):
                return None

        class SimpleBubble:
            def __init__(self, uid, text):
                self.uid = uid
                self.text = text

            def inner_text(self, **kwargs):
                return self.text

            def evaluate(self, *args, **kwargs):
                return ""

            def scroll_into_view_if_needed(self, **kwargs):
                return None

            def locator(self, sel):
                return FakeLoc(sel, [])

        b_ok = SimpleBubble("bb_msg_id_1797400000001", "Mã ST100\n🏠 Địa chỉ: Ngõ 10 Cầu Giấy\n💰 Giá 4tr")
        b_fail = SimpleBubble("bb_msg_id_1797400000002", "Nguyễn Hải Yến\nMã ST274\n🏠 Địa chỉ: Ngõ 37 Dịch Vọng\n💰 Giá 3tr9")
        b_fail_p2 = SimpleBubble("bb_msg_id_1797400000002", "Mã ST274\n🏠 Địa chỉ: Ngõ 37 Dịch Vọng\n💰 Giá 3tr9")
        b_missed = SimpleBubble("bb_msg_id_1797400000003", "Mã ST530\n🏠 Địa chỉ: Ngõ 127 Hào Nam\n💰 Giá 5tr")

        pass_counter = {"n": 0}

        class TwoPassPage:
            def __init__(self):
                self.keyboard = MagicMock()
                self.request = MagicMock()
                self.mouse = MagicMock()

            def goto(self, *args, **kwargs):
                pass_counter["n"] += 1

            def wait_for_timeout(self, ms):
                return None

            def _cur_bubbles(self):
                return [b_ok, b_fail] if pass_counter["n"] == 1 else [b_ok, b_fail_p2, b_missed]

            def evaluate(self, script, arg=None):
                if isinstance(arg, str) and arg.startswith(".message-view"):
                    return [
                        {
                            "skip": False,
                            "uid": b.uid,
                            "scanUid": b.uid,
                            "dateLabel": "",
                            "nextDateLabel": "",
                            "sender": "Nguyễn Hải Yến",
                            "domTime": "",
                            "imgSrcs": [],
                            "rawText": b.text,
                            "nonQuoteText": b.text,
                            "hasExpandBtn": False,
                            "hasMedia": False,
                            "allImgsReady": True,
                            "hasSticker": False,
                            "hasPlusOverlay": False,
                        }
                        for b in self._cur_bubbles()
                    ]
                return None

            def locator(self, sel):
                if sel.startswith(".message-view"):
                    return FakeLoc(sel, self._cur_bubbles)
                return FakeLoc(sel, [])

            def get_by_text(self, text, exact=False):
                return FakeLoc(f"exact:{text}", self._cur_bubbles())

            def screenshot(self, **kwargs):
                return None

        page = TwoPassPage()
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

        seen_calls = []

        def on_msg(m):
            seen_calls.append((pass_counter["n"], m.get("cli_msg_id")))
            # Ở lượt 1, b_fail thất bại để kích hoạt lượt retry
            if pass_counter["n"] == 1 and m.get("cli_msg_id") == "1797400000002":
                return False
            return True

        with patch.dict(
            sys.modules,
            {"playwright": playwright_module, "playwright.sync_api": sync_module},
        ), patch("src.zalo_collector.time.sleep"), patch(
            "src.zalo_collector.get_existing_message_hashes", return_value=set()
        ), patch(
            "src.zalo_collector.get_existing_cli_msg_ids", return_value=set()
        ), patch(
            "src.zalo_collector.get_last_scan_time", return_value=None
        ), patch.object(ZaloCollector, "_save_message_images", return_value=([], [])):
            collector = ZaloCollector.__new__(ZaloCollector)
            collector.headless = False
            collector.scan_group_messages(
                ["STAR HOMES 3 - NGUỒN HÀNG"],
                on_message=on_msg,
            )

        # Lượt 1 gọi ST100 và ST274; Lượt 2 KHÔNG gọi lại ST100, nhưng gọi lại ST274 (dù mất tên người gửi) và thu nhận ST530 bị sót!
        self.assertEqual(
            seen_calls,
            [
                (1, "1797400000001"),
                (1, "1797400000002"),
                (2, "1797400000002"),
                (2, "1797400000003"),
            ],
        )


if __name__ == "__main__":
    unittest.main()
