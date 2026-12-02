import base64
import hashlib
import re
import time
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Dict, Any, Callable, Optional

from src.local_processor import (
    is_ignorable_message,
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


class ZaloCollector:
    def __init__(self, headless: bool = False):
        self.headless = headless
        SESSION_DIR.mkdir(parents=True, exist_ok=True)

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
                for _ in range(25):
                    time.sleep(1.5)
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

                # Chụp ảnh trạng thái để kiểm tra nếu cần
                try:
                    page.screenshot(path=str(SESSION_DIR.parent / "zalo_debug.png"))
                except Exception:
                    pass

                if not is_ready:
                    browser.close()
                    raise RuntimeError("Chưa nhận diện phiên đăng nhập Zalo. Hãy nhấn lại nút '1. Mở Zalo Web Quét Mã QR' trước!")

                time.sleep(2)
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
                        get_last_scan_time(group_name)
                        if (skip_existing and _retry_only is None and _retry_groups is None)
                        else None
                    )
                    if group_since_time is not None and group_since_time.tzinfo is None:
                        group_since_time = group_since_time.replace(tzinfo=VIETNAM_TIMEZONE)
                    
                    try:
                        # 1. Ưu tiên click trực tiếp nhóm ở sidebar nếu đang ở top danh sách chat
                        clicked_direct = False
                        try:
                            _click_exact_group(page, group_name)
                            clicked_direct = True
                            page.wait_for_timeout(800)
                        except Exception:
                            clicked_direct = False

                        if not clicked_direct:
                            if search_input and search_input.is_visible():
                                search_input.click()
                                page.wait_for_timeout(200)
                                search_input.fill("")
                                search_input.fill(group_name)
                                page.wait_for_timeout(1000)

                                # Chỉ mở kết quả trùng tên chính xác, tránh nhóm có tên gần giống.
                                _click_exact_group(page, group_name)
                                page.wait_for_timeout(1200)
                            else:
                                _click_exact_group(page, group_name)
                                page.wait_for_timeout(1200)
                        
                        message_locator = page.locator(
                            ".message-view, .chat-item, .card--text, "
                            "div[id^='msg_'], .content-bubble, .chat-message"
                        )
                        # One listing can span separate text, sticker, and photo bubbles.
                        bubble_context_limit = max(
                            1, max_messages_per_group * 3
                        )
                        # Khi có mốc quét trước (group_since_time), cho phép cuộn sâu hơn (tối đa 40 lần)
                        # để đảm bảo chạm tới đúng mốc thời gian cũ thay vì dừng non ở 10-12 lần.
                        scroll_attempts = (
                            40
                            if group_since_time is not None
                            else min(12, max(3, (bubble_context_limit + 9) // 10))
                        )
                        # Kiểm tra nhanh: nếu nhóm đã có mốc quét trước (group_since_time) và không có
                        # bất kỳ tin nhắn nào mới hơn mốc đó ở đáy khung chat thì chuyển sang nhóm khác luôn.
                        if group_since_time:
                            try:
                                chat_ref_dt = None
                                try:
                                    date_els = page.locator(".chat-date, .message-date, [class*='date-divider'], [class*='chat-date']").all()
                                    for d_el in reversed(date_els[-5:]):
                                        d_txt = (d_el.inner_text() or "").strip()
                                        if not d_txt:
                                            continue
                                        m_d = re.search(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b", d_txt)
                                        if m_d:
                                            dd, mm, yy = int(m_d.group(1)), int(m_d.group(2)), int(m_d.group(3) or datetime.now(VIETNAM_TIMEZONE).year)
                                            if yy < 100:
                                                yy += 2000
                                            chat_ref_dt = datetime.now(VIETNAM_TIMEZONE).replace(year=yy, month=mm, day=dd, hour=23, minute=59, second=59, microsecond=0)
                                            break
                                        if re.search(r"h[ôo]m\s+qua", d_txt, re.IGNORECASE):
                                            chat_ref_dt = (datetime.now(VIETNAM_TIMEZONE) - timedelta(days=1)).replace(hour=23, minute=59, second=59, microsecond=0)
                                            break
                                        if re.search(r"h[ôo]m\s+nay", d_txt, re.IGNORECASE):
                                            chat_ref_dt = datetime.now(VIETNAM_TIMEZONE)
                                            break
                                except Exception:
                                    chat_ref_dt = None

                                initial_bubbles = message_locator.all()
                                has_newer_message = False
                                checked_timed = 0
                                for b in reversed(initial_bubbles[-8:]):
                                    b_txt = b.inner_text().strip()
                                    b_time = parse_zalo_message_time(b_txt, reference_dt=chat_ref_dt)
                                    if b_time is not None:
                                        checked_timed += 1
                                        if b_time >= group_since_time - timedelta(minutes=1):
                                            has_newer_message = True
                                            break
                                if not has_newer_message and checked_timed >= 1 and len(initial_bubbles) > 0:
                                    _safe_print(
                                        f"[Zalo] Nhóm '{group_name}': Không có tin nhắn nào phát sinh sau {group_since_time.strftime('%H:%M %d/%m')}, chuyển sang nhóm khác."
                                    )
                                    continue
                            except Exception:
                                pass
                        elif existing_hashes:
                            try:
                                initial_bubbles = message_locator.all()
                                consecutive_existing = 0
                                for b in reversed(initial_bubbles[-8:]):
                                    b_txt = b.inner_text().strip()
                                    if len(b_txt) >= 15 and not is_ignorable_message(b_txt) and not _is_image_attachment_metadata(b_txt):
                                        if compute_hash(b_txt, group_name) in existing_hashes:
                                            consecutive_existing += 1
                                            if consecutive_existing >= 3:
                                                _safe_print(f"[Zalo] Nhóm '{group_name}': 3 tin mới nhất liên tiếp đã được quét ở lần trước, dừng cuộn.")
                                                scroll_attempts = 0
                                                break
                                        else:
                                            break
                            except Exception:
                                pass

                        # Đảm bảo khung chat ở vị trí đáy trước khi bắt đầu thu thập cuốn chiếu từ dưới lên
                        try:
                            page.evaluate(
                                """() => {
                                    const el = document.querySelector(
                                        '#chatViewContainer, .chat-message-list, .message-view__scroll, [data-id="div_Messages_Wrapper"], .message-view'
                                    );
                                    if (el) {
                                        el.scrollTop = el.scrollHeight;
                                    }
                                }"""
                            )
                            time.sleep(0.3)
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

                        is_preceding_grp = _is_group_in_set(
                            group_name, PRECEDING_IMAGE_GROUPS
                        )
                        stagnant_scrolls = 0
                        prev_bubble_count = -1
                        prev_first_txt = None
                        group_messages = []
                        ambiguous_container_messages = []
                        bubble_records = []
                        seen_bubble_keys = set()
                        total_seen_bubbles = 0

                        reached_since_time = False
                        # Thu thập cuốn chiếu từ đáy lên trên để tránh virtualized list gỡ tin đáy khỏi DOM
                        for _scroll_step in range(scroll_attempts + 1):
                            curr_bubbles = message_locator.all()
                            for bubble in reversed(curr_bubbles):
                                if group_since_time is None and total_seen_bubbles >= bubble_context_limit:
                                    break
                                try:
                                    pre_text = bubble.inner_text().strip()
                                    if group_since_time is not None:
                                        b_time = parse_zalo_message_time(pre_text, reference_dt=chat_ref_dt)
                                        if b_time is not None and b_time < group_since_time - timedelta(minutes=1):
                                            reached_since_time = True
                                            break
                                    dom_id = ""
                                    first_img_src = ""
                                    try:
                                        dom_id, first_img_src = bubble.evaluate(
                                            """(el) => {
                                                const id = el.id || el.getAttribute('data-id') || '';
                                                const img = el.querySelector('img');
                                                const src = img ? (img.getAttribute('src') || '') : '';
                                                return [id, src];
                                            }"""
                                        )
                                    except Exception:
                                        pass

                                    bubble_key = (
                                        f"id:{dom_id}"
                                        if dom_id
                                        else f"txt:{pre_text[:120]}|{len(pre_text)}|{first_img_src[:80]}"
                                    )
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

                                    # Kiểm tra nhanh text hiện có trước khi cuộn/mở rộng để bỏ qua ngay tin đã quét
                                    pre_is_text_candidate = (
                                        len(pre_text) >= 15
                                        and not is_ignorable_message(pre_text)
                                        and not _is_image_attachment_metadata(pre_text)
                                    )
                                    if (
                                        pre_is_text_candidate
                                        and existing_hashes
                                        and compute_hash(pre_text, group_name) in existing_hashes
                                    ):
                                        continue

                                    bubble.scroll_into_view_if_needed(timeout=1500)
                                    time.sleep(0.05)

                                    has_expanded = False
                                    try:
                                        for _expand_label in ("Xem thêm", "See more"):
                                            _expand_btn = bubble.locator(
                                                f"text={_expand_label}"
                                            ).first
                                            if (
                                                _expand_btn.count() > 0
                                                and _expand_btn.is_visible(timeout=200)
                                            ):
                                                _expand_btn.click(timeout=1000)
                                                has_expanded = True
                                                time.sleep(0.6)
                                                break
                                    except Exception:
                                        pass

                                    text = bubble.inner_text(timeout=3000).strip() if has_expanded else pre_text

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

                                    if is_duplicate_hash:
                                        bubble_records.append(
                                            {
                                                "bubble_index": b_idx,
                                                "raw_text": text,
                                                "is_text_candidate": True,
                                            }
                                        )
                                        group_messages.append(
                                            {
                                                "_is_boundary_only": True,
                                                "raw_text": text,
                                                "_bubble_index": b_idx,
                                            }
                                        )
                                        continue

                                    try:
                                        img_candidates = bubble.locator("img, [style*='background-image'], [data-src], .photo-item, .chat-image")
                                        candidate_count = img_candidates.count()
                                        if candidate_count > 2:
                                            try:
                                                bubble.evaluate("""async (b) => {
                                                    const items = b.querySelectorAll('img, [style*="background-image"], [data-src], .photo-item, .chat-image, div.picture');
                                                    for (const el of items) {
                                                        try {
                                                            el.scrollIntoView({ behavior: 'instant', block: 'center', inline: 'center' });
                                                        } catch (e) {}
                                                    }
                                                }""")
                                            except Exception:
                                                pass
                                            _poll_deadline = time.time() + 2.5
                                            while time.time() < _poll_deadline:
                                                try:
                                                    _all_ready = bubble.evaluate("""(b) => {
                                                        const imgs = Array.from(b.querySelectorAll('img'));
                                                        if (imgs.length === 0) return true;
                                                        return imgs.every(img => {
                                                            const src = img.getAttribute('src') || '';
                                                            return src !== '' && img.complete && img.naturalWidth > 0;
                                                        });
                                                    }""")
                                                    if _all_ready:
                                                        break
                                                except Exception:
                                                    break
                                                time.sleep(0.12)
                                        elif candidate_count > 0:
                                            bubble.wait_for_selector(
                                                "img[src]:not([src='']), [style*='background-image'], [data-src]",
                                                timeout=2000,
                                                state="attached",
                                            )
                                        elif has_expanded:
                                            time.sleep(0.5)
                                    except Exception:
                                        time.sleep(0.1)

                                    images, image_errors = self._save_message_images(
                                        page.request,
                                        bubble,
                                        group_name,
                                        text,
                                    )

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
                                        has_price = bool(re.search(r"\b(?:\d+(?:[.,]\d+)?\s*(?:triệu|trieu|tr|k)|giá\s*[:\-]?\s*\d)\b", norm_candidate))
                                        has_addr = bool(re.search(r"\b(?:địa chỉ|dia chi|ngõ|ngo|ngách|ngach|phố|pho|đường|duong|quận|quan|huyện|huyen|số\s*\d|hẻm|hem|tòa|toa)\b", norm_candidate))
                                        has_room = bool(re.search(r"\b(?:phòng trọ|phong tro|phòng|phong|studio|1n1k|2n1k|1pn|2pn|gác xép|gac xep|ccmn|căn hộ|can ho|duplex|p\d+|cho thuê|cho thue)\b", norm_candidate))
                                        has_code = bool(re.search(r"\b(?:mã\s*[:\-]?\s*[a-z0-9]+|hh\s*[:\-]?\s*\d+|🌹)\b", norm_candidate))
                                        if not (
                                            (has_price and has_addr)
                                            or (has_addr and (has_room or has_code))
                                            or (has_code and (has_price or has_room))
                                            or (has_room and ("thuê" in norm_candidate or "thue" in norm_candidate))
                                            or "tin cho thuê phòng" in norm_candidate
                                        ):
                                            is_text_candidate = False

                                    bubble_records.append(
                                        {
                                            "bubble_index": 0,
                                            "raw_text": text,
                                            "is_text_candidate": is_text_candidate,
                                        }
                                    )
                                    if not is_text_candidate and not images and not image_errors:
                                        continue

                                    message = {
                                        "group_name": group_name,
                                        "sender": "Thành viên nhóm",
                                        "raw_text": text,
                                        "images": images,
                                        "image_errors": image_errors,
                                        "_is_text_candidate": is_text_candidate,
                                        "_bubble_index": 0,
                                    }
                                    group_messages.append(message)
                                except Exception:
                                    continue

                            if reached_since_time:
                                break
                            if _scroll_step >= scroll_attempts:
                                break
                            if group_since_time is None and total_seen_bubbles >= bubble_context_limit:
                                break
                            if group_since_time and curr_bubbles:
                                oldest_time = None
                                for b in curr_bubbles[:5]:
                                    try:
                                        oldest_time = parse_zalo_message_time(
                                            b.inner_text(timeout=1500).strip(),
                                            reference_dt=chat_ref_dt,
                                        )
                                        if oldest_time is not None:
                                            break
                                    except Exception:
                                        pass
                                if oldest_time and oldest_time < group_since_time - timedelta(minutes=1):
                                    break

                            # Cuộn lên vừa phải (800px) để vùng DOM cũ và mới gối đầu nhau, tránh lọt khe
                            try:
                                page.evaluate(
                                    """() => {
                                        const el = document.querySelector(
                                            '#chatViewContainer, .chat-message-list, .message-view__scroll, [data-id="div_Messages_Wrapper"], .message-view'
                                        );
                                        if (el) {
                                            el.scrollTop -= 800;
                                        }
                                    }"""
                                )
                                page.mouse.wheel(0, -800)
                            except Exception:
                                pass
                            time.sleep(0.6)
                            try:
                                after_bubbles = message_locator.all()
                                new_count = len(after_bubbles)
                                new_first_txt = after_bubbles[0].inner_text().strip()[:80] if after_bubbles else ""
                                if new_count == prev_bubble_count and new_first_txt == prev_first_txt:
                                    stagnant_scrolls += 1
                                    if stagnant_scrolls >= 3:
                                        break
                                else:
                                    stagnant_scrolls = 0
                                prev_bubble_count = new_count
                                prev_first_txt = new_first_txt
                            except Exception:
                                pass

                        # Đảo lại thứ tự từ cũ đến mới để logic ghép ảnh hoạt động chính xác
                        bubble_records.reverse()
                        for idx, rec in enumerate(bubble_records):
                            rec["bubble_index"] = idx
                        group_messages.reverse()
                        for idx, msg in enumerate(group_messages):
                            msg["_bubble_index"] = idx
                        selected_bubbles = bubble_records

                        # Nếu tin cuối cùng là bài đăng,
                        # cuộn xuống đáy và chờ để Zalo Web nạp cụm ảnh HD / ảnh gửi ngay sau bài text.
                        is_following_grp = not _is_group_in_set(group_name, PRECEDING_IMAGE_GROUPS)
                        if (
                            is_following_grp
                            and group_messages
                            and group_messages[-1].get("_is_text_candidate")
                        ):
                            try:
                                page.evaluate(
                                    """() => {
                                        const el = document.querySelector(
                                            '#chatViewContainer, .chat-message-list, .message-view__scroll, [data-id="div_Messages_Wrapper"], .message-view'
                                        );
                                        if (el) {
                                            el.scrollTop = el.scrollHeight;
                                        }
                                    }"""
                                )
                                time.sleep(1.2)
                                latest_bubbles = message_locator.all()
                                if len(latest_bubbles) > len(selected_bubbles):
                                    extra_bubbles = latest_bubbles[len(selected_bubbles):]
                                    for extra_b in extra_bubbles:
                                        extra_b.scroll_into_view_if_needed(timeout=1000)
                                        time.sleep(0.3)
                                        extra_text = extra_b.inner_text().strip()
                                        if _is_different_listing_boundary(
                                            extra_text, group_messages[-1].get("raw_text", "")
                                        ):
                                            break
                                        extra_imgs, extra_errs = self._save_message_images(
                                            page.request,
                                            extra_b,
                                            group_name,
                                            extra_text,
                                        )
                                        if extra_imgs or extra_errs:
                                            group_messages[-1]["images"] = _dedupe_images(
                                                group_messages[-1].get("images", []) + extra_imgs,
                                                max_images=MAX_IMAGES_PER_ROOM,
                                            )
                                            group_messages[-1]["image_errors"].extend(extra_errs)
                            except Exception:
                                pass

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
                        }
                        # Chỉ quét ảnh toàn trang nếu có tin bài mới cần ghép ảnh
                        if not existing_hashes or any(m.get("_is_text_candidate") for m in group_messages):
                            # Chỉ quét trong khung chat (tránh quét nhầm sidebar/avatar ngoài nhóm)
                            chat_scope = page.locator(
                                "#chatViewContainer, .chat-message-list, [data-id='div_Messages_Wrapper'], .message-view"
                            ).first
                            target_scope = chat_scope if chat_scope.count() > 0 and chat_scope.is_visible() else page.locator("body")
                            # Chờ tối đa 1.5s để Zalo render ảnh lazy-load thay vì sleep cố định
                            _scope_deadline = time.time() + 1.5
                            while time.time() < _scope_deadline:
                                try:
                                    _scope_ready = target_scope.evaluate("""(el) => {
                                        const imgs = Array.from(el.querySelectorAll('img'));
                                        if (imgs.length === 0) return true;
                                        return imgs.every(img => {
                                            const src = img.getAttribute('src') || '';
                                            return src === '' || (img.complete && img.naturalWidth > 0);
                                        });
                                    }""")
                                    if _scope_ready:
                                        break
                                except Exception:
                                    break
                                time.sleep(0.15)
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
                        for image in page_images:
                            source_bubble_index = image.get(
                                "source_bubble_index"
                            )
                            if isinstance(source_bubble_index, int):
                                image["source_bubble_index"] = source_bubble_index
                        page_images = _pair_page_images_with_messages(
                            group_name,
                            page_images,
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
                            new_ts = max(
                                (parse_zalo_message_time(m.get("raw_text", "")) for m in group_messages if parse_zalo_message_time(m.get("raw_text", ""))),
                                default=None,
                            )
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
            _safe_print(
                f"[Zalo] Scan complete. Retrying {len(retry_keys)} failed "
                f"message(s) and {len(retry_groups)} group(s)..."
            )
            try:
                retried_messages = self.scan_group_messages(
                    target_groups,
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
