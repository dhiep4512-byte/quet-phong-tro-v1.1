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

        self.assertGreaterEqual(page.restore_calls, 1)
        room_msgs = [m for m in msgs if m.get("_is_text_candidate")]
        self.assertEqual(len(room_msgs), 1)
        self.assertEqual([i["path"] for i in room_msgs[0]["images"]], ["v.jpg"])


if __name__ == "__main__":
    unittest.main()
