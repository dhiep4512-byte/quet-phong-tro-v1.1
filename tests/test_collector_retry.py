import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import src.database as _db_mod
import src.zalo_collector as _zc_mod
import src.zalo_pairing as _zp_mod
from src.zalo_collector import (
    ZaloCollector,
    _is_chat_page_transcript,
    _click_exact_group,
    _group_label_matches,
    _group_label_is_truncated_match,
    _safe_print,
)

_TEST_TMP_DIR = None
_ORIG_DB_PATH = _db_mod.DB_PATH
_ORIG_PAIRING_LOG_DIR = _zp_mod.LOG_DIR
_ORIG_COLLECTOR_LOG_DIR = _zc_mod.LOG_DIR


def setUpModule():
    global _TEST_TMP_DIR
    _TEST_TMP_DIR = tempfile.TemporaryDirectory()
    _db_mod.DB_PATH = Path(_TEST_TMP_DIR.name) / "test_collector_retry.db"
    _zp_mod.LOG_DIR = Path(_TEST_TMP_DIR.name) / "logs"
    _zc_mod.LOG_DIR = Path(_TEST_TMP_DIR.name) / "logs"
    _db_mod.init_db()


def tearDownModule():
    global _TEST_TMP_DIR
    _db_mod.DB_PATH = _ORIG_DB_PATH
    _zp_mod.LOG_DIR = _ORIG_PAIRING_LOG_DIR
    _zc_mod.LOG_DIR = _ORIG_COLLECTOR_LOG_DIR
    if _TEST_TMP_DIR is not None:
        _TEST_TMP_DIR.cleanup()
        _TEST_TMP_DIR = None


class FakeLocator:
    def __init__(self, selector, bubbles):
        self.selector = selector
        self.bubbles = bubbles

    @property
    def first(self):
        return self

    def count(self):
        return 1 if self.selector == "#contact-search-input" else 0

    def is_visible(self):
        return (
            self.selector == "#contact-search-input"
            or self.selector.startswith("exact:")
        )

    def all(self):
        if self.selector.startswith("exact:"):
            return [self]
        if self.selector.startswith(".message-view"):
            return self.bubbles
        return []

    def evaluate(self, script):
        return []

    def locator(self, selector):
        return FakeLocator(selector, [])

    def click(self, **kwargs):
        return None

    def fill(self, value):
        return None


class FakeBubble:
    def inner_text(self):
        return "Tin cho thuê phòng có nội dung đủ dài để quét"

    def evaluate(self, script):
        return []

    def scroll_into_view_if_needed(self, **kwargs):
        return None

    def locator(self, selector):
        return FakeLocator(selector, [])


class FakeImageBubble(FakeBubble):
    def inner_text(self):
        return "Nguyễn Văn A\n[Hình ảnh]"


class FakeTranscriptImageBubble(FakeImageBubble):
    def inner_text(self):
        return (
            "Tin nhắn\nLan Gấu:\n@All thông báo nhóm\n+2 ghim\n"
            "Hôm qua\n23:14\nHôm nay\nThiên Kim\nThông tin phòng\n"
            "Tin nhắn đã được thu hồi\n00:28"
        )


class FakePage:
    def __init__(self):
        self.bubbles = [FakeBubble()]
        self.keyboard = MagicMock()
        self.request = MagicMock()

    def goto(self, *args, **kwargs):
        return None

    def locator(self, selector):
        if selector == "body":
            return getattr(self, "body", FakeLocator("body", []))
        return FakeLocator(selector, self.bubbles)

    def get_by_text(self, text, exact=False):
        if not exact:
            raise AssertionError("Group lookup must require an exact text match")
        return FakeLocator(f"exact:{text}", self.bubbles)

    def screenshot(self, **kwargs):
        return None


