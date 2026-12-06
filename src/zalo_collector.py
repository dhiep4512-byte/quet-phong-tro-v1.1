import base64
import hashlib
import re
import time
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Dict, Any, Callable, Optional

from src.local_processor import (
    is_group_invite_message,
    is_ignorable_message,
    is_master_lease_solicitation,
    is_onboarding_or_policy_notice,
    is_out_of_stock_message,
    is_sales_push_notice,
    is_sender_metadata_message,
    parse_zalo_message_time,
)
from src.database import (
    compute_hash,
    get_existing_message_hashes,
    get_last_scan_time,
    set_last_scan_time,
    VIETNAM_TIMEZONE,
)

# Re-export day du de giu nguyen tinh tuong thich 100%
from src.zalo_pairing import (
    SESSION_DIR,
    IMAGE_DIR,
    MAX_IMAGE_SIZE_BYTES,
    MAX_IMAGES_PER_ROOM,
    MIN_PHOTO_DIMENSION,
    PRECEDING_IMAGE_GROUPS,
    FOLLOWING_IMAGE_GROUPS,
    PAGE_IMAGE_ADJACENCY_GAPS,
    _text_similarity,
    _log_image_issue,
    is_ignored_image_url,
    _safe_print,
    _normalize_group_label,
    _group_label_matches,
    _group_label_is_truncated_match,
    _is_image_attachment_metadata,
    _is_chat_page_transcript,
    _click_exact_group,
    _dedupe_images,
    _unmatched_image_message,
    _normalize_message_text,
    _is_different_listing_boundary,
    _attach_preceding_images,
    _attach_following_images,
    _is_group_in_set,
    _prepare_group_messages,
    _has_multiple_listing_addresses,
    _separate_ambiguous_listing_images,
    _pair_page_images_with_messages,
    MessageHandlerError,
)

from src.zalo_images import _save_message_images as _module_save_message_images
from src.zalo_browser import (
    raise_if_profile_in_use as _raise_if_profile_in_use_fn,
    get_browser_context as _get_browser_context_fn,
    dismiss_popups as _dismiss_popups_fn,
    launch_zalo_login,
)


_FIND_SCROLL_CONTAINER_JS = """
const _findChatScrollEl = () => {
    const baseSel = '#chatViewContainer, .chat-message-list, .message-view__scroll, [data-id="div_Messages_Wrapper"], .message-view';
    const baseNodes = Array.from(document.querySelectorAll(baseSel));
    const candidates = [];
    for (const n of baseNodes) {
        candidates.push(n);
        for (const child of n.querySelectorAll('div, section, main')) {
            candidates.push(child);
        }
    }
    let best = null;
    let bestGap = 0;
    for (const c of candidates) {
        if (!c || typeof c.scrollHeight !== 'number' || typeof c.clientHeight !== 'number') continue;
        const gap = c.scrollHeight - c.clientHeight;
        if (gap <= 10) continue;
        const style = getComputedStyle(c);
        const oy = (style && style.overflowY) || '';
        if (oy === 'auto' || oy === 'scroll' || oy === 'overlay') {
            if (!best || gap > bestGap) {
                best = c;
                bestGap = gap;
            }
        }
    }
    return best || baseNodes[0] || null;
};
"""


