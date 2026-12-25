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

    def test_scan_keeps_same_minute_text_boundary_and_blocks_older_minute(self):
        from datetime import datetime
        from src.database import VIETNAM_TIMEZONE

        older_minute_bubble = FakeBubble()
        older_minute_bubble.inner_text = lambda: "a\nNguyễn Văn C\n10:14 18/11/2026\nPhòng trọ cũ hơn mốc 1 phút giá 3.2 triệu/tháng tại Cầu Giấy"

        same_minute_bubble = FakeBubble()
        same_minute_bubble.inner_text = lambda: "a\nNguyễn Văn D\n10:15 18/11/2026\nPhòng trọ cùng phút mốc giá 3.5 triệu/tháng tại Thanh Xuân"

        page = FakePage()
        page.bubbles = [older_minute_bubble, same_minute_bubble]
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

        # Với tin chỉ có giờ HH:MM (cụt giây), mốc 10:15:45 giữ tin cùng phút 10:15 nhưng chặn đứng tin 10:14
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
        self.assertIn("Phòng trọ cùng phút mốc", messages[0]["raw_text"])

    def test_exact_epoch_cutoff_stops_immediately_and_blocks_page_fallback_above_cutoff(self):
        from datetime import datetime, timedelta
        from src.database import VIETNAM_TIMEZONE

        since_time = datetime(2026, 12, 22, 18, 0, 0, tzinfo=VIETNAM_TIMEZONE)
        t_old_photo = since_time - timedelta(seconds=90)   # 17:58:30 (< since_time)
        t_old_room = since_time - timedelta(seconds=30)    # 17:59:30 (chỉ cũ hơn mốc 30s!)
        t_new_room = since_time + timedelta(seconds=10)    # 18:00:10 (> since_time)

        uid_old_photo = f"bb_msg_id_{int(t_old_photo.timestamp() * 1000)}"
        uid_old_room = f"bb_msg_id_{int(t_old_room.timestamp() * 1000)}"
        uid_new_room = f"bb_msg_id_{int(t_new_room.timestamp() * 1000)}"

        b_old_photo = FakeBubble()
        b_old_room = FakeBubble()
        b_new_room = FakeBubble()

        page = FakePage()
        page.bubbles = [b_old_photo, b_old_room, b_new_room]

        def fake_eval(script, arg=None):
            if isinstance(arg, str) and arg.startswith(".message-view"):
                return [
                    {
                        "skip": False,
                        "uid": uid_old_photo,
                        "qid": uid_old_photo,
                        "frameId": "",
                        "scanUid": "s_old_photo",
                        "rectTop": 50,
                        "inViewport": True,
                        "inScanBand": True,
                        "dateLabel": "22/12/2026",
                        "nextDateLabel": "",
                        "sender": "Sale A",
                        "senderUid": "111",
                        "groupedWithPrev": False,
                        "domTime": "17:58",
                        "isGroupTime": False,
                        "imgSrcs": ["https://zalo.example/old_above_cutoff.jpg"],
                        "albumTileCount": 1,
                        "videoCount": 0,
                        "rawText": "",
                        "nonQuoteText": "",
                        "hasExpandBtn": False,
                        "hasMedia": True,
                        "allImgsReady": True,
                        "hasSticker": False,
                        "hasPlusOverlay": False,
                        "plusCount": 0,
                    },
                    {
                        "skip": False,
                        "uid": uid_old_room,
                        "qid": uid_old_room,
                        "frameId": "",
                        "scanUid": "s_old_room",
                        "rectTop": 200,
                        "inViewport": True,
                        "inScanBand": True,
                        "dateLabel": "22/12/2026",
                        "nextDateLabel": "",
                        "sender": "Sale A",
                        "senderUid": "111",
                        "groupedWithPrev": False,
                        "domTime": "17:59",
                        "isGroupTime": False,
                        "imgSrcs": [],
                        "albumTileCount": 0,
                        "videoCount": 0,
                        "rawText": "Mã OLD30S\nĐịa chỉ: Ngõ 10 Cầu Giấy\nGiá 4tr",
                        "nonQuoteText": "Mã OLD30S\nĐịa chỉ: Ngõ 10 Cầu Giấy\nGiá 4tr",
                        "hasExpandBtn": False,
                        "hasMedia": False,
                        "allImgsReady": True,
                        "hasSticker": False,
                        "hasPlusOverlay": False,
                        "plusCount": 0,
                    },
                    {
                        "skip": False,
                        "uid": uid_new_room,
                        "qid": uid_new_room,
                        "frameId": "",
                        "scanUid": "s_new_room",
                        "rectTop": 400,
                        "inViewport": True,
                        "inScanBand": True,
                        "dateLabel": "22/12/2026",
                        "nextDateLabel": "",
                        "sender": "Sale B",
                        "senderUid": "222",
                        "groupedWithPrev": False,
                        "domTime": "18:00",
                        "isGroupTime": False,
                        "imgSrcs": [],
                        "albumTileCount": 0,
                        "videoCount": 0,
                        "rawText": "Mã NEW10S\nĐịa chỉ: Ngõ 99 Xuân Thủy\nGiá 5tr",
                        "nonQuoteText": "Mã NEW10S\nĐịa chỉ: Ngõ 99 Xuân Thủy\nGiá 5tr",
                        "hasExpandBtn": False,
                        "hasMedia": False,
                        "allImgsReady": True,
                        "hasSticker": False,
                        "hasPlusOverlay": False,
                        "plusCount": 0,
                    },
                ]
            return None

        page.evaluate = fake_eval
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

        def fake_save_imgs(req, scope, grp, txt, exclude_urls=None, include_context=False):
            if include_context:
                # Giả lập page_fallback quét thấy ảnh của bubble cũ nằm ở nửa trên màn hình
                if exclude_urls and "https://zalo.example/old_above_cutoff.jpg" in exclude_urls:
                    return ([], [])
                return (
                    [
                        {
                            "url": "https://zalo.example/old_above_cutoff.jpg",
                            "path": "old_above_cutoff.jpg",
                            "source_text": "",
                            "source_bubble_key": uid_old_photo,
                        }
                    ],
                    [],
                )
            return ([], [])

        unmatched = []
        with patch.dict(
            sys.modules,
            {"playwright": playwright_module, "playwright.sync_api": sync_module},
        ), patch("src.zalo_collector.time.sleep"), patch.object(
            ZaloCollector, "_save_message_images", side_effect=fake_save_imgs
        ):
            collector = ZaloCollector.__new__(ZaloCollector)
            collector.headless = False
            msgs = collector.scan_group_messages(
                ["NEW HOMES 03 🏡"],
                since_timestamp=since_time,
                on_unmatched_images=lambda m: unmatched.append(m),
            )

        room_msgs = [m for m in msgs if m.get("_is_text_candidate")]
        self.assertEqual(len(room_msgs), 1)
        self.assertIn("NEW10S", room_msgs[0]["raw_text"])
        self.assertEqual(unmatched, [])
        self.assertEqual(collector.last_incomplete_groups, set())

    def test_long_gap_over_48h_scrolls_past_80_steps_until_reaching_since_time(self):
        from datetime import datetime, timedelta
        from src.database import VIETNAM_TIMEZONE

        _db_mod.clear_last_scan_time()
        now_vn = datetime.now(VIETNAM_TIMEZONE)
        # Khoảng cách 75 giờ (> 48h): trước đây bị kẹp cứng ở 80 bước
        since_time = now_vn - timedelta(hours=75)
        group = "MARGOT REALTY - NGUỒN PHÒNG"
        _db_mod.set_last_scan_time(group, since_time, allow_rollback=True)

        page = FakePage()
        step_state = {"step": 0, "st": 95000}
        b_dummy = FakeBubble()
        page.bubbles = [b_dummy]

        def fake_eval(script, arg=None):
            if "anchorTop" in script:
                step_state["step"] += 1
                before = step_state["st"]
                step_state["st"] = max(0, before - 900)
                return {"before": before, "after": step_state["st"], "step": 900}
            if "topKey" in script:
                return {
                    "count": 1,
                    "topKey": f"k_{step_state['step']}",
                    "sh": 100000,
                    "st": step_state["st"],
                }
            if "scrollHeight" in script and arg is None:
                return {"scrollTop": step_state["st"], "scrollHeight": 100000, "clientHeight": 867}
            if isinstance(arg, str) and arg.startswith(".message-view"):
                s = step_state["step"]
                if s < 95:
                    msg_dt = now_vn - timedelta(minutes=s * 40 + 5)
                    uid = f"bb_msg_id_{int(msg_dt.timestamp() * 1000)}"
                    txt = f"Mã MG{s:03d}\nĐịa chỉ: Ngõ {s + 1} Cầu Giấy\nGiá 5tr"
                else:
                    # Bước 95 mới chạm mốc cũ (< since_time)
                    msg_dt = since_time - timedelta(minutes=5)
                    uid = f"bb_msg_id_{int(msg_dt.timestamp() * 1000)}"
                    txt = "Mã MG_OLD\nĐịa chỉ: Ngõ 999 Cầu Giấy\nGiá 4tr"
                return [
                    {
                        "skip": False,
                        "uid": uid,
                        "qid": uid,
                        "frameId": "",
                        "scanUid": f"su_{s}",
                        "rectTop": 200,
                        "inViewport": True,
                        "inScanBand": True,
                        "dateLabel": "",
                        "nextDateLabel": "",
                        "sender": "Sale MG",
                        "senderUid": "333",
                        "groupedWithPrev": False,
                        "domTime": msg_dt.strftime("%H:%M"),
                        "isGroupTime": False,
                        "imgSrcs": [],
                        "albumTileCount": 0,
                        "videoCount": 0,
                        "rawText": txt,
                        "nonQuoteText": txt,
                        "hasExpandBtn": False,
                        "hasMedia": False,
                        "allImgsReady": True,
                        "hasSticker": False,
                        "hasPlusOverlay": False,
                        "plusCount": 0,
                    }
                ]
            return None

        page.evaluate = fake_eval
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
            msgs = collector.scan_group_messages([group])

        room_msgs = [m for m in msgs if m.get("_is_text_candidate")]
        self.assertEqual(step_state["step"], 95)
        self.assertEqual(len(room_msgs), 95)
        self.assertFalse(any("MG_OLD" in m["raw_text"] for m in room_msgs))
        self.assertEqual(collector.last_incomplete_groups, set())
        self.assertGreater(_db_mod.get_last_scan_time(group), since_time)

    def test_duplicate_listing_skips_photo_viewer_for_attached_media_but_keeps_new_room_viewer(self):
        from datetime import datetime, timedelta
        from src.database import VIETNAM_TIMEZONE, compute_hash

        t0 = datetime(2026, 12, 25, 15, 0, 0, tzinfo=VIETNAM_TIMEZONE)
        group = "NEW HOMES 03 🏡"
        dup_text = "Mã NH_DUP\nĐịa chỉ: Ngõ 10 Cầu Giấy\nGiá 4tr5"
        new_text = "Mã NH_NEW\nĐịa chỉ: Ngõ 88 Xuân Thủy\nGiá 5tr2"
        dup_cli_id = str(int((t0 + timedelta(minutes=5)).timestamp() * 1000))
        existing_hashes = {compute_hash(dup_text, group, cli_msg_id=dup_cli_id)}
        existing_cli_ids = {dup_cli_id}

        uid_new_txt = f"bb_msg_id_{int(t0.timestamp() * 1000)}"
        uid_new_img = f"bb_msg_id_{int((t0 + timedelta(seconds=10)).timestamp() * 1000)}"
        uid_dup_txt = f"bb_msg_id_{dup_cli_id}"
        uid_dup_img = f"bb_msg_id_{int((t0 + timedelta(minutes=5, seconds=10)).timestamp() * 1000)}"

        page = FakePage()
        page.bubbles = [FakeBubble(), FakeBubble(), FakeBubble(), FakeBubble()]

        def fake_eval(script, arg=None):
            if isinstance(arg, str) and arg.startswith(".message-view"):
                return [
                    {
                        "skip": False,
                        "uid": uid_new_txt,
                        "qid": uid_new_txt,
                        "frameId": "",
                        "scanUid": "s1",
                        "rectTop": 100,
                        "inViewport": True,
                        "inScanBand": True,
                        "dateLabel": "25/12/2026",
                        "nextDateLabel": "",
                        "sender": "Sale NH",
                        "senderUid": "555",
                        "groupedWithPrev": False,
                        "domTime": "15:00",
                        "isGroupTime": False,
                        "imgSrcs": [],
                        "albumTileCount": 0,
                        "videoCount": 0,
                        "rawText": new_text,
                        "nonQuoteText": new_text,
                        "hasExpandBtn": False,
                        "hasMedia": False,
                        "allImgsReady": True,
                        "hasSticker": False,
                        "hasPlusOverlay": False,
                        "plusCount": 0,
                    },
                    {
                        "skip": False,
                        "uid": uid_new_img,
                        "qid": uid_new_img,
                        "frameId": "",
                        "scanUid": "s2",
                        "rectTop": 220,
                        "inViewport": True,
                        "inScanBand": True,
                        "dateLabel": "25/12/2026",
                        "nextDateLabel": "",
                        "sender": "Sale NH",
                        "senderUid": "555",
                        "groupedWithPrev": True,
                        "domTime": "15:00",
                        "isGroupTime": False,
                        "imgSrcs": ["https://zalo.example/new_thumb.jpg"],
                        "albumTileCount": 1,
                        "videoCount": 0,
                        "rawText": "",
                        "nonQuoteText": "",
                        "hasExpandBtn": False,
                        "hasMedia": True,
                        "allImgsReady": True,
                        "hasSticker": False,
                        "hasPlusOverlay": True,
                        "plusCount": 3,
                    },
                    {
                        "skip": False,
                        "uid": uid_dup_txt,
                        "qid": uid_dup_txt,
                        "frameId": "",
                        "scanUid": "s3",
                        "rectTop": 350,
                        "inViewport": True,
                        "inScanBand": True,
                        "dateLabel": "25/12/2026",
                        "nextDateLabel": "",
                        "sender": "Sale NH",
                        "senderUid": "555",
                        "groupedWithPrev": False,
                        "domTime": "15:05",
                        "isGroupTime": False,
                        "imgSrcs": [],
                        "albumTileCount": 0,
                        "videoCount": 0,
                        "rawText": dup_text,
                        "nonQuoteText": dup_text,
                        "hasExpandBtn": False,
                        "hasMedia": False,
                        "allImgsReady": True,
                        "hasSticker": False,
                        "hasPlusOverlay": False,
                        "plusCount": 0,
                    },
                    {
                        "skip": False,
                        "uid": uid_dup_img,
                        "qid": uid_dup_img,
                        "frameId": "",
                        "scanUid": "s4",
                        "rectTop": 470,
                        "inViewport": True,
                        "inScanBand": True,
                        "dateLabel": "25/12/2026",
                        "nextDateLabel": "",
                        "sender": "Sale NH",
                        "senderUid": "555",
                        "groupedWithPrev": True,
                        "domTime": "15:05",
                        "isGroupTime": False,
                        "imgSrcs": ["https://zalo.example/dup_thumb.jpg"],
                        "albumTileCount": 1,
                        "videoCount": 0,
                        "rawText": "",
                        "nonQuoteText": "",
                        "hasExpandBtn": False,
                        "hasMedia": True,
                        "allImgsReady": True,
                        "hasSticker": False,
                        "hasPlusOverlay": True,
                        "plusCount": 4,
                    },
                ]
            return None

        page.evaluate = fake_eval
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

        viewer_calls = []

        def fake_viewer(self_col, **kwargs):
            viewer_calls.append(kwargs)
            return ([{"url": "https://zalo.example/new_hd.jpg", "path": "new_hd.jpg"}], [])

        unmatched = []
        with patch.dict(
            sys.modules,
            {"playwright": playwright_module, "playwright.sync_api": sync_module},
        ), patch("src.zalo_collector.time.sleep"), patch(
            "src.zalo_collector.get_existing_message_hashes", return_value=existing_hashes
        ), patch(
            "src.zalo_collector.get_existing_cli_msg_ids", return_value=existing_cli_ids
        ), patch(
            "src.zalo_collector.get_last_scan_time", return_value=t0 - timedelta(hours=1)
        ), patch(
            "src.zalo_collector.load_config", return_value={"zalo_hd_images": True}
        ), patch.object(
            ZaloCollector,
            "_save_message_images",
            side_effect=lambda req, scope, grp, txt, **kw: (
                ([], [])
                if kw.get("include_context")
                else ([{"url": "https://zalo.example/thumb.jpg", "path": "thumb.jpg"}], [])
            ),
        ), patch.object(
            ZaloCollector, "_capture_viewer_hd_images", autospec=True, side_effect=fake_viewer
        ):
            collector = ZaloCollector.__new__(ZaloCollector)
            collector.headless = False
            msgs = collector.scan_group_messages(
                [group],
                on_unmatched_images=lambda m: unmatched.append(m),
            )

        room_msgs = [m for m in msgs if m.get("_is_text_candidate")]
        self.assertEqual(len(room_msgs), 1)
        self.assertIn("NH_NEW", room_msgs[0]["raw_text"])
        self.assertEqual([im["path"] for im in room_msgs[0]["images"]], ["new_hd.jpg"])
        # Photo Viewer chỉ mở đúng 1 lần cho phòng mới NH_NEW, bỏ qua hoàn toàn album của NH_DUP
        self.assertEqual(len(viewer_calls), 1)
        self.assertEqual(unmatched, [])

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

    def test_incomplete_group_hitting_scroll_ceiling_preserves_old_last_scan_time(self):
        from datetime import datetime, timedelta
        from src.database import VIETNAM_TIMEZONE

        _db_mod.clear_last_scan_time()
        now_vn = datetime.now(VIETNAM_TIMEZONE)
        old_scan_dt = now_vn - timedelta(hours=3)
        group = "Nhóm Chưa Tới Mốc"
        _db_mod.set_last_scan_time(group, old_scan_dt, allow_rollback=True)

        page = FakePage()
        step_state = {"step": 0, "st": 900000}
        page.bubbles = [FakeBubble()]

        def fake_eval(script, arg=None):
            if "anchorTop" in script:
                step_state["step"] += 1
                before = step_state["st"]
                step_state["st"] = max(100, before - 500)
                return {"before": before, "after": step_state["st"], "step": 500}
            if "topKey" in script:
                return {
                    "count": 1,
                    "topKey": f"k_{step_state['step']}",
                    "sh": 1000000,
                    "st": step_state["st"],
                }
            if "scrollHeight" in script and arg is None:
                return {"scrollTop": step_state["st"], "scrollHeight": 1000000, "clientHeight": 867}
            if isinstance(arg, str) and arg.startswith(".message-view"):
                s = step_state["step"]
                # Mọi tin đều vẫn mới hơn old_scan_dt -> chạm trần scroll_attempts mà chưa tới mốc cũ
                msg_dt = now_vn - timedelta(seconds=s + 1)
                uid = f"bb_msg_id_{int(msg_dt.timestamp() * 1000)}"
                txt = f"Mã INC{s}\nĐịa chỉ: Ngõ {s + 1} Cầu Giấy\nGiá 4tr"
                return [
                    {
                        "skip": False,
                        "uid": uid,
                        "qid": uid,
                        "frameId": "",
                        "scanUid": f"inc_{s}",
                        "rectTop": 200,
                        "inViewport": True,
                        "inScanBand": True,
                        "dateLabel": "",
                        "nextDateLabel": "",
                        "sender": "Sale INC",
                        "senderUid": "777",
                        "groupedWithPrev": False,
                        "domTime": msg_dt.strftime("%H:%M"),
                        "isGroupTime": False,
                        "imgSrcs": [],
                        "albumTileCount": 0,
                        "videoCount": 0,
                        "rawText": txt,
                        "nonQuoteText": txt,
                        "hasExpandBtn": False,
                        "hasMedia": False,
                        "allImgsReady": True,
                        "hasSticker": False,
                        "hasPlusOverlay": False,
                        "plusCount": 0,
                    }
                ]
            return None

        page.evaluate = fake_eval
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
            ZaloCollector, "_wait_page_ms"
        ), patch.object(
            ZaloCollector, "_save_message_images", return_value=([], [])
        ):
            collector = ZaloCollector.__new__(ZaloCollector)
            collector.headless = False
            collector.scan_group_messages([group])

        self.assertIn(group, collector.last_incomplete_groups)
        self.assertEqual(_db_mod.get_last_scan_time(group), old_scan_dt)


if __name__ == "__main__":
    unittest.main()