class CollectorRetryTests(unittest.TestCase):
    def test_detects_chat_page_transcripts_without_rejecting_listing_text(self):
        self.assertTrue(
            _is_chat_page_transcript(FakeTranscriptImageBubble().inner_text())
        )
        self.assertFalse(
            _is_chat_page_transcript(
                "Mã ST937\nĐịa chỉ: ngõ 136 Triều Khúc\nGiá 3tr3"
            )
        )

    def test_group_label_allows_decoration_but_rejects_similar_group(self):
        self.assertTrue(
            _group_label_matches("DIAMOND HOMES 3 🏡", "DIAMOND HOMES 3")
        )
        self.assertFalse(
            _group_label_matches(
                "Trao Đổi - DIAMOND HOMES 3",
                "DIAMOND HOMES 3",
            )
        )

    def test_group_label_normalizes_dash_spacing_and_unread_badges(self):
        self.assertTrue(
            _group_label_matches(
                "333 HOUSING - TỔNG KHO PHÒNG TRỌ HN 5+",
                "333 HOUSING- TỔNG KHO PHÒNG TRỌ HN",
            )
        )
        self.assertFalse(
            _group_label_matches(
                "333 HOUSING - TỔNG KHO PHÒNG TRỌ HN VIP",
                "333 HOUSING- TỔNG KHO PHÒNG TRỌ HN",
            )
        )

    def test_group_label_accepts_unique_truncated_sidebar_name(self):
        self.assertTrue(
            _group_label_is_truncated_match(
                "NGUỒN HÀNG 3M ...",
                "NGUỒN HÀNG 3M HOME",
            )
        )
        self.assertFalse(
            _group_label_is_truncated_match(
                "NGUỒN HÀNG 3M HOME",
                "NGUỒN HÀNG 3M HOME",
            )
        )

    def test_group_lookup_uses_normalized_search_result(self):
        page = MagicMock()
        exact_matches = MagicMock()
        exact_matches.all.return_value = []
        search_result = MagicMock()
        search_result.is_visible.return_value = True
        search_result.inner_text.return_value = (
            "333 HOUSING - TỔNG KHO PHÒNG TRỌ HN 5+"
        )
        search_results = MagicMock()
        search_results.all.return_value = [search_result]
        page.get_by_text.side_effect = lambda text, exact: (
            exact_matches if exact else search_results
        )

        _click_exact_group(page, "333 HOUSING- TỔNG KHO PHÒNG TRỌ HN")

        search_result.click.assert_called_once_with(timeout=2000)

    def test_group_lookup_uses_truncated_name_only_when_unique(self):
        page = MagicMock()
        exact_matches = MagicMock()
        exact_matches.all.return_value = []
        search_result = MagicMock()
        search_result.is_visible.return_value = True
        search_result.inner_text.return_value = "NGUỒN HÀNG 3M ..."
        search_results = MagicMock()
        search_results.all.return_value = [search_result]
        page.get_by_text.side_effect = lambda text, exact: (
            exact_matches if exact else search_results
        )
        page.locator.return_value.all.return_value = []

        _click_exact_group(page, "NGUỒN HÀNG 3M HOME")

        search_result.click.assert_called_once_with(timeout=2000)

    def test_image_mismatch_logs(self):
        # Clean existing log inside isolated test LOG_DIR
        log_path = _zp_mod.LOG_DIR / 'image_issues.log'
        if log_path.exists():
            log_path.unlink()
        # Prepare dummy data
        from src.zalo_collector import _pair_page_images_with_messages
        group_name = 'test group'
        # One image with source_text that differs from target
        page_images = [{
            'source_text': 'Phòng giá cao không khớp',
            'source_bubble_index': None,
        }]
        # bubble_records empty (no indexing needed)
        bubble_records = []
        # room_messages contains a candidate with raw_text different
        room_messages = [{
            '_bubble_index': 0,
            'raw_text': 'Phòng giá thấp, địa chỉ khác',
            'images': [],
            'image_errors': [],
            '_is_text_candidate': True,
            'group_name': 'test group',
        }]
        # Call function – should log a mismatch and return image in unmatched
        unmatched = _pair_page_images_with_messages(group_name, page_images, bubble_records, room_messages)
        self.assertEqual(len(unmatched), 1)
        # Verify log file created and contains MISMATCH
        self.assertTrue(log_path.exists())
        content = log_path.read_text(encoding='utf-8')
        self.assertIn('MISMATCH', content)

        encoding_error = UnicodeEncodeError(
            "charmap", "Lỗi quét", 1, 2, "character maps to <undefined>"
        )
        with patch("builtins.print", side_effect=[encoding_error, None]) as output:
            _safe_print("Lỗi quét")

        self.assertEqual(output.call_count, 2)
        self.assertEqual(output.call_args.args[0], r"L\u1ed7i qu\xe9t")

    def test_group_lookup_requires_exact_name_and_refuses_missing_group(self):
        page = MagicMock()
        group_element = MagicMock()
        group_element.is_visible.return_value = True
        page.get_by_text.return_value.all.return_value = [group_element]

        _click_exact_group(page, "DIAMOND HOMES 3")

        page.get_by_text.assert_called_once_with("DIAMOND HOMES 3", exact=True)
        group_element.click.assert_called_once_with(timeout=2000)

        group_element.is_visible.return_value = False
        with self.assertRaisesRegex(RuntimeError, "khớp chính xác"):
            _click_exact_group(page, "DIAMOND HOMES 3")
        group_element.click.assert_called_once_with(timeout=2000)

    def test_failed_message_retries_only_after_all_groups_are_scanned(self):
        page = FakePage()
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
        scan_order = []

        def process_message(message):
            group_name = message["group_name"]
            scan_order.append(group_name)
            return group_name == "Nhóm 1" or scan_order.count(group_name) > 1

        with patch.dict(
            sys.modules,
            {
                "playwright": playwright_module,
                "playwright.sync_api": sync_module,
            },
        ), patch("src.zalo_collector.time.sleep"):
            collector = ZaloCollector.__new__(ZaloCollector)
            collector.headless = False
            messages = collector.scan_group_messages(
                ["Nhóm 1", "Nhóm 2"],
                on_message=process_message,
            )

        self.assertEqual(scan_order, ["Nhóm 1", "Nhóm 2", "Nhóm 2"])
        self.assertEqual(len(messages), 2)

    def test_unmatched_photos_are_sent_to_confirmation_callback(self):
        page = FakePage()
        page.bubbles = [FakeImageBubble()]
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
        image = {
            "url": "https://zalo.example/room.jpg",
            "path": "data/zalo_images/room.jpg",
        }
        confirmation_queue = []
        process_message = MagicMock()

        with patch.dict(
            sys.modules,
            {
                "playwright": playwright_module,
                "playwright.sync_api": sync_module,
            },
        ), patch("src.zalo_collector.time.sleep"), patch.object(
            ZaloCollector,
            "_save_message_images",
            side_effect=lambda request_context, bubble, *args, **kwargs: (
                ([image], [])
                if isinstance(bubble, FakeImageBubble)
                else ([], [])
            ),
        ):
            collector = ZaloCollector.__new__(ZaloCollector)
            collector.headless = False
            messages = collector.scan_group_messages(
                ["Nhóm 1"],
                on_message=process_message,
                on_unmatched_images=confirmation_queue.append,
            )

        self.assertEqual(len(confirmation_queue), 1)
        self.assertTrue(confirmation_queue[0]["_unmatched_images"])
        self.assertEqual(confirmation_queue[0]["images"], [image])
        self.assertEqual(messages, confirmation_queue)
        process_message.assert_not_called()

    def test_page_level_image_fallback_queues_unattached_photos(self):
        page = FakePage()
        page.body = FakeLocator("body", [])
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
        image = {
            "url": "https://zalo.example/room.jpg",
            "path": "data/zalo_images/room.jpg",
        }
        confirmation_queue = []

        def find_body_photos(request_context, bubble, *args, **kwargs):
            return ([image], []) if bubble is page.body else ([], [])

        with patch.dict(
            sys.modules,
            {
                "playwright": playwright_module,
                "playwright.sync_api": sync_module,
            },
        ), patch("src.zalo_collector.time.sleep"), patch.object(
            ZaloCollector,
            "_save_message_images",
            side_effect=find_body_photos,
        ):
            collector = ZaloCollector.__new__(ZaloCollector)
            collector.headless = False
            messages = collector.scan_group_messages(
                ["Nhóm 1"],
                on_unmatched_images=confirmation_queue.append,
            )

        self.assertEqual(len(confirmation_queue), 1)
        self.assertEqual(confirmation_queue[0]["images"], [image])
        self.assertIn("Ảnh chưa ghép", confirmation_queue[0]["raw_text"])
        self.assertTrue(messages[0]["_unmatched_images"])
        self.assertEqual(len(messages), 2)

    def test_chat_page_images_are_queued_individually_not_attached_to_a_room(self):
        page = FakePage()
        page.bubbles = [FakeTranscriptImageBubble()]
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
        image = {
            "url": "https://zalo.example/room.jpg",
            "path": "data/zalo_images/room.jpg",
        }
        confirmation_queue = []
        process_message = MagicMock()

        with patch.dict(
            sys.modules,
            {
                "playwright": playwright_module,
                "playwright.sync_api": sync_module,
            },
        ), patch("src.zalo_collector.time.sleep"), patch.object(
            ZaloCollector,
            "_save_message_images",
            side_effect=lambda request_context, bubble, *args, **kwargs: (
                ([image], [])
                if bubble is page.bubbles[0]
                else ([], [])
            ),
        ):
            collector = ZaloCollector.__new__(ZaloCollector)
            collector.headless = False
            messages = collector.scan_group_messages(
                ["NGUỒN HÀNG - LAN GẤU HOME"],
                on_message=process_message,
                on_unmatched_images=confirmation_queue.append,
            )

        process_message.assert_not_called()
        self.assertEqual(len(confirmation_queue), 1)
        self.assertEqual(confirmation_queue[0]["images"], [image])
        self.assertIn("cần xác nhận phòng", confirmation_queue[0]["raw_text"])
        self.assertEqual(messages, confirmation_queue)

    def test_scan_skips_messages_older_than_since_timestamp(self):
        from datetime import datetime
        from src.database import VIETNAM_TIMEZONE

        old_bubble = FakeBubble()
        old_bubble.inner_text = lambda: "a\nNguyễn Văn A\n09:15 18/11/2026\nPhòng trọ cũ giá 3 triệu/tháng tại Cầu Giấy"

        new_bubble = FakeBubble()
        new_bubble.inner_text = lambda: "a\nNguyễn Văn B\n10:15 18/11/2026\nPhòng trọ mới giá 4 triệu/tháng tại Đống Đa"

        page = FakePage()
        page.bubbles = [old_bubble, new_bubble]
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

        processed = []
        since_time = datetime(2026, 11, 18, 10, 0, tzinfo=VIETNAM_TIMEZONE)

        with patch.dict(
            sys.modules,
            {
                "playwright": playwright_module,
                "playwright.sync_api": sync_module,
            },
        ), patch("src.zalo_collector.time.sleep"), patch.object(
            ZaloCollector,
            "_save_message_images",
            return_value=([], []),
        ):
            collector = ZaloCollector.__new__(ZaloCollector)
            collector.headless = False
            messages = collector.scan_group_messages(
                ["Nhóm 1"],
                on_message=lambda msg: processed.append(msg) or True,
                since_timestamp=since_time,
            )

        self.assertEqual(len(messages), 1)
        self.assertIn("Phòng trọ mới", messages[0]["raw_text"])
        self.assertEqual(len(processed), 1)
        self.assertIn("Phòng trọ mới", processed[0]["raw_text"])

    def test_scan_handles_midnight_rollover_without_date_label(self):
        from datetime import datetime
        from src.database import VIETNAM_TIMEZONE

        now_vn = datetime.now(VIETNAM_TIMEZONE)
        yesterday_bubble = FakeBubble()
        yesterday_bubble.inner_text = lambda: "a\nNguyễn Văn A\n23:55\nPhòng trọ hôm qua giá 3 triệu/tháng tại Cầu Giấy"

        today_bubble = FakeBubble()
        today_bubble.inner_text = lambda: "a\nNguyễn Văn B\n01:05\nPhòng trọ hôm nay giá 4 triệu/tháng tại Đống Đa"

        date_divider = FakeBubble()
        date_divider.inner_text = lambda: "Hôm nay"

        page = FakePage()
        page.bubbles = [yesterday_bubble, today_bubble]
        orig_locator = page.locator
        page.locator = lambda sel: (
            FakeLocator(sel, [date_divider])
            if "chat-date" in sel
            else orig_locator(sel)
        )
        # FakeLocator.all returns self.bubbles for .message-view; also allow .chat-date
        orig_all = FakeLocator.all
        with patch.object(
            FakeLocator,
            "all",
            lambda self_loc: self_loc.bubbles if "chat-date" in self_loc.selector else orig_all(self_loc),
        ):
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

            since_time = now_vn.replace(hour=1, minute=2, second=0, microsecond=0)

            with patch.dict(
                sys.modules,
                {
                    "playwright": playwright_module,
                    "playwright.sync_api": sync_module,
                },
            ), patch("src.zalo_collector.time.sleep"), patch.object(
                ZaloCollector,
                "_save_message_images",
                return_value=([], []),
            ):
                collector = ZaloCollector.__new__(ZaloCollector)
                collector.headless = False
                messages = collector.scan_group_messages(
                    ["Nhóm 1"],
                    since_timestamp=since_time,
                )

        self.assertEqual(len(messages), 1)
        self.assertIn("Phòng trọ hôm nay", messages[0]["raw_text"])

    def test_scan_ignores_old_time_inside_quote_using_non_quote_text(self):
        from datetime import datetime
        from src.database import VIETNAM_TIMEZONE

        quoted_new_bubble = FakeBubble()
        quoted_new_bubble.inner_text = (
            lambda: "a\nNguyễn Văn C\n08:00 17/11/2026\nTrích dẫn cũ\n10:20 18/11/2026\nPhòng trọ mới quote tin cũ giá 4 triệu/tháng tại Đống Đa"
        )
        quoted_new_bubble.evaluate = lambda script: {
            "domTime": "",
            "nonQuoteText": "Nguyễn Văn C\n10:20 18/11/2026\nPhòng trọ mới quote tin cũ giá 4 triệu/tháng tại Đống Đa",
        }

        page = FakePage()
        page.bubbles = [quoted_new_bubble]
        page.evaluate = lambda script, arg=None: [
            {
                "skip": False,
                "uid": "q_1",
                "scanUid": "z_q_1",
                "dateLabel": "",
                "sender": "Nguyễn Văn C",
                "domTime": "",
                "imgSrcs": [],
                "rawText": quoted_new_bubble.inner_text(),
                "nonQuoteText": "Nguyễn Văn C\n10:20 18/11/2026\nPhòng trọ mới quote tin cũ giá 4 triệu/tháng tại Đống Đa",
                "hasExpandBtn": False,
                "hasMedia": False,
                "allImgsReady": True,
            }
        ] if isinstance(arg, str) else None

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

        since_time = datetime(2026, 11, 18, 10, 0, tzinfo=VIETNAM_TIMEZONE)

        with patch.dict(
            sys.modules,
            {
                "playwright": playwright_module,
                "playwright.sync_api": sync_module,
            },
        ), patch("src.zalo_collector.time.sleep"), patch.object(
            ZaloCollector,
            "_save_message_images",
            return_value=([], []),
        ):
            collector = ZaloCollector.__new__(ZaloCollector)
            collector.headless = False
            messages = collector.scan_group_messages(
                ["Nhóm 1"],
                since_timestamp=since_time,
            )

        self.assertEqual(len(messages), 1)
        self.assertIn("Phòng trọ mới quote tin cũ", messages[0]["raw_text"])

    def test_scan_keeps_boundary_message_within_two_minute_cutoff(self):
        from datetime import datetime
        from src.database import VIETNAM_TIMEZONE

        boundary_bubble = FakeBubble()
        boundary_bubble.inner_text = lambda: "a\nNguyễn Văn D\n10:14 18/11/2026\nPhòng trọ sát mốc giá 3.5 triệu/tháng tại Thanh Xuân"

        page = FakePage()
        page.bubbles = [boundary_bubble]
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

        # Giây = 45 -> cắt giây về 10:15:00 rồi trừ 2 phút -> cutoff 10:13:00 -> giữ tin 10:14
        since_time = datetime(2026, 11, 18, 10, 15, 45, tzinfo=VIETNAM_TIMEZONE)

        with patch.dict(
            sys.modules,
            {
                "playwright": playwright_module,
                "playwright.sync_api": sync_module,
            },
        ), patch("src.zalo_collector.time.sleep"), patch.object(
            ZaloCollector,
            "_save_message_images",
            return_value=([], []),
        ):
            collector = ZaloCollector.__new__(ZaloCollector)
            collector.headless = False
            messages = collector.scan_group_messages(
                ["Nhóm 1"],
                since_timestamp=since_time,
            )

        self.assertEqual(len(messages), 1)
        self.assertIn("Phòng trọ sát mốc", messages[0]["raw_text"])

    def test_failed_retry_does_not_advance_scan_tracking(self):
        _db_mod.clear_last_scan_time()
        page = FakePage()
        bubble = FakeBubble()
        bubble.inner_text = lambda: "Phòng trọ test lỗi retry giá 4 triệu/tháng tại Cầu Giấy"
        page.bubbles = [bubble]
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
        ), patch("src.zalo_collector.time.sleep"), patch.object(
            ZaloCollector, "_save_message_images", return_value=([], [])
        ):
            collector = ZaloCollector.__new__(ZaloCollector)
            collector.headless = False
            collector.scan_group_messages(
                ["Nhóm Retry Fail"],
                on_message=lambda msg: False,
            )

        self.assertIsNone(_db_mod.get_last_scan_time("Nhóm Retry Fail"))


if __name__ == "__main__":
    unittest.main()