class ZaloCollector:
    def __init__(self, headless: bool = False):
        self.headless = headless
        SESSION_DIR.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _wait_page_ms(page, ms: int) -> None:
        wait_fn = getattr(page, "wait_for_timeout", None)
        if callable(wait_fn):
            wait_fn(ms)
        else:
            time.sleep(ms / 1000.0)

    @staticmethod
    def _is_sub_album_label(text: str) -> bool:
        """Nhận diện nhãn trục/phòng ngắn xen giữa bài đăng và chùm ảnh (ví dụ: 'Trục 01 - 3tr9', 'P202')."""
        clean = " ".join(str(text or "").replace("\xa0", " ").split())
        if not clean or len(clean) > 65:
            return False
        norm = clean.casefold()
        if re.search(r"\b(?:hết|het|full|bảng giá|bang gia|địa chỉ|dia chi)\b", norm):
            return False
        if re.fullmatch(r"\d{3,4}[a-z]?(?:\s*[-–:]\s*\d+(?:[.,]\d+)?\s*(?:tr|triệu|trieu|k))?", norm):
            return True
        return bool(
            re.match(
                r"^(?:trục|truc|p\.?\s*\d+|phòng\s*\d+|phong\s*\d+|căn\s*\d+|can\s*\d+|tầng\s*\d+|tang\s*\d+|mẫu\s*\d+|mau\s*\d+|video|clip|ảnh|hình|gửi\s+(?:thêm\s+)?(?:ảnh|hình)|chi\s+tiết\s+(?:ảnh|hình))\b",
                norm,
            )
        )

    @classmethod
    def _is_boundary_non_candidate(cls, text: str) -> bool:
        """Xác định một tin nhắn không phải text candidate có phải là ranh giới ngăn cách giữa các phòng hay không."""
        clean = str(text or "").replace("\xa0", " ").strip()
        if not clean:
            return False
        if (
            is_out_of_stock_message(clean)
            or is_group_invite_message(clean)
            or is_master_lease_solicitation(clean)
            or is_sales_push_notice(clean)
            or is_onboarding_or_policy_notice(clean)
        ):
            return True
        if _is_image_attachment_metadata(clean) or is_sender_metadata_message(clean) or cls._is_sub_album_label(clean):
            return False
        if is_ignorable_message(clean):
            return False
        # Tin nhắn văn bản thực sự (ví dụ bảng giá, hỏi đáp, thông báo, tin phòng thiếu từ khóa) -> ranh giới cứng
        stripped = _normalize_message_text(clean)
        return len(stripped) >= 15

    @staticmethod
    def _parse_date_label(d_txt: str, now_dt: datetime) -> Optional[datetime]:
        if not d_txt:
            return None
        m_d = re.search(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b", d_txt)
        if m_d:
            dd, mm, yy = int(m_d.group(1)), int(m_d.group(2)), int(m_d.group(3) or now_dt.year)
            if yy < 100:
                yy += 2000
            try:
                return now_dt.replace(year=yy, month=mm, day=dd, hour=23, minute=59, second=59, microsecond=0)
            except ValueError:
                return None
        if re.search(r"h[ôo]m\s+qua", d_txt, re.IGNORECASE):
            return (now_dt - timedelta(days=1)).replace(hour=23, minute=59, second=59, microsecond=0)
        if re.search(r"h[ôo]m\s+nay", d_txt, re.IGNORECASE):
            return now_dt
        return None

    @staticmethod
    def _extract_dom_epoch_time(*tokens: Any) -> Optional[datetime]:
        """Trích xuất mốc thời gian chính xác tới mili-giây từ id/data-qid của Zalo Web (ví dụ bb_msg_id_1796536431975)."""
        for tok in tokens:
            if tok is None:
                continue
            if isinstance(tok, (int, float)) and 1577836800000 <= tok <= 4102444800000:
                return datetime.fromtimestamp(float(tok) / 1000.0, VIETNAM_TIMEZONE)
            s = str(tok).strip()
            if not s:
                continue
            for m in re.finditer(r"(?:bb_msg_id_|message-frame_|@|-)(\d{13})(?:\D|$)", s):
                ms = int(m.group(1))
                if 1577836800000 <= ms <= 4102444800000:
                    return datetime.fromtimestamp(ms / 1000.0, VIETNAM_TIMEZONE)
        return None

    @staticmethod
    def _extract_dom_sender_uid(*tokens: Any) -> str:
        """Trích xuất UID người gửi từ data-ava-uid hoặc id/data-qid dạng <ts13>_<senderUid>_g<groupId>."""
        for tok in tokens:
            s = str(tok or "").strip()
            if not s:
                continue
            if re.fullmatch(r"\d{12,24}", s):
                return f"uid:{s}"
            m = re.search(r"\d{13}[_-](\d{12,24})[_-]g\d+", s)
            if m:
                return f"uid:{m.group(1)}"
        return ""


    @staticmethod
    def _raise_if_profile_in_use(error: Exception) -> None:
        _raise_if_profile_in_use_fn(error)

    def _get_browser_context(self, p, headless: bool = False):
        return _get_browser_context_fn(p, headless=headless)

    def launch_direct_browser(self) -> Dict[str, Any]:
        return self.launch_for_login()

    def _dismiss_popups(self, page):
        _dismiss_popups_fn(page)

    def _save_message_images(
        self,
        request_context,
        bubble,
        group_name: str,
        raw_text: str = "",
        exclude_urls: Optional[set] = None,
        include_context: bool = False,
    ) -> tuple:
        return _module_save_message_images(
            request_context,
            bubble,
            group_name,
            raw_text=raw_text,
            exclude_urls=exclude_urls,
            include_context=include_context,
        )

    def launch_for_login(self) -> Dict[str, Any]:
        return launch_zalo_login()

    def scan_group_messages(
        self,
        target_groups: List[str],
        max_messages_per_group: int = 30,
        on_message: Optional[Callable[[Dict[str, Any]], Optional[bool]]] = None,
        on_progress: Optional[Callable[[str, int, int], None]] = None,
        on_unmatched_images: Optional[Callable[[Dict[str, Any]], None]] = None,
        skip_existing: bool = True,
        since_timestamp: Optional[datetime] = None,
        _retry_only: Optional[set] = None,
        _retry_groups: Optional[set] = None,
    ) -> List[Dict[str, Any]]:
        """
        Mở Zalo Web (dùng session đã lưu), vào từng nhóm trong danh sách và trích xuất tin nhắn mới nhất.
        Ảnh ghép tự động theo quy tắc nhóm; ảnh không ghép được sẽ chuyển cho callback xác nhận.
        """
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise RuntimeError("Playwright chưa được cài đặt.")

        collected_messages = []
        retry_keys = set()
        retry_groups = set()
        
        with sync_playwright() as p:
            browser = self._get_browser_context(p, headless=self.headless)
            page = browser.pages[0] if len(browser.pages) > 0 else browser.new_page()
            try:
                page.goto("https://chat.zalo.me", wait_until="domcontentloaded", timeout=45000)
                
                # Chờ Zalo vượt qua màn hình logo khởi động và vào giao diện chính
                is_ready = False
                for attempt_idx in range(60):
                    self._dismiss_popups(page)

                    # Dấu hiệu giao diện chính đã tải xong: có ô tìm kiếm hoặc thanh menu/avatar
                    if (page.locator("#contact-search-input").count() > 0 or 
                        page.locator("input[placeholder*='Tìm kiếm']").count() > 0 or
                        page.locator(".nav-tabs").count() > 0 or 
                        page.locator("#nav_tabs").count() > 0 or 
                        page.locator(".zl-avatar").count() > 0 or
                        page.locator(".zl-sidebar").count() > 0 or 
                        page.locator(".left-sidebar").count() > 0 or
                        page.locator(".conv-item").count() > 0 or
                        page.locator("#chat-input").count() > 0):
                        is_ready = True
                        break
                    if attempt_idx < 59:
                        time.sleep(0.4)

                # Chụp ảnh trạng thái để kiểm tra nếu cần
                try:
                    page.screenshot(path=str(SESSION_DIR.parent / "zalo_debug.png"))
                except Exception:
                    pass

                if not is_ready:
                    browser.close()
                    raise RuntimeError("Chưa nhận diện phiên đăng nhập Zalo. Hãy nhấn lại nút '1. Mở Zalo Web Quét Mã QR' trước!")

                time.sleep(0.5)
                self._dismiss_popups(page)

                # Tìm ô tìm kiếm tin nhắn / nhóm của Zalo
                search_input = None
                selectors = [
                    "#contact-search-input",
                    "input[placeholder*='Tìm kiếm']",
                    "input[placeholder*='Search']",
                    "input[type='text']"
                ]
                for sel in selectors:
                    loc = page.locator(sel).first
                    if loc.count() > 0 and loc.is_visible():
                        search_input = loc
                        break

                for group_name in target_groups:
                    group_name = group_name.strip()
                    if not group_name:
                        continue
                    
                    existing_hashes = (
                        get_existing_message_hashes(group_name)
                        if (skip_existing and _retry_only is None and _retry_groups is None)
                        else set()
                    )
                    group_since_time = since_timestamp if since_timestamp is not None else (
                        (get_last_scan_time(group_name) or get_last_scan_time())
                        if skip_existing
                        else None
                    )
                    if group_since_time is not None and group_since_time.tzinfo is None:
                        group_since_time = group_since_time.replace(tzinfo=VIETNAM_TIMEZONE)
                    
                    try:
                        # 1. Ưu tiên click trực tiếp nhóm ở sidebar nếu đang ở top danh sách chat
                        clicked_direct = False
                        try:
                            _click_exact_group(page, group_name, max_attempts=2)
                            clicked_direct = True
                            self._wait_page_ms(page, 450)
                        except Exception:
                            clicked_direct = False

                        if not clicked_direct:
                            if search_input and search_input.is_visible():
                                search_input.click()
                                self._wait_page_ms(page, 120)
                                search_input.fill("")
                                search_input.fill(group_name)
                                self._wait_page_ms(page, 550)

                                # Chỉ mở kết quả trùng tên chính xác, tránh nhóm có tên gần giống.
                                _click_exact_group(page, group_name, max_attempts=5)
                                self._wait_page_ms(page, 600)
                            else:
                                _click_exact_group(page, group_name, max_attempts=5)
                                self._wait_page_ms(page, 600)
                        
                        message_selector = (
                            ".message-view, .chat-item, .card--text, "
                            "div[id^='msg_'], div[id^='bb_msg_id_'], .content-bubble, .chat-message"
                        )
                        message_locator = page.locator(message_selector)
                        # One listing can span separate text, sticker, and photo bubbles.
                        bubble_context_limit = max(
                            1, max_messages_per_group * 3
                        )
                        # Khi có mốc quét trước (group_since_time), cho phép cuộn sâu tới 300 lần
                        # để không bao giờ bị dừng non trước khi chạm mốc thời gian cũ.
                        scroll_attempts = (
                            300
                            if group_since_time is not None
                            else min(12, max(3, (bubble_context_limit + 9) // 10))
                        )
                        now_vn = datetime.now(VIETNAM_TIMEZONE)

                        # Đảm bảo khung chat ở vị trí đáy ổn định trước khi đọc ngày tham chiếu và thu thập cuốn chiếu từ dưới lên
                        try:
                            prev_bottom_sig = None
                            for _bottom_try in range(4):
                                bottom_state = page.evaluate(
                                    f"""(sel) => {{
                                        {_FIND_SCROLL_CONTAINER_JS}
                                        const jumpBtn = document.querySelector('[class*="scroll-to-bottom"], [class*="unread-below"], [data-id*="scrollBottom"]');
                                        if (jumpBtn && jumpBtn.offsetParent !== null) {{
                                            try {{ jumpBtn.click(); }} catch (e) {{}}
                                        }}
                                        const el = _findChatScrollEl();
                                        if (el) {{
                                            el.scrollTop = el.scrollHeight;
                                        }}
                                        const nodes = Array.from(document.querySelectorAll(sel));
                                        const lastNode = nodes.length ? nodes[nodes.length - 1] : null;
                                        if (lastNode) {{
                                            try {{ lastNode.scrollIntoView({{ behavior: 'instant', block: 'end' }}); }} catch (e) {{}}
                                        }}
                                        if (!el && !lastNode) return null;
                                        return {{
                                            scrollTop: el ? el.scrollTop : 0,
                                            scrollHeight: el ? el.scrollHeight : 0,
                                            clientHeight: el ? el.clientHeight : 0,
                                            bubbleCount: nodes.length,
                                            lastText: lastNode ? (lastNode.innerText || '').trim().slice(-80) : ''
                                        }};
                                    }}""",
                                    message_selector,
                                )
                                self._wait_page_ms(page, 300)
                                if not isinstance(bottom_state, dict):
                                    break
                                cur_sig = (
                                    bottom_state.get("scrollHeight", 0),
                                    bottom_state.get("bubbleCount", 0),
                                    bottom_state.get("lastText", ""),
                                )
                                at_bottom = (
                                    bottom_state.get("scrollHeight", 0) <= bottom_state.get("clientHeight", 0) + 20
                                    or (
                                        bottom_state.get("scrollTop", 0) + bottom_state.get("clientHeight", 0)
                                        >= bottom_state.get("scrollHeight", 0) - 20
                                    )
                                )
                                if at_bottom and cur_sig == prev_bottom_sig:
                                    break
                                prev_bottom_sig = cur_sig
                        except Exception:
                            pass

                        chat_ref_dt = None
                        try:
                            date_els = page.locator(".chat-date, .message-date, [class*='date-divider'], [class*='chat-date']").all()
                            for d_el in reversed(date_els[-5:]):
                                parsed_d = self._parse_date_label((d_el.inner_text() or "").strip(), now_vn)
                                if parsed_d is not None:
                                    chat_ref_dt = parsed_d
                                    break
                        except Exception:
                            chat_ref_dt = None

                        since_cutoff = (
                            group_since_time.replace(second=0, microsecond=0) - timedelta(minutes=2)
                            if group_since_time is not None
                            else None
                        )
                        # Kiểm tra nhanh ở đáy khung chat: lọc bỏ node cha/con lồng nhau và dedupe để tránh 1 tin bị đếm thành 3.
                        if existing_hashes:
                            try:
                                bottom_candidates = page.evaluate(
                                    """(sel) => {
                                        const nodes = Array.from(document.querySelectorAll(sel));
                                        const out = [];
                                        const seenKeys = new Set();
                                        for (const el of nodes) {
                                            if (el.classList && el.classList.contains('message-view')) {
                                                if (el.querySelector('.chat-item, div[id^="msg_"], div[id^="bb_msg_id_"], .chat-message, .card--text, .content-bubble')) continue;
                                            }
                                            const childMsgs = el.querySelectorAll('div[id^="bb_msg_id_"], div[id^="msg_"], .chat-message[data-component="bubble-message"], .chat-message');
                                            if (childMsgs.length > 1) continue;
                                            if (el.classList && el.classList.contains('chat-item') && childMsgs.length === 1) continue;
                                            const parentBubble = el.parentElement
                                                ? el.parentElement.closest('div[id^="bb_msg_id_"], div[id^="msg_"], .chat-message, .card--text')
                                                : null;
                                            if (parentBubble && nodes.includes(parentBubble)) {
                                                const subMsgs = parentBubble.querySelectorAll('div[id^="bb_msg_id_"], div[id^="msg_"], .chat-message');
                                                if (subMsgs.length <= 1) continue;
                                            }
                                            const txt = (el.innerText || '').trim();
                                            const qidNode = el.querySelector('[data-qid]');
                                            const qid = el.getAttribute('data-qid') || (qidNode ? qidNode.getAttribute('data-qid') : '') || '';
                                            const uid = el.id || el.getAttribute('data-id') || qid || txt.slice(0, 80);
                                            if (seenKeys.has(uid)) continue;
                                            seenKeys.add(uid);
                                            let tStr = '';
                                            const timeEls = el.querySelectorAll('.card-send-time__sendTime, .msg-time, [class*="sendTime"], [class*="message-time"]');
                                            for (const tEl of timeEls) {
                                                if (!tEl.closest('[class*="quote"]')) {
                                                    tStr = (tEl.innerText || '').trim();
                                                    if (tStr) break;
                                                }
                                            }
                                            if (!tStr) {
                                                const grp = el.closest('.chat-group, .message-group');
                                                if (grp) {
                                                    const gTimeEls = grp.querySelectorAll('.card-send-time__sendTime, .msg-time, [class*="sendTime"], [class*="message-time"]');
                                                    for (let i = gTimeEls.length - 1; i >= 0; i--) {
                                                        if (!gTimeEls[i].closest('[class*="quote"]')) {
                                                            tStr = (gTimeEls[i].innerText || '').trim();
                                                            if (tStr) break;
                                                        }
                                                    }
                                                }
                                            }
                                            out.push({ text: txt, domTime: tStr, uid, qid });
                                        }
                                        return out.slice(-10);
                                    }""",
                                    message_selector,
                                ) or []
                                if bottom_candidates:
                                    consecutive_existing = 0
                                    for item in reversed(bottom_candidates):
                                        b_txt = (item.get("text") or item.get("rawText") or "").strip()
                                        if len(b_txt) >= 15 and not is_ignorable_message(b_txt) and not _is_image_attachment_metadata(b_txt):
                                            if compute_hash(b_txt, group_name) in existing_hashes:
                                                b_dom_time = None
                                                if since_cutoff is not None:
                                                    b_dom_time = self._extract_dom_epoch_time(item.get("uid"), item.get("qid"))
                                                    dom_t_str = (item.get("domTime") or "").strip()
                                                    if b_dom_time is None and dom_t_str:
                                                        b_dom_time = parse_zalo_message_time(dom_t_str, reference_dt=chat_ref_dt)
                                                    if b_dom_time is None:
                                                        b_dom_time = parse_zalo_message_time(b_txt, reference_dt=chat_ref_dt)
                                                    if b_dom_time is None or b_dom_time >= since_cutoff:
                                                        break
                                                consecutive_existing += 1
                                                if consecutive_existing >= 3:
                                                    _safe_print(f"[Zalo] Nhóm '{group_name}': 3 tin mới nhất liên tiếp đã được quét ở lần trước, dừng cuộn.")
                                                    scroll_attempts = 0
                                                    break
                                            else:
                                                break
                            except Exception:
                                pass

                        # Đảm bảo chuột hover vào giữa khung chat để sự kiện cuộn (wheel) có tác dụng
                        try:
                            chat_viewport = page.locator(
                                "#chatViewContainer, .chat-message-list, .message-view, .chat-scroll, [data-id='div_Messages_Wrapper']"
                            ).first
                            if chat_viewport.count() > 0:
                                box = chat_viewport.bounding_box()
                                if box:
                                    page.mouse.move(
                                        box["x"] + box["width"] / 2,
                                        box["y"] + box["height"] / 2,
                                    )
                        except Exception:
                            pass

                        stagnant_scrolls = 0
                        prev_bubble_count = -1
                        prev_first_txt = None
                        group_messages = []
                        ambiguous_container_messages = []
                        bubble_records = []
                        seen_bubble_keys = set()
                        duplicate_img_urls = set()
                        scanned_bubble_keys_with_media = set()
                        total_seen_bubbles = 0

                        reached_since_time = False
                        older_timed_streak = 0
                        active_date_label_dt = None
                        cutoff_checked_keys = set()
                        consecutive_existing_in_scroll = 0
                        existing_checked_keys = set()
                        running_ref_dt = chat_ref_dt
                        last_seen_b_time = None
                        prev_step_keys = set()
                        ordered_bubble_keys = []
                        # Thu thập cuốn chiếu từ đáy lên trên để tránh virtualized list gỡ tin đáy khỏi DOM
                        for _scroll_step in range(scroll_attempts + 1):
                            step_anchor_scroll = None
                            try:
                                _s_state = page.evaluate(
                                    f"""() => {{
                                        {_FIND_SCROLL_CONTAINER_JS}
                                        const el = _findChatScrollEl();
                                        if (!el) return null;
                                        return {{
                                            scrollTop: el.scrollTop || 0,
                                            clientHeight: el.clientHeight || 800,
                                            scrollHeight: el.scrollHeight || 0
                                        }};
                                    }}"""
                                )
                                if isinstance(_s_state, dict):
                                    step_anchor_scroll = _s_state
                            except Exception:
                                step_anchor_scroll = None

                            curr_bubbles = message_locator.all()
                            dom_snapshot = []
                            try:
                                dom_snapshot = page.evaluate(
                                    """(sel) => {
                                        const scrollRoot = document.querySelector('#chatViewContainer, .chat-message-list, .message-view, .chat-scroll, [data-id="div_Messages_Wrapper"]') || document;
                                        const nodes = Array.from(document.querySelectorAll(sel));
                                        const dividers = Array.from(
                                            scrollRoot.querySelectorAll('.chat-date, .message-date, [class*="date-divider"], [class*="chat-date"]')
                                        ).map(d => ({
                                            top: d.getBoundingClientRect().top,
                                            text: (d.innerText || '').trim()
                                        })).filter(d => d.text).sort((a, b) => a.top - b.top);
                                        return nodes.map((el, idx) => {
                                            // Loại trừ container .message-view, container chứa nhiều tin con (>1), hoặc vỏ .chat-item bọc ngoài 1 .chat-message
                                            let skip = false;
                                            if (el.classList && el.classList.contains('message-view')) {
                                                if (el.querySelector('.chat-item, div[id^="msg_"], div[id^="bb_msg_id_"], .chat-message, .card--text, .content-bubble')) {
                                                    skip = true;
                                                }
                                            }
                                            if (!skip) {
                                                const childMsgs = el.querySelectorAll('div[id^="bb_msg_id_"], div[id^="msg_"], .chat-message[data-component="bubble-message"], .chat-message');
                                                if (childMsgs.length > 1) {
                                                    skip = true;
                                                } else if (el.classList && el.classList.contains('chat-item') && childMsgs.length === 1 && nodes.includes(childMsgs[0])) {
                                                    skip = true;
                                                }
                                            }
                                            if (!skip) {
                                                const parentBubble = el.parentElement
                                                    ? el.parentElement.closest('div[id^="bb_msg_id_"], div[id^="msg_"], .chat-message, .card--text')
                                                    : null;
                                                if (parentBubble && nodes.includes(parentBubble)) {
                                                    const subMsgs = parentBubble.querySelectorAll('div[id^="bb_msg_id_"], div[id^="msg_"], .chat-message');
                                                    if (subMsgs.length <= 1) skip = true;
                                                }
                                            }
                                            let scanUid = el.getAttribute('data-zalo-scan-uid') || '';
                                            if (!skip && !scanUid) {
                                                scanUid = 'zscan_' + Date.now() + '_' + idx + '_' + Math.random().toString(36).slice(2, 8);
                                                el.setAttribute('data-zalo-scan-uid', scanUid);
                                            }
                                            const qidEl = skip ? null : el.querySelector('[data-qid]');
                                            const qid = skip ? '' : (el.getAttribute('data-qid') || (qidEl ? qidEl.getAttribute('data-qid') : '') || '');
                                            const frameEl = skip ? null : el.querySelector('[id^="message-frame_"]');
                                            const frameId = frameEl ? (frameEl.id || '') : '';
                                            const uid = el.id || el.getAttribute('data-id') || qid || frameId || scanUid;
                                            const rectTop = el.getBoundingClientRect().top;
                                            let dateLabel = '';
                                            for (let i = dividers.length - 1; i >= 0; i--) {
                                                if (dividers[i].top <= rectTop + 4) {
                                                    dateLabel = dividers[i].text;
                                                    break;
                                                }
                                            }
                                            let nextDateLabel = '';
                                            for (let i = 0; i < dividers.length; i++) {
                                                if (dividers[i].top > rectTop + 4) {
                                                    nextDateLabel = dividers[i].text;
                                                    break;
                                                }
                                            }
                                            let sender = '';
                                            const senderEl = el.querySelector('.message-sender-name-content, .message-sender-name, .sender-name, [class*="sender-name"]');
                                            if (senderEl && !senderEl.closest('[class*="quote"]')) {
                                                sender = (senderEl.innerText || '').replace(/^a\s*\n+/i, '').trim();
                                            }
                                            if (!sender) {
                                                const grpEl = el.closest('.chat-group, .message-group, .chat-item');
                                                if (grpEl) {
                                                    const grpSender = grpEl.querySelector('.message-sender-name-content, .message-sender-name, .sender-name, [class*="sender-name"]');
                                                    if (grpSender && !grpSender.closest('[class*="quote"]')) {
                                                        sender = (grpSender.innerText || '').replace(/^a\s*\n+/i, '').trim();
                                                    }
                                                }
                                            }
                                            let senderUid = '';
                                            const chatItemEl = el.closest('.chat-item') || el;
                                            const avaNode = chatItemEl ? chatItemEl.querySelector('[data-ava-uid]') : null;
                                            if (avaNode) {
                                                senderUid = (avaNode.getAttribute('data-ava-uid') || '').trim();
                                            }
                                            const groupedWithPrev = !avaNode && !sender && !skip && !!el.closest('.chat-item');
                                            if (!sender && (el.classList.contains('me') || el.closest('.me'))) {
                                                sender = '__SELF_ME__';
                                            }
                                            let domTime = '';
                                            let isGroupTime = false;
                                            const timeEls = el.querySelectorAll('.card-send-time__sendTime, .msg-time, [class*="sendTime"], [class*="message-time"]');
                                            for (const tEl of timeEls) {
                                                if (!tEl.closest('[class*="quote"]')) {
                                                    domTime = (tEl.innerText || '').trim();
                                                    if (domTime) break;
                                                }
                                            }
                                            if (!domTime) {
                                                const grpEl = el.closest('.chat-group, .message-group');
                                                if (grpEl) {
                                                    const grpTimeEls = grpEl.querySelectorAll('.card-send-time__sendTime, .msg-time, [class*="sendTime"], [class*="message-time"]');
                                                    for (let i = grpTimeEls.length - 1; i >= 0; i--) {
                                                        const tEl = grpTimeEls[i];
                                                        if (!tEl.closest('[class*="quote"]')) {
                                                            domTime = (tEl.innerText || '').trim();
                                                            if (domTime) {
                                                                isGroupTime = true;
                                                                break;
                                                            }
                                                        }
                                                    }
                                                }
                                            }
                                            const rawText = skip ? '' : (el.innerText || '').trim();
                                            let nonQuoteText = rawText;
                                            if (!skip && el.querySelector('[class*="quote"], .quote-banner, .quote-content')) {
                                                const parts = [];
                                                const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT, null);
                                                let n;
                                                while ((n = walker.nextNode())) {
                                                    const p = n.parentElement;
                                                    if (p && p.closest('[class*="quote"], .quote-banner, .quote-content')) continue;
                                                    const t = (n.nodeValue || '').trim();
                                                    if (t) parts.push(t);
                                                }
                                                nonQuoteText = parts.join('\n');
                                            }
                                            let hasExpandBtn = false;
                                            if (!skip) {
                                                const btns = el.querySelectorAll('a, button, span, div');
                                                for (const b of btns) {
                                                    if (b.children.length === 0) {
                                                        const bt = (b.innerText || '').trim();
                                                        if (bt === 'Xem thêm' || bt === 'See more') {
                                                            hasExpandBtn = true;
                                                            break;
                                                        }
                                                    }
                                                }
                                            }
                                            const mediaEls = skip ? [] : el.querySelectorAll(
                                                'img, [style*="background-image"], [data-src], [data-original], [data-lazy-src], [data-origin-src], [data-hd], .album__item, [data-component="photo"], .photo-item, .chat-image, .picture-item, .card-image, .image-item, div.picture'
                                            );
                                            const imgEls = skip ? [] : Array.from(el.querySelectorAll('img'));
                                            const isStickerOnlyImg = (im) => {
                                                const s = (im.getAttribute('src') || im.getAttribute('data-src') || '').toLowerCase();
                                                return s.includes('sticker') || s.includes('stc-chat.zdn.vn') || s.includes('/api/emoticon/');
                                            };
                                            const isAvatarOrIcon = (im) => {
                                                const s = (im.getAttribute('src') || im.getAttribute('data-src') || '').toLowerCase();
                                                const cls = (im.className || '').toString().toLowerCase();
                                                return s.includes('avatar') || s.includes('ava-talk.zadn.vn') || s.includes('emoji') || s.includes('iconlike') || cls.includes('react-icon');
                                            };
                                            const contentImgs = imgEls.filter(im => !isStickerOnlyImg(im) && !isAvatarOrIcon(im));
                                            const rawPhotoContainers = skip ? [] : Array.from(el.querySelectorAll('.album__item, .photo-item, .chat-image, .picture-item, .card-image, .image-item, div.picture')).filter(
                                                pc => !pc.querySelector('.recalled-bg-color, [data-translate-inner="STR_RECALLED"]')
                                            );
                                            const photoContainers = rawPhotoContainers;
                                            const hasSticker = !skip && (
                                                ((!!el.querySelector('[data-component="sticker"], .sticker-message, [class*="sticker"]')) && contentImgs.length === 0 && photoContainers.length === 0) ||
                                                (imgEls.length > 0 && imgEls.every(isStickerOnlyImg))
                                            );
                                            const hasMedia = (contentImgs.length > 0 || photoContainers.length > 0) && !hasSticker;
                                            const imgSrcs = contentImgs.map(
                                                im => im.getAttribute('src') || im.getAttribute('data-src') || ''
                                            ).filter(Boolean);
                                            const allImgsReady = contentImgs.length > 0 && contentImgs.length >= photoContainers.length && contentImgs.every(im => {
                                                const s = im.getAttribute('src') || '';
                                                return s !== '' && !s.startsWith('data:image/svg') && !s.includes('R0lGODlhAQAB') && im.complete && im.naturalWidth > 0;
                                            });
                                            let hasPlusOverlay = false;
                                            let plusCount = 0;
                                            if (!skip && hasMedia) {
                                                const mediaContainer = el.querySelector('.photo-item, .picture-item, .image-item, .chat-image, [class*="album"], [class*="media"], [class*="image-grid"], div.picture') || el;
                                                const badgeEls = mediaContainer.querySelectorAll('span, div, p');
                                                for (const be of badgeEls) {
                                                    if (be.children.length === 0) {
                                                        const bt = (be.innerText || '').trim();
                                                        const mPlus = bt.match(/^\+(\d{1,3})$/);
                                                        if (mPlus) {
                                                            hasPlusOverlay = true;
                                                            plusCount = parseInt(mPlus[1], 10) || 0;
                                                            break;
                                                        }
                                                    }
                                                }
                                            }
                                            return { skip, uid, qid, frameId, scanUid, dateLabel, nextDateLabel, sender, senderUid, groupedWithPrev, domTime, isGroupTime, imgSrcs, albumTileCount: photoContainers.length, rawText, nonQuoteText, hasExpandBtn, hasMedia, allImgsReady, hasSticker, hasPlusOverlay, plusCount };
                                        });
                                    }""",
                                    message_selector,
                                ) or []
                            except Exception:
                                dom_snapshot = []

                            use_dom_snapshot = len(dom_snapshot) == len(curr_bubbles) and len(dom_snapshot) > 0
                            step_seen_keys = set()
                            step_order_keys_rev = []

                            for rev_offset, bubble in enumerate(reversed(curr_bubbles)):
                                orig_idx = len(curr_bubbles) - 1 - rev_offset
                                snap = dom_snapshot[orig_idx] if use_dom_snapshot else {}
                                if snap.get("skip"):
                                    continue
                                if group_since_time is None and total_seen_bubbles >= bubble_context_limit:
                                    break
                                current_bubble_key = None
                                try:
                                    pre_text = snap["rawText"] if (use_dom_snapshot and "rawText" in snap) else bubble.inner_text().strip()
                                    non_quote_text = snap.get("nonQuoteText") or ""
                                    time_fallback_text = non_quote_text or pre_text
                                    parsed_label_dt = (
                                        self._parse_date_label(snap.get("dateLabel", ""), now_vn)
                                        if snap.get("dateLabel")
                                        else None
                                    )
                                    next_label_dt = (
                                        self._parse_date_label(snap.get("nextDateLabel", ""), now_vn)
                                        if snap.get("nextDateLabel")
                                        else None
                                    )
                                    if parsed_label_dt is not None:
                                        active_date_label_dt = parsed_label_dt
                                        running_ref_dt = parsed_label_dt
                                    elif next_label_dt is not None and running_ref_dt is not None and running_ref_dt.date() >= next_label_dt.date():
                                        # Divider nằm ngay dưới bubble -> bubble thuộc ngày trước ngày của divider đó
                                        running_ref_dt = (next_label_dt - timedelta(days=1)).replace(hour=23, minute=59, second=59, microsecond=0)
                                        active_date_label_dt = None
                                    if parsed_label_dt is not None:
                                        bubble_ref_dt = parsed_label_dt
                                    elif running_ref_dt is not None:
                                        bubble_ref_dt = running_ref_dt
                                    elif last_seen_b_time is not None:
                                        end_of_last = last_seen_b_time.replace(hour=23, minute=59, second=59, microsecond=0)
                                        bubble_ref_dt = min(now_vn, end_of_last) if last_seen_b_time.date() == now_vn.date() else end_of_last
                                    else:
                                        bubble_ref_dt = None

                                    epoch_b_time = self._extract_dom_epoch_time(
                                        snap.get("uid"),
                                        snap.get("qid"),
                                        snap.get("frameId"),
                                    )
                                    dom_time_str = snap.get("domTime", "")
                                    b_time = epoch_b_time
                                    if b_time is None and dom_time_str:
                                        b_time = parse_zalo_message_time(dom_time_str, reference_dt=bubble_ref_dt)
                                    if b_time is None and time_fallback_text:
                                        b_time = parse_zalo_message_time(time_fallback_text, reference_dt=bubble_ref_dt)

                                    is_reliable_time = (epoch_b_time is not None) or bool(dom_time_str) or (b_time is not None)
                                    if (
                                        epoch_b_time is None
                                        and b_time is not None
                                        and parsed_label_dt is None
                                        and last_seen_b_time is not None
                                        and is_reliable_time
                                        and b_time > last_seen_b_time + timedelta(hours=2)
                                    ):
                                        while b_time > last_seen_b_time + timedelta(hours=2):
                                            b_time = b_time - timedelta(days=1)
                                        running_ref_dt = b_time.replace(hour=23, minute=59, second=59, microsecond=0)

                                    if b_time is not None and is_reliable_time:
                                        if epoch_b_time is not None or last_seen_b_time is None or b_time <= last_seen_b_time + timedelta(hours=2):
                                            last_seen_b_time = b_time
                                            if parsed_label_dt is None:
                                                end_of_b_day = b_time.replace(hour=23, minute=59, second=59, microsecond=0)
                                                running_ref_dt = min(now_vn, end_of_b_day) if b_time.date() == now_vn.date() else end_of_b_day

                                    dom_id = snap.get("uid", "")
                                    scan_uid = snap.get("scanUid", "")
                                    img_srcs = snap.get("imgSrcs", [])
                                    if not dom_id and not use_dom_snapshot:
                                        try:
                                            dom_id, first_img_src = bubble.evaluate(
                                                """(el) => {
                                                    let suid = el.getAttribute('data-zalo-scan-uid') || '';
                                                    if (!suid) {
                                                        suid = 'zscan_' + Date.now() + '_' + Math.random().toString(36).slice(2, 8);
                                                        el.setAttribute('data-zalo-scan-uid', suid);
                                                    }
                                                    const id = el.id || el.getAttribute('data-id') || el.getAttribute('data-qid') || suid;
                                                    const img = el.querySelector('img');
                                                    const src = img ? (img.getAttribute('src') || '') : '';
                                                    return [id, src];
                                                }"""
                                            )
                                            if first_img_src:
                                                img_srcs = [first_img_src]
                                        except Exception:
                                            pass

                                    if dom_id:
                                        bubble_key = f"id:{dom_id}"
                                    else:
                                        raw_sig = f"{pre_text}|{len(pre_text)}|{'|'.join(img_srcs)}"
                                        bubble_key = f"h:{hashlib.sha256(raw_sig.encode('utf-8')).hexdigest()}"
                                    current_bubble_key = bubble_key
                                    step_seen_keys.add(bubble_key)
                                    step_order_keys_rev.append(bubble_key)

                                    if non_quote_text and non_quote_text != pre_text and is_out_of_stock_message(non_quote_text):
                                        if bubble_key not in seen_bubble_keys:
                                            seen_bubble_keys.add(bubble_key)
                                            bubble_records.append(
                                                {
                                                    "bubble_index": 0,
                                                    "bubble_key": bubble_key,
                                                    "scan_uid": scan_uid,
                                                    "raw_text": pre_text,
                                                    "is_text_candidate": False,
                                                    "is_boundary_only": True,
                                                    "sender": snap.get("sender") or "Thành viên nhóm",
                                                    "msg_time": b_time,
                                                }
                                            )
                                            group_messages.append(
                                                {
                                                    "_is_boundary_only": True,
                                                    "raw_text": pre_text,
                                                    "sender": snap.get("sender") or "Thành viên nhóm",
                                                    "_msg_time": b_time,
                                                    "_bubble_index": 0,
                                                    "_bubble_key": bubble_key,
                                                    "_scan_uid": scan_uid,
                                                }
                                            )
                                        continue

                                    if since_cutoff is not None:
                                        if b_time is not None and b_time < since_cutoff:
                                            if is_reliable_time and bubble_key not in cutoff_checked_keys:
                                                cutoff_checked_keys.add(bubble_key)
                                                older_timed_streak += 1
                                                # Hard guard: nếu đã lùi quá 15 phút trước since_cutoff -> dừng ngay
                                                if b_time < since_cutoff - timedelta(minutes=15):
                                                    reached_since_time = True
                                                    break
                                            if bubble_key not in seen_bubble_keys and len(_normalize_message_text(pre_text)) >= 15:
                                                seen_bubble_keys.add(bubble_key)
                                                bubble_records.append(
                                                    {
                                                        "bubble_index": 0,
                                                        "bubble_key": bubble_key,
                                                        "scan_uid": scan_uid,
                                                        "raw_text": pre_text,
                                                        "is_text_candidate": False,
                                                        "is_boundary_only": True,
                                                        "sender": snap.get("sender") or "Thành viên nhóm",
                                                        "msg_time": b_time,
                                                    }
                                                )
                                                group_messages.append(
                                                    {
                                                        "_is_boundary_only": True,
                                                        "_is_cutoff_skip": True,
                                                        "raw_text": pre_text,
                                                        "sender": snap.get("sender") or "Thành viên nhóm",
                                                        "_msg_time": b_time,
                                                        "_bubble_index": 0,
                                                        "_bubble_key": bubble_key,
                                                        "_scan_uid": scan_uid,
                                                    }
                                                )
                                            # Dừng toàn vòng cuộn khi gặp >= 2 bubble mới duyệt có thời gian cũ hơn mốc
                                            if older_timed_streak >= 2:
                                                reached_since_time = True
                                                break
                                            continue
                                        elif b_time is not None and is_reliable_time and bubble_key not in seen_bubble_keys and bubble_key not in cutoff_checked_keys:
                                            cutoff_checked_keys.add(bubble_key)
                                            older_timed_streak = 0

                                    if bubble_key in seen_bubble_keys:
                                        continue
                                    seen_bubble_keys.add(bubble_key)
                                    total_seen_bubbles += 1

                                    if on_progress:
                                        on_progress(
                                            group_name,
                                            total_seen_bubbles,
                                            max(total_seen_bubbles, len(curr_bubbles)),
                                        )

                                    need_expand_check = (not use_dom_snapshot) or bool(snap.get("hasExpandBtn"))
                                    need_media_scan = (not use_dom_snapshot) or bool(snap.get("hasMedia"))

                                    active_bubble = bubble
                                    if (need_expand_check or need_media_scan) and use_dom_snapshot and scan_uid:
                                        pinned = page.locator(f'[data-zalo-scan-uid="{scan_uid}"]').first
                                        if pinned.count() == 0:
                                            # Node bị virtual scroll gỡ khỏi DOM trước khi đọc -> bỏ khỏi seen_bubble_keys để bước sau quét lại
                                            seen_bubble_keys.discard(bubble_key)
                                            continue
                                        active_bubble = pinned

                                    has_expanded = False
                                    bubble_saved_scroll = None
                                    if need_expand_check or need_media_scan:
                                        try:
                                            _bs = page.evaluate(
                                                f"() => {{ {_FIND_SCROLL_CONTAINER_JS}; const el = _findChatScrollEl(); return el ? {{ st: el.scrollTop, sh: el.scrollHeight }} : null; }}"
                                            )
                                            if isinstance(_bs, dict):
                                                bubble_saved_scroll = _bs
                                        except Exception:
                                            bubble_saved_scroll = None
                                        try:
                                            active_bubble.scroll_into_view_if_needed(timeout=1500)
                                        except Exception:
                                            pass

                                    if need_expand_check:
                                        try:
                                            for _expand_label in ("Xem thêm", "See more"):
                                                _expand_btn = active_bubble.locator(
                                                    f"text={_expand_label}"
                                                ).first
                                                if (
                                                    _expand_btn.count() > 0
                                                    and _expand_btn.is_visible(timeout=200)
                                                ):
                                                    _expand_btn.click(timeout=1000)
                                                    has_expanded = True
                                                    time.sleep(0.35)
                                                    break
                                        except Exception:
                                            pass

                                    if has_expanded:
                                        text = active_bubble.inner_text(timeout=3000).strip()
                                    elif not use_dom_snapshot and need_media_scan:
                                        # Trong fallback không có snapshot, đọc lại inner_text sau scroll để tránh lệch DOM
                                        post_text = active_bubble.inner_text().strip()
                                        text = post_text or pre_text
                                    else:
                                        text = pre_text
                                    sender_uid = self._extract_dom_sender_uid(
                                        snap.get("senderUid"),
                                        snap.get("uid"),
                                        snap.get("qid"),
                                    )
                                    sender_name = snap.get("sender") or sender_uid or "Thành viên nhóm"

                                    is_text_candidate = (
                                        len(text) >= 15
                                        and not is_ignorable_message(text)
                                        and not _is_image_attachment_metadata(text)
                                    )

                                    is_duplicate_hash = (
                                        is_text_candidate
                                        and existing_hashes
                                        and compute_hash(text, group_name) in existing_hashes
                                    )

                                    if is_text_candidate and existing_hashes and bubble_key not in existing_checked_keys:
                                        existing_checked_keys.add(bubble_key)
                                        if is_duplicate_hash:
                                            consecutive_existing_in_scroll += 1
                                        else:
                                            consecutive_existing_in_scroll = 0

                                    if is_duplicate_hash:
                                        duplicate_img_urls.update(
                                            u for u in img_srcs
                                            if u and not u.startswith(("data:", "blob:")) and "R0lGODlhAQAB" not in u
                                        )
                                        bubble_records.append(
                                            {
                                                "bubble_index": 0,
                                                "bubble_key": bubble_key,
                                                "scan_uid": scan_uid,
                                                "raw_text": text,
                                                "is_text_candidate": True,
                                                "is_duplicate": True,
                                                "is_boundary_only": True,
                                                "sender": sender_name,
                                                "msg_time": b_time,
                                            }
                                        )
                                        group_messages.append(
                                            {
                                                "_is_boundary_only": True,
                                                "raw_text": text,
                                                "sender": sender_name,
                                                "_msg_time": b_time,
                                                "_bubble_index": 0,
                                                "_bubble_key": bubble_key,
                                                "_scan_uid": scan_uid,
                                            }
                                        )
                                        if consecutive_existing_in_scroll >= 5:
                                            _safe_print(f"[Zalo] Nhóm '{group_name}': Gặp {consecutive_existing_in_scroll} tin nhắn liên tiếp đã quét ở lần trước, dừng cuộn.")
                                            reached_since_time = True
                                            break
                                        continue

                                    if need_media_scan or has_expanded:
                                        if not (use_dom_snapshot and snap.get("allImgsReady") and not has_expanded):
                                            try:
                                                img_candidates = active_bubble.locator("img, [style*='background-image'], [data-src], .album__item, [data-component='photo'], .photo-item, .chat-image, div.picture")
                                                candidate_count = img_candidates.count()
                                                if candidate_count > 0:
                                                    try:
                                                        active_bubble.evaluate("""async (b) => {
                                                            const items = b.querySelectorAll('.album__item, [data-component="photo"], img, [style*="background-image"], [data-src], .photo-item, .chat-image, div.picture');
                                                            for (const el of items) {
                                                                if (el.querySelector && el.querySelector('.recalled-bg-color, [data-translate-inner="STR_RECALLED"]')) continue;
                                                                const r = el.getBoundingClientRect();
                                                                const needsMount = (el.classList && el.classList.contains('album__item') && !el.querySelector('img'));
                                                                if (needsMount || r.width === 0 || r.height === 0 || r.bottom < 0 || r.top > (window.innerHeight || 900)) {
                                                                    try {
                                                                        el.scrollIntoView({ behavior: 'instant', block: 'center', inline: 'center' });
                                                                    } catch (e) {}
                                                                    if (needsMount) {
                                                                        await new Promise(res => setTimeout(res, 40));
                                                                    }
                                                                }
                                                            }
                                                        }""")
                                                    except Exception:
                                                        pass
                                                    _poll_deadline = time.time() + (3.2 if candidate_count > 2 else 1.8)
                                                    _last_ready_count = -1
                                                    _stagnant_since = time.time()
                                                    while time.time() < _poll_deadline:
                                                        try:
                                                            _img_status = active_bubble.evaluate("""(b) => {
                                                                const tiles = Array.from(b.querySelectorAll('.album__item')).filter(
                                                                    t => !t.querySelector('.recalled-bg-color, [data-translate-inner="STR_RECALLED"]')
                                                                );
                                                                const imgs = Array.from(b.querySelectorAll('img')).filter(im => {
                                                                    const s = (im.getAttribute('src') || '').toLowerCase();
                                                                    const cls = (im.className || '').toString().toLowerCase();
                                                                    return !s.includes('ava-talk.zadn.vn') && !s.includes('iconlike') && !cls.includes('react-icon');
                                                                });
                                                                if (imgs.length === 0 && tiles.length === 0) return { allReady: true, readyCount: 0 };
                                                                let readyCount = 0;
                                                                for (const img of imgs) {
                                                                    const src = img.getAttribute('src') || '';
                                                                    if (src !== '' && !src.startsWith('data:image/svg') && !src.includes('R0lGODlhAQAB') && img.complete && img.naturalWidth > 0) {
                                                                        readyCount++;
                                                                    }
                                                                }
                                                                const expectedMin = Math.max(imgs.length, tiles.length);
                                                                return { allReady: expectedMin > 0 && readyCount >= expectedMin, readyCount };
                                                            }""")
                                                            if isinstance(_img_status, dict):
                                                                if _img_status.get("allReady"):
                                                                    break
                                                                rc = _img_status.get("readyCount", 0)
                                                                if rc > _last_ready_count:
                                                                    _last_ready_count = rc
                                                                    _stagnant_since = time.time()
                                                                elif time.time() - _stagnant_since >= 1.2:
                                                                    break
                                                            elif _img_status:
                                                                break
                                                        except Exception:
                                                            break
                                                        time.sleep(0.08)
                                                elif has_expanded:
                                                    time.sleep(0.25)
                                            except Exception:
                                                time.sleep(0.05)

                                        images, image_errors = self._save_message_images(
                                            page.request,
                                            active_bubble,
                                            group_name,
                                            text,
                                        )
                                        # Nếu bubble có dấu hiệu album bị ẩn (+N), mở Photo Viewer duyệt đúng số ảnh của album hiện tại
                                        try:
                                            plus_count = int(snap.get("plusCount") or 0) if use_dom_snapshot else 0
                                            has_plus_overlay = bool(snap.get("hasPlusOverlay")) if use_dom_snapshot else bool(re.search(r"(?:^|\s)\+\d{1,3}(?:\s|$)", text))
                                            if not use_dom_snapshot:
                                                m_plus = re.search(r"(?:^|\s)\+(\d{1,3})(?:\s|$)", text)
                                                if m_plus:
                                                    plus_count = int(m_plus.group(1))
                                            if not has_plus_overlay and use_dom_snapshot:
                                                plus_eval = active_bubble.evaluate(
                                                    """(el) => {
                                                        const mediaScope = el.querySelector('.photo-item, .picture-item, .image-item, .chat-image, [class*="album"], [class*="media"], div.picture') || el;
                                                        for (const n of mediaScope.querySelectorAll('span, div, p')) {
                                                            if (n.children.length === 0) {
                                                                const m = (n.innerText || '').trim().match(/^\\+(\\d{1,3})$/);
                                                                if (m) return parseInt(m[1], 10) || 1;
                                                            }
                                                        }
                                                        return 0;
                                                    }"""
                                                )
                                                if isinstance(plus_eval, int) and plus_eval > 0:
                                                    has_plus_overlay = True
                                                    plus_count = plus_eval
                                            expected_album_count = (
                                                min(MAX_IMAGES_PER_ROOM, len(images) + plus_count)
                                                if plus_count > 0
                                                else MAX_IMAGES_PER_ROOM
                                            )
                                            if has_plus_overlay and len(images) < expected_album_count:
                                                media_img = active_bubble.locator(".photo-item img, .picture-item img, .chat-image img, div.picture img").first
                                                first_img = media_img if media_img.count() > 0 else active_bubble.locator("img").first
                                                if first_img.count() > 0:
                                                    viewer_saved_scroll = None
                                                    try:
                                                        _vs = page.evaluate(f"() => {{ {_FIND_SCROLL_CONTAINER_JS}; const el = _findChatScrollEl(); return el ? el.scrollTop : null; }}")
                                                        if isinstance(_vs, (int, float)):
                                                            viewer_saved_scroll = _vs
                                                    except Exception:
                                                        pass
                                                    try:
                                                        first_img.click(timeout=1000)
                                                        page.wait_for_selector(".photo-viewer, [class*='image-viewer'], .image-show, .image-show__thumb", timeout=1800)
                                                        self._wait_page_ms(page, 300)
                                                        viewer_root = page.locator(".photo-viewer, [class*='image-viewer'], .image-show").first
                                                        if viewer_root.count() == 0:
                                                            viewer_root = page.locator(".image-show__thumb").first
                                                        if viewer_root.count() > 0:
                                                            existing_paths = {img.get("path") for img in images if img.get("path")}
                                                            # Duyệt từng slide bằng ArrowRight, chỉ lấy ảnh chính đang hiển thị (tránh hút thanh thumb của cả nhóm)
                                                            seen_main_srcs = set()
                                                            unchanged_steps = 0
                                                            last_main_src = None
                                                            slide_limit = expected_album_count if plus_count > 0 else MAX_IMAGES_PER_ROOM
                                                            for _slide_idx in range(slide_limit):
                                                                if len(images) >= expected_album_count:
                                                                    break
                                                                cur_main_src = ""
                                                                thumb_urls = set()
                                                                poll_deadline = time.time() + (0.9 if _slide_idx > 0 else 0.3)
                                                                while True:
                                                                    try:
                                                                        vr_info = viewer_root.evaluate("""(vr) => {
                                                                            const imgs = Array.from(vr.querySelectorAll('img'));
                                                                            let best = '';
                                                                            let bestArea = 0;
                                                                            const thumbs = [];
                                                                            for (const im of imgs) {
                                                                                const s = (im.currentSrc || im.getAttribute('src') || '').trim();
                                                                                if (!s || s.startsWith('data:image/svg') || s.includes('R0lGODlhAQAB')) continue;
                                                                                if (im.closest('[class*="thumb"]')) {
                                                                                    thumbs.push(s);
                                                                                    continue;
                                                                                }
                                                                                const w = im.naturalWidth || im.clientWidth || 0;
                                                                                const h = im.naturalHeight || im.clientHeight || 0;
                                                                                if (w * h > bestArea) {
                                                                                    bestArea = w * h;
                                                                                    best = s;
                                                                                }
                                                                            }
                                                                            return { mainSrc: best, thumbUrls: thumbs };
                                                                        }""")
                                                                        if isinstance(vr_info, dict):
                                                                            cur_main_src = vr_info.get("mainSrc") or ""
                                                                            thumb_urls = set(vr_info.get("thumbUrls") or [])
                                                                        elif isinstance(vr_info, str):
                                                                            cur_main_src = vr_info
                                                                    except Exception:
                                                                        cur_main_src = ""
                                                                    if _slide_idx == 0 or (cur_main_src and cur_main_src != last_main_src) or time.time() >= poll_deadline:
                                                                        break
                                                                    self._wait_page_ms(page, 100)

                                                                if cur_main_src:
                                                                    if cur_main_src == last_main_src:
                                                                        unchanged_steps += 1
                                                                        if unchanged_steps >= 2:
                                                                            break
                                                                    else:
                                                                        if cur_main_src in seen_main_srcs and _slide_idx > 0:
                                                                            break
                                                                        seen_main_srcs.add(cur_main_src)
                                                                        unchanged_steps = 0
                                                                        last_main_src = cur_main_src
                                                                s_imgs, s_errs = self._save_message_images(
                                                                    page.request,
                                                                    viewer_root,
                                                                    group_name,
                                                                    text,
                                                                    exclude_urls=thumb_urls if thumb_urls else None,
                                                                )
                                                                if s_errs:
                                                                    image_errors.extend(s_errs)
                                                                if cur_main_src and len(s_imgs) > 1:
                                                                    matched = [
                                                                        vi for vi in s_imgs
                                                                        if (vi.get("url") == cur_main_src or vi.get("source_url") == cur_main_src)
                                                                    ]
                                                                    if matched:
                                                                        s_imgs = matched[:1]
                                                                for vi in s_imgs:
                                                                    if vi.get("path") and vi.get("path") not in existing_paths:
                                                                        images.append(vi)
                                                                        existing_paths.add(vi.get("path"))
                                                                if len(images) >= expected_album_count:
                                                                    break
                                                                try:
                                                                    page.keyboard.press("ArrowRight")
                                                                    self._wait_page_ms(page, 220)
                                                                except Exception:
                                                                    break
                                                    finally:
                                                        try:
                                                            page.keyboard.press("Escape")
                                                            self._wait_page_ms(page, 150)
                                                            close_btn = page.locator("[class*='image-viewer'] [class*='close'], .photo-viewer .close-btn, [title='Đóng']").first
                                                            if close_btn.count() > 0 and close_btn.is_visible():
                                                                close_btn.click(timeout=500)
                                                            if viewer_saved_scroll is not None:
                                                                page.evaluate(
                                                                    f"(st) => {{ {_FIND_SCROLL_CONTAINER_JS}; const el = _findChatScrollEl(); if (el) el.scrollTop = st; }}",
                                                                    viewer_saved_scroll,
                                                                )
                                                        except Exception:
                                                            pass
                                        except Exception:
                                            pass
                                    else:
                                        images, image_errors = [], []
                                    if bubble_saved_scroll is not None:
                                        try:
                                            page.evaluate(
                                                f"""(saved) => {{
                                                    {_FIND_SCROLL_CONTAINER_JS}
                                                    const el = _findChatScrollEl();
                                                    if (!el || !saved) return;
                                                    const bottomGap = (saved.sh || 0) - (saved.st || 0);
                                                    if (bottomGap >= 0 && el.scrollHeight >= bottomGap) {{
                                                        el.scrollTop = el.scrollHeight - bottomGap;
                                                    }} else {{
                                                        el.scrollTop = saved.st || 0;
                                                    }}
                                                }}""",
                                                bubble_saved_scroll,
                                            )
                                        except Exception:
                                            pass
                                    if images or image_errors:
                                        scanned_bubble_keys_with_media.add(bubble_key)
                                        if scan_uid:
                                            scanned_bubble_keys_with_media.add(scan_uid)

                                    if _is_chat_page_transcript(text):
                                        if images or image_errors:
                                            ambiguous_container_messages.append(
                                                {
                                                    "raw_text": text,
                                                    "images": images,
                                                    "image_errors": image_errors,
                                                }
                                            )
                                        continue

                                    if is_text_candidate:
                                        norm_candidate = _normalize_message_text(text)
                                        has_price = bool(
                                            re.search(
                                                r"(?:\b\d+(?:[.,]\d+)?\s*(?:triệu|trieu|tr|m|k)(?:\s*\d{1,2})?\b|\b\d{1,3}(?:[.,]\d{3}){2,}\b|\bgiá\s*[:\-]?\s*\d)",
                                                norm_candidate,
                                            )
                                        )
                                        has_addr = bool(
                                            re.search(
                                                r"\b(?:địa chỉ|dia chi|đ/c|đc|ngõ|ngo|ngách|ngach|phố|pho|đường|duong|quận|quan|huyện|huyen|phường|phuong|số\s*\d|hẻm|hem|tòa|toa|kđg|chung cư|"
                                                r"cầu giấy|đống đa|thanh xuân|hoàng mai|hai bà trưng|ba đình|hoàn kiếm|tây hồ|long biên|nam từ liêm|bắc từ liêm|hà đông|"
                                                r"bình thạnh|gò vấp|tân bình|tân phú|phú nhuận|thủ đức|quận\s*\d+)\b",
                                                norm_candidate,
                                            )
                                            or re.search(r"(?:🏠|🏡|📍|🏢|⛳|🏩|🗺|📌|🚩)\s*[^\n]{4,}", text)
                                        )
                                        has_room = bool(
                                            re.search(
                                                r"\b(?:phòng trọ|phong tro|phòng|phong|studio|\d+n\d+k|\d+k\d+n|\d+pn|gác xép|gac xep|gác lửng|gac lung|ccmn|căn hộ|can ho|duplex|homestay|khép kín|khep kin|kk|p\.?\d+|cho thuê|cho thue|trống|\d+\s*m2)\b",
                                                norm_candidate,
                                            )
                                        )
                                        has_code = bool(
                                            re.search(r"\b(?:mã\s*[:\-]?\s*[a-z0-9]+|hh\s*[:\-]?\s*\d+)\b", norm_candidate)
                                            or any(em in text for em in ("🌹", "🌷", "🌺"))
                                        )
                                        if not (
                                            (has_price and has_addr)
                                            or (has_addr and (has_room or has_code))
                                            or (has_code and (has_price or has_room))
                                            or (has_room and ("thuê" in norm_candidate or "thue" in norm_candidate))
                                            or "tin cho thuê phòng" in norm_candidate
                                        ):
                                            is_text_candidate = False

                                    is_sticker_sep = bool(snap.get("hasSticker")) and not is_text_candidate and not images and not image_errors
                                    is_boundary = (
                                        not is_text_candidate
                                        and not images
                                        and not image_errors
                                        and (
                                            self._is_boundary_non_candidate(text)
                                            or (is_sticker_sep and _is_group_in_set(group_name, {"margot realty - nguồn phòng"}))
                                        )
                                    )
                                    bubble_records.append(
                                        {
                                            "bubble_index": 0,
                                            "bubble_key": bubble_key,
                                            "qid": snap.get("qid") or "",
                                            "scan_uid": scan_uid,
                                            "raw_text": text,
                                            "is_text_candidate": is_text_candidate,
                                            "is_boundary_only": is_boundary,
                                            "is_sticker_separator": is_sticker_sep,
                                            "sender": sender_name,
                                            "sender_uid": sender_uid,
                                            "grouped_with_prev": bool(snap.get("groupedWithPrev")),
                                            "msg_time": b_time,
                                        }
                                    )
                                    if is_boundary or is_sticker_sep:
                                        group_messages.append(
                                            {
                                                "_is_boundary_only": is_boundary,
                                                "_is_sticker_separator": is_sticker_sep,
                                                "raw_text": text,
                                                "sender": sender_name,
                                                "_msg_time": b_time,
                                                "_bubble_index": 0,
                                                "_bubble_key": bubble_key,
                                                "_scan_uid": scan_uid,
                                            }
                                        )
                                        continue
                                    if not is_text_candidate and not images and not image_errors:
                                        if _normalize_message_text(sender_name) not in {"", "thành viên nhóm", "zalo", "người dùng"}:
                                            group_messages.append(
                                                {
                                                    "_is_sender_marker": True,
                                                    "raw_text": text,
                                                    "sender": sender_name,
                                                    "_msg_time": b_time,
                                                    "_bubble_index": 0,
                                                    "_bubble_key": bubble_key,
                                                    "_scan_uid": scan_uid,
                                                }
                                            )
                                        continue

                                    message = {
                                        "group_name": group_name,
                                        "sender": sender_name,
                                        "_sender_uid": sender_uid,
                                        "_grouped_with_prev": bool(snap.get("groupedWithPrev")),
                                        "raw_text": text,
                                        "images": images,
                                        "image_errors": image_errors,
                                        "_is_text_candidate": is_text_candidate,
                                        "_msg_time": b_time,
                                        "_bubble_index": 0,
                                        "_bubble_key": bubble_key,
                                        "_scan_uid": scan_uid,
                                    }
                                    group_messages.append(message)
                                except Exception as b_err:
                                    if current_bubble_key:
                                        seen_bubble_keys.discard(current_bubble_key)
                                    _safe_print(f"[Zalo] Bỏ qua tạm bubble lỗi ở bước cuộn ({b_err})")
                                    continue

                            if step_order_keys_rev:
                                step_order_keys = list(reversed(step_order_keys_rev))
                                if not ordered_bubble_keys:
                                    ordered_bubble_keys = list(step_order_keys)
                                else:
                                    existing_pos = {k: idx for idx, k in enumerate(ordered_bubble_keys)}
                                    new_prefix = []
                                    first_anchor = None
                                    for k in step_order_keys:
                                        if k in existing_pos:
                                            first_anchor = existing_pos[k]
                                            break
                                        new_prefix.append(k)
                                    if new_prefix:
                                        if first_anchor is not None:
                                            ordered_bubble_keys = (
                                                ordered_bubble_keys[:first_anchor]
                                                + new_prefix
                                                + ordered_bubble_keys[first_anchor:]
                                            )
                                        else:
                                            ordered_bubble_keys = new_prefix + ordered_bubble_keys
                                    # Chèn các key mới nằm giữa hoặc sau các anchor đã có
                                    for idx_s, k in enumerate(step_order_keys):
                                        if k not in ordered_bubble_keys:
                                            # Tìm key ngay trước nó đã có trong ordered_bubble_keys
                                            prev_k = next((step_order_keys[j] for j in range(idx_s - 1, -1, -1) if step_order_keys[j] in ordered_bubble_keys), None)
                                            if prev_k is not None:
                                                pos = ordered_bubble_keys.index(prev_k) + 1
                                                ordered_bubble_keys.insert(pos, k)
                                            else:
                                                ordered_bubble_keys.append(k)

                            if reached_since_time:
                                break
                            if _scroll_step >= scroll_attempts:
                                break
                            if group_since_time is None and total_seen_bubbles >= bubble_context_limit:
                                break

                            # Cuộn lên dựa theo khoảng cách từ đáy (bottomOffset) để không bị nhảy cóc khi scrollHeight tăng
                            try:
                                anchor_bottom_offset = None
                                if isinstance(step_anchor_scroll, dict):
                                    sh = step_anchor_scroll.get("scrollHeight", 0)
                                    st = step_anchor_scroll.get("scrollTop", 0)
                                    if sh >= st:
                                        anchor_bottom_offset = sh - st
                                scroll_res = page.evaluate(
                                    f"""/* anchorTop */ (bottomOffset) => {{
                                        {_FIND_SCROLL_CONTAINER_JS}
                                        const el = _findChatScrollEl();
                                        if (!el) return null;
                                        const baseTop = (typeof bottomOffset === 'number' && bottomOffset >= 0 && el.scrollHeight >= bottomOffset)
                                            ? (el.scrollHeight - bottomOffset)
                                            : el.scrollTop;
                                        const step = Math.max(320, Math.floor((el.clientHeight || 800) * 0.45));
                                        const targetTop = Math.max(0, baseTop - step);
                                        el.scrollTop = targetTop;
                                        return {{ before: baseTop, after: el.scrollTop, step }};
                                    }}""",
                                    anchor_bottom_offset,
                                )
                                if isinstance(scroll_res, dict) and scroll_res.get("after") == scroll_res.get("before"):
                                    page.mouse.wheel(0, -350)
                            except Exception:
                                pass
                            self._wait_page_ms(page, 350)
                            # Kiểm tra bất biến gối đầu: nếu cuộn quá xa không còn key trùng với step vừa quét -> lùi lại từng nửa bước (tối đa 4 lần)
                            if step_seen_keys:
                                try:
                                    for _back_try in range(4):
                                        overlap_check = page.evaluate(
                                            """(args) => {
                                                const nodes = Array.from(document.querySelectorAll(args.sel));
                                                const prevSet = new Set(args.keys);
                                                let overlap = false;
                                                for (const el of nodes) {
                                                    const suid = el.getAttribute('data-zalo-scan-uid') || '';
                                                    const qEl = el.querySelector('[data-qid]');
                                                    const qid = el.getAttribute('data-qid') || (qEl ? qEl.getAttribute('data-qid') : '') || '';
                                                    const fEl = el.querySelector('[id^="message-frame_"]');
                                                    const fid = fEl ? (fEl.id || '') : '';
                                                    for (const cand of [el.id, el.getAttribute('data-id'), qid, fid, suid]) {
                                                        if (cand && prevSet.has('id:' + cand)) {
                                                            overlap = true;
                                                            break;
                                                        }
                                                    }
                                                    if (overlap) break;
                                                }
                                                return { count: nodes.length, overlap };
                                            }""",
                                            {"sel": message_selector, "keys": list(step_seen_keys)},
                                        )
                                        if not isinstance(overlap_check, dict) or overlap_check.get("count", 0) == 0 or overlap_check.get("overlap"):
                                            break
                                        page.evaluate(
                                            f"""() => {{
                                                {_FIND_SCROLL_CONTAINER_JS}
                                                const el = _findChatScrollEl();
                                                if (el) {{
                                                    const halfStep = Math.max(160, Math.floor((el.clientHeight || 800) * 0.22));
                                                    el.scrollTop = Math.min(el.scrollHeight, el.scrollTop + halfStep);
                                                }}
                                            }}"""
                                        )
                                        self._wait_page_ms(page, 220)
                                except Exception:
                                    pass
                            prev_step_keys = step_seen_keys
                            try:
                                after_bubbles = message_locator.all()
                                new_count = len(after_bubbles)
                                new_first_txt = after_bubbles[0].inner_text().strip()[:80] if after_bubbles else ""
                                if new_count == prev_bubble_count and new_first_txt == prev_first_txt:
                                    # Chờ Zalo Web tải thêm tin nhắn cũ từ server khi mạng chậm
                                    loaded_more = False
                                    for _ in range(5):
                                        time.sleep(0.35)
                                        retry_bubbles = message_locator.all()
                                        retry_count = len(retry_bubbles)
                                        retry_first = retry_bubbles[0].inner_text().strip()[:80] if retry_bubbles else ""
                                        if retry_count != prev_bubble_count or retry_first != prev_first_txt:
                                            new_count = retry_count
                                            new_first_txt = retry_first
                                            loaded_more = True
                                            break
                                    if not loaded_more:
                                        stagnant_scrolls += 1
                                        if stagnant_scrolls >= 3:
                                            break
                                    else:
                                        stagnant_scrolls = 0
                                else:
                                    stagnant_scrolls = 0
                                prev_bubble_count = new_count
                                prev_first_txt = new_first_txt
                            except Exception:
                                pass

                        # Sắp xếp lại theo đúng thứ tự DOM từ cũ đến mới và ĐỒNG BỘ 1-1 _bubble_index với bubble_records
                        order_rank = {k: idx for idx, k in enumerate(ordered_bubble_keys)}
                        bubble_records.reverse()
                        if order_rank:
                            bubble_records.sort(key=lambda r: order_rank.get(r.get("bubble_key"), 10**9))
                        index_by_key = {}
                        for idx, rec in enumerate(bubble_records):
                            rec["bubble_index"] = idx
                            if rec.get("bubble_key"):
                                index_by_key[rec["bubble_key"]] = idx
                            if rec.get("qid"):
                                index_by_key[rec["qid"]] = idx
                                index_by_key[f"id:{rec['qid']}"] = idx
                            if rec.get("scan_uid"):
                                index_by_key[rec["scan_uid"]] = idx
                        group_messages.reverse()
                        if order_rank:
                            group_messages.sort(key=lambda m: order_rank.get(m.get("_bubble_key"), 10**9))
                        for msg in group_messages:
                            b_key = msg.pop("_bubble_key", None)
                            s_uid = msg.get("_scan_uid")
                            if b_key and b_key in index_by_key:
                                msg["_bubble_index"] = index_by_key[b_key]
                            elif s_uid and s_uid in index_by_key:
                                msg["_bubble_index"] = index_by_key[s_uid]

                        # Nếu tin cuối cùng là bài đăng,
                        # cuộn xuống đáy và duyệt THUẬN CHIỀU từ ngay sau bài đăng cuối để nạp cụm ảnh HD phát sinh sau bài text.
                        from src.zalo_pairing import _get_effective_preceding_groups, _is_sender_compatible, _is_time_compatible
                        is_following_grp = not _is_group_in_set(group_name, _get_effective_preceding_groups())
                        last_candidate_msg = None
                        if is_following_grp and group_messages:
                            for m in reversed(group_messages):
                                if m.get("_is_boundary_only") or m.get("_is_sticker_separator"):
                                    break
                                if m.get("_is_text_candidate"):
                                    last_candidate_msg = m
                                    break
                        if last_candidate_msg is not None:
                            try:
                                page.evaluate(
                                    f"""() => {{
                                        {_FIND_SCROLL_CONTAINER_JS}
                                        const el = _findChatScrollEl();
                                        if (el) {{
                                            el.scrollTop = el.scrollHeight;
                                        }}
                                    }}"""
                                )
                                time.sleep(0.5)
                                latest_bubbles = message_locator.all()
                                window_bubbles = latest_bubbles[-20:]
                                # Chờ ngắn tối đa 1.5s nếu Zalo Web chưa render kịp ảnh ở cuối đoạn chat
                                for _ in range(3):
                                    has_img = False
                                    for b_check in window_bubbles[-5:]:
                                        try:
                                            if b_check.evaluate("(el) => !!el.querySelector('img')"):
                                                has_img = True
                                                break
                                        except Exception:
                                            pass
                                    if has_img:
                                        break
                                    time.sleep(0.5)
                                    latest_bubbles = message_locator.all()
                                    window_bubbles = latest_bubbles[-20:]
                                target_msg = last_candidate_msg
                                target_scan_uid = target_msg.get("_scan_uid") or ""
                                target_norm_text = _normalize_message_text(target_msg.get("raw_text", ""))
                                anchor_pos = None
                                parsed_window = []
                                for w_idx, extra_b in enumerate(window_bubbles):
                                    try:
                                        extra_dom_id, extra_scan_uid, extra_img_src, extra_sender, extra_time_str, extra_is_sticker = extra_b.evaluate(
                                            """(el) => {
                                                if (el.classList && el.classList.contains('message-view')) {
                                                    if (el.querySelector('.chat-item, div[id^="msg_"], div[id^="bb_msg_id_"], .chat-message')) return ['__SKIP__', '', '', '', '', false];
                                                }
                                                const childMsgs = el.querySelectorAll('div[id^="bb_msg_id_"], div[id^="msg_"], .chat-message[data-component="bubble-message"], .chat-message');
                                                if (childMsgs.length > 1) return ['__SKIP__', '', '', '', '', false];
                                                if (el.classList && el.classList.contains('chat-item') && childMsgs.length === 1) return ['__SKIP__', '', '', '', '', false];
                                                const suid = el.getAttribute('data-zalo-scan-uid') || '';
                                                const qEl = el.querySelector('[data-qid]');
                                                const qid = el.getAttribute('data-qid') || (qEl ? qEl.getAttribute('data-qid') : '') || '';
                                                const id = el.id || el.getAttribute('data-id') || qid || suid;
                                                const img = el.querySelector('img');
                                                const src = img ? (img.getAttribute('src') || '') : '';
                                                let sender = '';
                                                const sEl = el.querySelector('.message-sender-name, .sender-name, [class*="sender-name"]');
                                                if (sEl && !sEl.closest('[class*="quote"]')) sender = (sEl.innerText || '').trim();
                                                if (!sender) {
                                                    const grp = el.closest('.chat-group, .message-group');
                                                    const gs = grp ? grp.querySelector('.message-sender-name, .sender-name, [class*="sender-name"]') : null;
                                                    if (gs && !gs.closest('[class*="quote"]')) sender = (gs.innerText || '').trim();
                                                }
                                                let tStr = '';
                                                const tEls = el.querySelectorAll('.card-send-time__sendTime, .msg-time, [class*="sendTime"], [class*="message-time"]');
                                                for (const te of tEls) {
                                                    if (!te.closest('[class*="quote"]')) { tStr = (te.innerText || '').trim(); if (tStr) break; }
                                                }
                                                const isSticker = !!el.querySelector('[class*="sticker"]') && !el.querySelector('.photo-item, .chat-image, .picture-item, div.picture');
                                                return [id, suid, src, sender, tStr, isSticker];
                                            }"""
                                        )
                                    except Exception:
                                        extra_dom_id, extra_scan_uid, extra_img_src, extra_sender, extra_time_str, extra_is_sticker = "", "", "", "", "", False
                                    if extra_dom_id == "__SKIP__":
                                        continue
                                    extra_text = extra_b.inner_text().strip()
                                    if (
                                        (target_scan_uid and extra_scan_uid == target_scan_uid)
                                        or (target_norm_text and _normalize_message_text(extra_text) == target_norm_text)
                                    ):
                                        anchor_pos = len(parsed_window)
                                    parsed_window.append((extra_b, extra_dom_id, extra_scan_uid, extra_img_src, extra_text, extra_sender, extra_time_str, extra_is_sticker))

                                if anchor_pos is not None:
                                    for extra_b, extra_dom_id, extra_scan_uid, extra_img_src, extra_text, extra_sender, extra_time_str, extra_is_sticker in parsed_window[anchor_pos + 1:]:
                                        extra_key = (
                                            f"id:{extra_dom_id}"
                                            if extra_dom_id
                                            else f"h:{hashlib.sha256(f'{extra_text}|{len(extra_text)}|{extra_img_src}'.encode('utf-8')).hexdigest()}"
                                        )
                                        if extra_key in scanned_bubble_keys_with_media or (extra_scan_uid and extra_scan_uid in scanned_bubble_keys_with_media):
                                            continue
                                        if (
                                            extra_is_sticker
                                            or self._is_boundary_non_candidate(extra_text)
                                            or _is_different_listing_boundary(
                                                extra_text, target_msg.get("raw_text", "")
                                            )
                                        ):
                                            break
                                        extra_msg_time = (
                                            self._extract_dom_epoch_time(extra_dom_id)
                                            or parse_zalo_message_time(extra_time_str or extra_text, reference_dt=chat_ref_dt)
                                        )
                                        extra_meta = {
                                            "sender": extra_sender or "Thành viên nhóm",
                                            "_msg_time": extra_msg_time,
                                            "raw_text": extra_text,
                                        }
                                        if not _is_sender_compatible(target_msg, extra_meta) or not _is_time_compatible(target_msg, extra_meta, direction="following"):
                                            break
                                        extra_b.scroll_into_view_if_needed(timeout=1000)
                                        time.sleep(0.15)
                                        extra_imgs, extra_errs = self._save_message_images(
                                            page.request,
                                            extra_b,
                                            group_name,
                                            extra_text,
                                        )
                                        if extra_imgs or extra_errs:
                                            seen_bubble_keys.add(extra_key)
                                            scanned_bubble_keys_with_media.add(extra_key)
                                            if extra_scan_uid:
                                                scanned_bubble_keys_with_media.add(extra_scan_uid)
                                            target_msg["images"] = _dedupe_images(
                                                target_msg.get("images", []) + extra_imgs,
                                                max_images=MAX_IMAGES_PER_ROOM,
                                            )
                                            target_msg["image_errors"].extend(extra_errs)
                            except Exception:
                                pass
                        for msg in group_messages:
                            msg.pop("_scan_uid", None)

                        messages_to_process, unmatched_image_messages = _prepare_group_messages(
                            group_name, group_messages
                        )
                        processed_image_keys = {
                            image.get("path")
                            or image.get("url")
                            or image.get("source_url")
                            for message in messages_to_process
                            for image in message.get("images", [])
                            if isinstance(image, dict)
                        }
                        for container_message in ambiguous_container_messages:
                            for image in container_message.get("images", []):
                                img_key = (
                                    image.get("path")
                                    or image.get("url")
                                    or image.get("source_url")
                                )
                                if img_key and img_key in processed_image_keys:
                                    continue
                                unmatched = _unmatched_image_message(
                                    group_name,
                                    [
                                        {
                                            "raw_text": (
                                                "Ảnh từ vùng chat có nhiều tin - "
                                                "cần xác nhận phòng"
                                            ),
                                            "images": [image],
                                            "image_errors": [],
                                        }
                                    ],
                                )
                                if unmatched:
                                    unmatched_image_messages.append(unmatched)
                            if container_message.get("image_errors"):
                                unmatched_image_messages.append(
                                    {
                                        "group_name": group_name,
                                        "sender": "Thành viên nhóm",
                                        "raw_text": (
                                            "Ảnh từ vùng chat có nhiều tin - "
                                            "không thể tự ghép"
                                        ),
                                        "images": [],
                                        "image_errors": container_message[
                                            "image_errors"
                                        ],
                                        "_unmatched_images": True,
                                    }
                                )
                        detected_urls = {
                            image.get("url")
                            or image.get("source_url")
                            for message in group_messages
                            + ambiguous_container_messages
                            for image in message.get("images", [])
                            if isinstance(image, dict)
                            and (image.get("url") or image.get("source_url"))
                        } | duplicate_img_urls
                        # Chỉ quét ảnh toàn trang nếu có tin bài mới cần ghép ảnh
                        if not existing_hashes or any(m.get("_is_text_candidate") for m in group_messages):
                            # Chỉ quét trong khung chat (tránh quét nhầm sidebar/avatar ngoài nhóm hoặc kẹt vào 1 bubble .message-view đơn lẻ)
                            chat_scope = page.locator(
                                "#chatViewContainer, .chat-message-list, .message-view__scroll, [data-id='div_Messages_Wrapper']"
                            ).first
                            target_scope = chat_scope if chat_scope.count() > 0 and chat_scope.is_visible() else page.locator("body")
                            # Chờ tối đa 0.8s để Zalo render ảnh lazy-load thay vì sleep cố định
                            _scope_deadline = time.time() + 0.8
                            while time.time() < _scope_deadline:
                                try:
                                    _scope_ready = target_scope.evaluate("""(el) => {
                                        const imgs = Array.from(el.querySelectorAll('img'));
                                        if (imgs.length === 0) return true;
                                        return imgs.every(img => {
                                            const src = img.getAttribute('src') || '';
                                            return src !== '' && !src.startsWith('data:image/svg') && !src.includes('R0lGODlhAQAB') && img.complete && img.naturalWidth > 0;
                                        });
                                    }""")
                                    if _scope_ready:
                                        break
                                except Exception:
                                    break
                                time.sleep(0.05)
                            page_images, page_image_errors = self._save_message_images(
                                page.request,
                                target_scope,
                                group_name,
                                "Ảnh chưa ghép được trong nhóm",
                                exclude_urls=detected_urls,
                                include_context=True,
                            )
                        else:
                            page_images, page_image_errors = [], []
                        duplicate_or_boundary_keys = set()
                        for rec in bubble_records:
                            if rec.get("is_duplicate") or rec.get("is_boundary_only"):
                                if rec.get("bubble_key"):
                                    duplicate_or_boundary_keys.add(rec["bubble_key"])
                                if rec.get("scan_uid"):
                                    duplicate_or_boundary_keys.add(rec["scan_uid"])
                        filtered_page_images = []
                        for image in page_images:
                            sb_key = image.get("source_bubble_key")
                            if sb_key and (
                                f"id:{sb_key}" in duplicate_or_boundary_keys
                                or sb_key in duplicate_or_boundary_keys
                                or f"id:{sb_key}" in scanned_bubble_keys_with_media
                                or sb_key in scanned_bubble_keys_with_media
                            ):
                                continue
                            if sb_key and sb_key in index_by_key:
                                image["source_bubble_key"] = sb_key
                            elif sb_key and f"id:{sb_key}" in index_by_key:
                                image["source_bubble_key"] = f"id:{sb_key}"
                            else:
                                # Không khớp với bất kỳ bubble nào đã thu thập -> xóa raw DOM index để tránh gán nhầm phòng
                                image["source_bubble_key"] = ""
                                image.pop("source_bubble_index", None)
                            filtered_page_images.append(image)
                        page_images = _pair_page_images_with_messages(
                            group_name,
                            filtered_page_images,
                            bubble_records,
                            messages_to_process,
                        )
                        page_image_groups = {}
                        for image in page_images:
                            source_text = image.pop("source_text", "").strip()
                            normalized_source = _normalize_message_text(source_text)
                            key = normalized_source or "__generic__"
                            if key not in page_image_groups:
                                page_image_groups[key] = {
                                    "raw_text": source_text
                                    or "Ảnh chưa ghép được trong nhóm",
                                    "images": [],
                                    "image_errors": [],
                                }
                            page_image_groups[key]["images"].append(image)
                        if page_image_errors:
                            if not page_image_groups:
                                page_image_groups["__generic__"] = {
                                    "raw_text": "Ảnh chưa ghép được trong nhóm",
                                    "images": [],
                                    "image_errors": [],
                                }
                            next(iter(page_image_groups.values()))[
                                "image_errors"
                            ].extend(page_image_errors)
                        for page_image_group in page_image_groups.values():
                            page_unmatched = _unmatched_image_message(
                                group_name, [page_image_group]
                            )
                            if page_unmatched:
                                unmatched_image_messages.append(page_unmatched)
                        unmatched_image_messages.extend(
                            _separate_ambiguous_listing_images(
                                group_name, messages_to_process
                            )
                        )
                        for message in unmatched_image_messages:
                            collected_messages.append(message)
                            if on_unmatched_images:
                                on_unmatched_images(message)
                        for message in messages_to_process:
                            message.pop("_bubble_index", None)
                            message.pop("_msg_time", None)
                            message.pop("_sender_uid", None)
                            message.pop("_grouped_with_prev", None)
                            message_key = (group_name, message["raw_text"])
                            if (
                                _retry_only is not None
                                and message_key not in _retry_only
                                and group_name not in (_retry_groups or set())
                            ):
                                continue

                            image_errors = message["image_errors"]
                            collected_messages.append(message)
                            if on_message:
                                try:
                                    should_retry = on_message(message) is False
                                except Exception as e:
                                    should_retry = True
                                    message["processing_error"] = str(e)
                                    _safe_print(
                                        f"[Zalo] Message processing failed: {e}"
                                    )
                                is_candidate = message.get("_is_text_candidate", False)
                                if _retry_only is None and is_candidate and (image_errors or should_retry):
                                    retry_keys.add(message_key)
                                
                        # Cập nhật thời gian quét cuối cùng cho nhóm hiện tại
                        # Chỉ cập nhật khi có timestamp thực tế từ tin nhắn, tránh đẩy mốc lên now() nếu vòng quét bị sót.
                        try:
                            parsed_times = [
                                m.get("_msg_time") or parse_zalo_message_time(m.get("raw_text", ""), reference_dt=chat_ref_dt)
                                for m in group_messages
                                if not m.get("_is_cutoff_skip")
                            ]
                            new_ts = max((t for t in parsed_times if t is not None), default=None)
                            if new_ts is not None:
                                set_last_scan_time(group_name=group_name, scan_time=new_ts)
                                _safe_print(f"[Zalo] Đã lưu mốc thời gian quét nhóm {group_name}: {new_ts.strftime('%Y-%m-%d %H:%M:%S')}")
                        except Exception as te:
                            _safe_print(f"[Zalo] Không thể lưu scan_tracking cho nhóm {group_name}: {te}")
                    except Exception as ge:
                        if isinstance(ge, MessageHandlerError):
                            raise
                        _safe_print(f"[Zalo] Error while scanning group: {ge}")
                        if _retry_only is None:
                            retry_groups.add(group_name)
                        elif group_name in (_retry_groups or set()):
                            collected_messages.append({
                                "group_name": group_name,
                                "sender": "Zalo",
                                "raw_text": "",
                                "images": [],
                                "image_errors": [],
                                "processing_error": f"Không thể quét lại nhóm: {ge}",
                            })
                        continue
            finally:
                browser.close()

        if retry_keys or retry_groups:
            retry_target_groups = [
                g for g in target_groups
                if g.strip() in (retry_groups | {k[0] for k in retry_keys})
            ] or target_groups
            _safe_print(
                f"[Zalo] Scan complete. Retrying {len(retry_keys)} failed "
                f"message(s) and {len(retry_groups)} group(s)..."
            )
            try:
                retried_messages = self.scan_group_messages(
                    retry_target_groups,
                    max_messages_per_group=max_messages_per_group,
                    on_message=on_message,
                    on_unmatched_images=on_unmatched_images,
                    skip_existing=skip_existing,
                    since_timestamp=since_timestamp,
                    _retry_only=retry_keys,
                    _retry_groups=retry_groups,
                )
                retried_by_key = {
                    (message["group_name"], message["raw_text"]): message
                    for message in retried_messages
                }
                original_keys = {
                    (message["group_name"], message["raw_text"])
                    for message in collected_messages
                }
                collected_messages = [
                    retried_by_key.get(
                        (message["group_name"], message["raw_text"]),
                        message,
                    )
                    for message in collected_messages
                ]
                collected_messages.extend(
                    message
                    for message in retried_messages
                    if (message["group_name"], message["raw_text"]) not in original_keys
                )
            except Exception as error:
                for message in collected_messages:
                    if (message["group_name"], message["raw_text"]) in retry_keys:
                        message["retry_error"] = str(error)
                for group_name in retry_groups:
                    collected_messages.append({
                        "group_name": group_name,
                        "sender": "Zalo",
                        "raw_text": "",
                        "images": [],
                        "image_errors": [],
                        "retry_error": str(error),
                    })

        return collected_messages
