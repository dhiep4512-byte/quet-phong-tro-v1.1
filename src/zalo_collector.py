import base64
import hashlib
import re
import time
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Dict, Any, Callable, Optional

from config import load_config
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
    get_existing_cli_msg_ids,
    get_existing_message_hashes,
    get_existing_room_image_hashes,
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
    _image_visual_signature,
    _unmatched_image_message,
    _normalize_message_text,
    _is_different_listing_boundary,
    _attach_preceding_images,
    _attach_following_images,
    _image_content_hash,
    _is_group_in_set,
    _prepare_group_messages,
    _has_multiple_listing_addresses,
    _separate_ambiguous_listing_images,
    _pair_page_images_with_messages,
    strip_zalo_ui_noise,
    MessageHandlerError,
)


LOG_DIR = Path(__file__).resolve().parent.parent / "logs"


def _log_scan_trace(message: str, reset: bool = False) -> None:
    """Ghi nhật ký chẩn đoán từng bước cuộn và phân loại bubble ra logs/scan_trace.log."""
    try:
        log_dir = LOG_DIR
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / "scan_trace.log"
        if reset and log_path.is_file() and log_path.stat().st_size > 2 * 1024 * 1024:
            log_path.write_text("", encoding="utf-8")
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(f"[{ts}] {message}\n")
    except Exception:
        pass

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
    let bestMsg = null;
    let bestMsgGap = 0;
    let best = null;
    let bestGap = 0;
    for (const c of candidates) {
        if (!c || typeof c.scrollHeight !== 'number' || typeof c.clientHeight !== 'number') continue;
        const gap = c.scrollHeight - c.clientHeight;
        if (gap <= 10) continue;
        const style = getComputedStyle(c);
        const oy = (style && style.overflowY) || '';
        if (oy === 'auto' || oy === 'scroll' || oy === 'overlay') {
            const hasMsgs = !!c.querySelector('div[id^="bb_msg_id_"], div[id^="msg_"], .chat-item, .chat-message');
            if (hasMsgs && (!bestMsg || gap > bestMsgGap)) {
                bestMsg = c;
                bestMsgGap = gap;
            }
            if (!best || gap > bestGap) {
                best = c;
                bestGap = gap;
            }
        }
    }
    return bestMsg || best || baseNodes[0] || null;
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
        """Nhận diện nhãn trục/phòng ngắn xen giữa bài đăng và chùm ảnh (ví dụ: 'Trục 01 - 3tr9', '― 5tr5: P102 👇', '184 Hoa Bằng - P 101: ...')."""
        clean = strip_zalo_ui_noise(text, multiline=False)
        if not clean or len(clean) > 95:
            return False
        norm = clean.casefold()
        if (
            re.search(
                r"\b(?:hết|het|full(?!\s*(?:đồ|do|nội\s*thất|noi\s*that|nt\b|options?))|bảng giá|bang gia|địa chỉ|dia chi|đ/c)\b",
                norm,
            )
            or re.search(r"\bmã\s*[:\-]?\s*[a-z0-9]", norm)
            or any(em in text for em in ("🌷", "🌹", "🌺"))
        ):
            return False
        if re.fullmatch(r"\d{3,4}[a-z]?(?:\s*[-–:]\s*\d+(?:[.,]\d+)?\s*(?:tr|triệu|trieu|k))?", norm):
            return True
        if re.match(
            r"^(?:trục|truc|p\.?\s*\d+|phòng\s*\d+|phong\s*\d+|căn\s*\d+|can\s*\d+|tầng\s*\d+|tang\s*\d+|mẫu\s*\d+|mau\s*\d+|video|clip|ảnh|hình|em\s+gửi\s+ảnh|gửi\s+(?:thêm\s+)?(?:ảnh|hình)|chi\s+tiết\s+(?:ảnh|hình))\b",
            norm,
        ):
            return True
        # Nhãn phòng con có tiền tố giá hoặc địa chỉ lặp lại trước P101/P 202/Trục 01
        # (vd: '― 5tr5: P102 (1 khách 1 ngủ, 35m2, tầng 1) 👇', '184 Hoa Bằng - P 101: - 3tr3 -> 3tr2')
        if re.search(
            r"(?:^|[\s:\-–―])\s*(?:trục|truc|p\.?\s*\d{2,4}|phòng\s*\d{2,4}|phong\s*\d{2,4}|căn\s*\d{2,4}|can\s*\d{2,4})\b",
            norm,
        ):
            return True
        if len(norm) <= 85:
            has_addr_or_code = bool(
                re.search(
                    r"\b(?:địa chỉ|dia chi|đ/c|đc|ngõ|ngo|ngách|ngach|phố|pho|đường|duong|quận|quan|huyện|huyen|phường|phuong|số\s*\d|hẻm|hem)\b"
                    r"|\b(?:mã|ma)\s*[:\-]?\s*[a-z0-9]",
                    norm,
                )
            )
            if not has_addr_or_code and re.search(
                r"\b\d+(?:[.,]\d+)?\s*m2\b"
                r"|\b\d+(?:[.,]\d+)?\s*(?:tr|triệu|trieu|k)\b"
                r"|\b(?:loại|loai|hạng|hang|kiểu|kieu|dạng|dang)\s*\d+\b"
                r"|\b(?:studio|1n1k|2n1k|gác xép|gac xep|duplex)\b",
                norm,
            ):
                return True
        return False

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
    def _is_room_listing_candidate(text: str) -> bool:
        """Kiểm tra tin nhắn văn bản có thực sự chứa tín hiệu bài đăng phòng trọ hay không."""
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
            or re.search(
                r"(?:^|[\s👉🏠🏡📍🏢])(?:\d+[a-z]?(?:/\d+[a-z]?){2,4}\s+[a-z]{2,}|\d+[a-z]?/\d+[a-z]?\s+(?!trống|trong|vào|vao|ở|o\b|hđ|hd|tháng|thang|t\d)[a-z]{2,})",
                norm_candidate,
            )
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
        has_utility = bool(
            re.search(
                r"\b(?:điện|dien|nước|nuoc|dịch vụ|dich vu|dv|internet|wifi|máy giặt|may giat|xe)\s*[:\-]?\s*\d+(?:[.,]\d+)?\s*(?:k\d*|tr|đ|d)\b",
                norm_candidate,
            )
        )
        return bool(
            (has_price and has_addr)
            or (has_addr and (has_room or has_code))
            or (has_code and (has_price or has_room))
            or (has_price and has_room and has_utility)
            or (has_room and ("thuê" in norm_candidate or "thue" in norm_candidate))
            or "tin cho thuê phòng" in norm_candidate
        )

    @staticmethod
    def _read_indexeddb_group_metadata(
        page,
        group_id_token: str,
        since_ms: Optional[int] = None,
        resume_keys: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Đọc thụ động metadata tin nhắn (sendDttm, fromUid, originMsgType, msgId) từ IndexedDB zdb_* của Zalo Web."""
        if not group_id_token or not callable(getattr(page, "evaluate", None)):
            return {}
        try:
            res = page.evaluate(
                r"""async (args) => {
                    const targetGroup = (args && args.groupToken) ? String(args.groupToken) : '';
                    const sinceMs = (args && typeof args.sinceMs === 'number') ? args.sinceMs : 0;
                    const resumeKeys = (args && args.resumeKeys && typeof args.resumeKeys === 'object') ? args.resumeKeys : {};
                    if (!targetGroup || typeof indexedDB === 'undefined' || typeof indexedDB.databases !== 'function') {
                        return {};
                    }
                    const deadline = Date.now() + 4500;
                    const dbs = await indexedDB.databases();
                    const zdbInfos = (dbs || []).filter(d => d && d.name && d.name.startsWith('zdb_'));
                    const byTsUid = {};
                    const byMsgId = {};
                    const byTs = {};
                    const msgTimestamps = [];
                    const lastCursorKeys = {};
                    let newestTs = 0;
                    let oldestTs = 0;
                    let count = 0;
                    for (const dbInfo of zdbInfos) {
                        if (Date.now() >= deadline || count >= 1500) break;
                        const db = await new Promise((resolve) => {
                            try {
                                const req = indexedDB.open(dbInfo.name);
                                req.onsuccess = () => resolve(req.result);
                                req.onerror = () => resolve(null);
                                req.onblocked = () => resolve(null);
                            } catch (e) { resolve(null); }
                        });
                        if (!db) continue;
                        try {
                            const storeNames = Array.from(db.objectStoreNames || []);
                            const candidateStores = storeNames.filter(n => /msg|chat/i.test(n));
                            const storesToCheck = candidateStores.length > 0 ? candidateStores : storeNames;
                            for (const sName of storesToCheck) {
                                if (Date.now() >= deadline || count >= 1500) break;
                                try {
                                    const tx = db.transaction(sName, 'readonly');
                                    const store = tx.objectStore(sName);
                                    const idxNames = Array.from(store.indexNames || []);
                                    const groupIdxName = idxNames.find(n => /^(?:toUid|idTo|threadId)$/i.test(n));
                                    const storeKeyId = dbInfo.name + '::' + sName;
                                    const prevResumeKey = resumeKeys[storeKeyId];
                                    await new Promise((resolve) => {
                                        let scanned = 0;
                                        let req;
                                        if (groupIdxName && !prevResumeKey) {
                                            try {
                                                req = store.index(groupIdxName).openCursor(IDBKeyRange.only(targetGroup), 'prev');
                                            } catch (e) {
                                                req = store.openCursor(null, 'prev');
                                            }
                                        } else {
                                            let range = null;
                                            if (prevResumeKey !== undefined && prevResumeKey !== null) {
                                                try { range = IDBKeyRange.upperBound(prevResumeKey, true); } catch (e) { range = null; }
                                            }
                                            req = store.openCursor(range, 'prev');
                                        }
                                        req.onsuccess = (ev) => {
                                            const cursor = ev.target.result;
                                            if (!cursor || count >= 1500 || scanned >= 8000 || Date.now() >= deadline) {
                                                resolve();
                                                return;
                                            }
                                            scanned++;
                                            if (!groupIdxName) {
                                                lastCursorKeys[storeKeyId] = cursor.primaryKey;
                                            }
                                            const val = cursor.value;
                                            if (val && typeof val === 'object') {
                                                const toUid = String(val.toUid || val.idTo || val.threadId || '');
                                                if (toUid === targetGroup || (toUid && targetGroup.endsWith(toUid))) {
                                                    const rawTs = Number(val.sendDttm || val.serverTime || val.ts || 0);
                                                    const fromUid = String(val.fromUid || val.uidFrom || '').trim();
                                                    const msgId = String(val.msgId || val.globalMsgId || '').trim();
                                                    const cliMsgId = String(val.cliMsgId || '').trim();
                                                    const originMsgType = String(val.originMsgType || val.msgType || '').trim();
                                                    if (rawTs > 1577836800000) {
                                                        if (rawTs > newestTs) newestTs = rawTs;
                                                        if (!oldestTs || rawTs < oldestTs) oldestTs = rawTs;
                                                        const meta = { sendDttm: rawTs, fromUid, msgId, cliMsgId, originMsgType };
                                                        if (fromUid) {
                                                            byTsUid[rawTs + '_' + fromUid] = meta;
                                                            if (cliMsgId) byTsUid[cliMsgId + '_' + fromUid] = meta;
                                                        }
                                                        byTs[String(rawTs)] = meta;
                                                        if (cliMsgId) byTs[cliMsgId] = meta;
                                                        msgTimestamps.push(rawTs);
                                                        if (msgId) byMsgId[msgId] = meta;
                                                        count++;
                                                        if (sinceMs > 0 && rawTs < sinceMs - 1800000 && count >= 30) {
                                                            resolve();
                                                            return;
                                                        }
                                                    }
                                                }
                                            }
                                            cursor.continue();
                                        };
                                        req.onerror = () => resolve();
                                    });
                                } catch (e) {}
                            }
                        } finally {
                            try { db.close(); } catch (e) {}
                        }
                    }
                    msgTimestamps.sort((a, b) => a - b);
                    return { by_ts_uid: byTsUid, by_msg_id: byMsgId, by_ts: byTs, msg_timestamps: msgTimestamps, last_cursor_keys: lastCursorKeys, newest_ts: newestTs, oldest_ts: oldestTs, count };
                }""",
                {"groupToken": group_id_token, "sinceMs": since_ms, "resumeKeys": resume_keys or {}},
            )
            return res if isinstance(res, dict) else {}
        except Exception:
            return {}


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

    @staticmethod
    def _advance_viewer_slide(page, prefer_button: bool = False) -> None:
        """Chuyển sang ảnh tiếp theo trong Photo Viewer (ưu tiên nút Next khi gặp video hoặc ArrowRight bị kẹt)."""
        clicked_next = False
        if callable(getattr(page, "evaluate", None)):
            try:
                res = page.evaluate(
                    """(preferBtn) => {
                        const ae = document.activeElement;
                        if (ae && (ae.tagName === 'VIDEO' || (ae.closest && ae.closest('video, [class*="video"]')))) {
                            try { ae.blur(); } catch (e) {}
                        }
                        if (!preferBtn) return false;
                        const viewer = document.querySelector(
                            ".photo-player-container, .imageShow, .photo-viewer, [class*='image-viewer'], .image-show"
                        ) || document;
                        const nextSelectors = [
                            "[data-translate-title='STR_NEXT']",
                            "[title='Tiếp']",
                            "[title='Next']",
                            ".image-show__arrow--right",
                            ".image-show__btn-next",
                            ".photo-viewer [class*='next']",
                            ".imageShow [class*='next']",
                            "[class*='image-viewer'] [class*='next']",
                            "[class*='photo-player'] [class*='next']",
                            "[class*='arrow-right']",
                            ".btn-next",
                        ];
                        for (const sel of nextSelectors) {
                            const candidates = Array.from(viewer.querySelectorAll(sel));
                            for (const btn of candidates) {
                                if (!btn || (btn.closest && btn.closest('[class*="thumb"]'))) continue;
                                const r = btn.getBoundingClientRect();
                                if (r.width > 0 && r.height > 0) {
                                    const st = getComputedStyle(btn);
                                    if (st.display !== 'none' && st.visibility !== 'hidden' && st.pointerEvents !== 'none') {
                                        btn.click();
                                        return true;
                                    }
                                }
                            }
                        }
                        return false;
                    }""",
                    bool(prefer_button),
                )
                clicked_next = res is True
            except Exception:
                clicked_next = False
        if not clicked_next:
            page.keyboard.press("ArrowRight")

    def _capture_viewer_hd_images(
        self,
        page,
        v_bubble,
        group_name: str,
        v_text: str,
        expected_count: int,
        video_count: int,
        max_room_imgs: int,
        viewer_seen_img_hashes: set,
        own_bubble_hashes: Optional[set] = None,
        top_anchor_info: Optional[Dict[str, Any]] = None,
    ) -> tuple:
        """Mở Photo Viewer của Zalo Web để tải ảnh HD gốc thay vì thumbnail nén trong khung chat."""
        hd_images = []
        hd_errors = []
        if v_bubble is None:
            return hd_images, hd_errors
        try:
            media_imgs_loc = v_bubble.locator(
                ".album__item img, .photo-item img, .picture-item img, "
                ".chat-image img, div.picture img, [data-component='photo'] img, img.zimg-el"
            )
            media_count = media_imgs_loc.count()
            if media_count > 0:
                first_img = media_imgs_loc.first
                if media_count > 1:
                    try:
                        non_video_idx = v_bubble.evaluate(
                            """(el) => {
                                const imgs = Array.from(el.querySelectorAll(
                                    '.album__item img, .photo-item img, .picture-item img, ' +
                                    '.chat-image img, div.picture img, [data-component="photo"] img, img.zimg-el'
                                ));
                                const isVideoTile = (img) => {
                                    const tile = img.closest(
                                        '.album__item, .photo-item, .picture-item, .chat-image, div.picture, [data-component="photo"]'
                                    );
                                    if (!tile) return false;
                                    if (tile.querySelector('video, [class*="video"], [class*="play-icon"], [class*="btn-play"], .fa-play')) {
                                        return true;
                                    }
                                    const txt = (tile.innerText || '').trim();
                                    if (/\\b\\d{1,2}:\\d{2}(?::\\d{2})?\\b/.test(txt)) {
                                        return true;
                                    }
                                    return false;
                                };
                                for (let i = 0; i < imgs.length; i++) {
                                    if (!isVideoTile(imgs[i])) return i;
                                }
                                return 0;
                            }"""
                        )
                        if isinstance(non_video_idx, int) and 0 < non_video_idx < media_count:
                            candidate_img = media_imgs_loc.nth(non_video_idx)
                            if candidate_img.count() > 0:
                                first_img = candidate_img
                    except Exception:
                        pass
            else:
                first_img = v_bubble.locator("img").first
            if first_img.count() == 0:
                return hd_images, hd_errors
        except Exception:
            return hd_images, hd_errors

        own_hashes = set(own_bubble_hashes or ())
        target_items = min(max_room_imgs, max(1, int(expected_count or 1)))
        extra_videos = max(0, int(video_count or 0))
        slide_limit = target_items + extra_videos
        existing_hd_paths = set()
        seen_main_srcs = set()
        unchanged_steps = 0
        last_main_src = None
        last_main_id = None
        skipped_videos = 0
        traversed_items = 0
        viewer_opened = False
        album_has_hd = False
        consecutive_sub1024_slides = 0
        album_native_sub1024 = False
        captured_dims = []
        stop_reason = "completed"
        started_at = time.time()

        try:
            try:
                if hasattr(first_img, "scroll_into_view_if_needed"):
                    first_img.scroll_into_view_if_needed(timeout=1000)
            except Exception:
                pass
            first_img.click(timeout=1500)
            viewer_opened = True
            page.wait_for_selector(
                ".imageShowMainImage img, .photo-player-container__photo img, "
                "img[id$='-IMAGE_VIEWER'], .imageShow, .photo-viewer, "
                "[class*='image-viewer'], .image-show",
                timeout=2000,
            )
            self._wait_page_ms(page, 60)
            viewer_root = page.locator(
                ".photo-player-container__photo, .imageShow, .imageShowMainImage, "
                ".photo-viewer, [class*='image-viewer'], .image-show"
            ).first
            if viewer_root.count() == 0:
                stop_reason = "no_viewer_root"
                return hd_images, hd_errors

            max_skipped_videos = max(extra_videos, 3) + 2
            for _slide_idx in range(slide_limit + max_skipped_videos + 4):
                if len(hd_images) >= target_items or traversed_items >= slide_limit:
                    break
                cur_main_src = ""
                cur_main_id = ""
                cur_nat_w = 0
                cur_nat_h = 0
                thumb_urls = set()
                slide_has_video = False
                upgrade_started_at = None
                upgrade_polls = 0
                max_upgrade_polls = 0
                pre_upgrade_src = ""
                pre_upgrade_dim = 0
                slide_start = time.time()
                poll_deadline = slide_start + 1.8
                while True:
                    cur_complete = False
                    try:
                        vr_info = viewer_root.evaluate(
                            """(vr) => {
                                const isPlaceholder = (u) => !u || u.startsWith('data:image/svg') || u.includes('R0lGODlhAQAB');
                                const imgs = Array.from(vr.querySelectorAll('img'));
                                const thumbs = [];
                                const candidates = [];
                                for (const im of imgs) {
                                    const s = (im.currentSrc || im.getAttribute('src') || '').trim();
                                    if (isPlaceholder(s)) continue;
                                    if (im.closest('[class*="thumb"]')) {
                                        thumbs.push(s);
                                        continue;
                                    }
                                    candidates.push({ im, s });
                                }
                                let chosen = null;
                                for (const c of candidates) {
                                    if (c.im.id && c.im.id.endsWith('-IMAGE_VIEWER')) {
                                        chosen = c;
                                        break;
                                    }
                                }
                                if (!chosen) {
                                    for (const c of candidates) {
                                        if (c.im.closest('.imageShowMainImage')) {
                                            chosen = c;
                                            break;
                                        }
                                    }
                                }
                                if (!chosen) {
                                    let bestArea = -1;
                                    for (const c of candidates) {
                                        const w = c.im.naturalWidth || c.im.clientWidth || 0;
                                        const h = c.im.naturalHeight || c.im.clientHeight || 0;
                                        if (w * h > bestArea) {
                                            bestArea = w * h;
                                            chosen = c;
                                        }
                                    }
                                }
                                const vids = Array.from(vr.querySelectorAll('video'));
                                const hasVideo = vids.some((v) => {
                                    if (v.closest && v.closest('[class*="thumb"]')) return false;
                                    const r = v.getBoundingClientRect();
                                    return (r.width === 0 && r.height === 0) ? true : (r.width > 80 && r.height > 80);
                                });
                                if (!chosen) {
                                    return {
                                        mainSrc: '',
                                        mainId: '',
                                        natW: 0,
                                        natH: 0,
                                        complete: false,
                                        thumbUrls: thumbs,
                                        hasVideo,
                                    };
                                }
                                return {
                                    mainSrc: chosen.s,
                                    mainId: chosen.im.id || '',
                                    natW: chosen.im.naturalWidth || 0,
                                    natH: chosen.im.naturalHeight || 0,
                                    complete: !!chosen.im.complete,
                                    thumbUrls: thumbs,
                                    hasVideo,
                                };
                            }"""
                        )
                        if isinstance(vr_info, dict):
                            cur_main_src = vr_info.get("mainSrc") or ""
                            cur_main_id = vr_info.get("mainId") or ""
                            cur_nat_w = int(vr_info.get("natW") or 0)
                            cur_nat_h = int(vr_info.get("natH") or 0)
                            cur_complete = bool(vr_info.get("complete", bool(cur_main_src)))
                            thumb_urls = set(vr_info.get("thumbUrls") or [])
                            slide_has_video = bool(vr_info.get("hasVideo"))
                        elif isinstance(vr_info, str):
                            cur_main_src = vr_info
                            cur_complete = bool(cur_main_src)
                    except Exception:
                        cur_main_src = ""
                        cur_complete = False

                    if slide_has_video:
                        break

                    is_new_slide = (
                        _slide_idx == 0
                        or (cur_main_src and cur_main_src != last_main_src)
                        or (cur_main_id and cur_main_id != last_main_id)
                    )
                    is_ready = bool(cur_main_src) and cur_complete and (cur_nat_w > 0 or not isinstance(vr_info, dict)) and is_new_slide
                    if is_ready:
                        cur_max_dim = max(cur_nat_w, cur_nat_h)
                        if cur_max_dim > 1024:
                            album_has_hd = True
                            consecutive_sub1024_slides = 0
                            album_native_sub1024 = False
                            break
                        if cur_nat_w > 0:
                            # Chờ Zalo hoán đổi preview/thumbnail -> ảnh HD gốc theo ngưỡng động:
                            # - Thumbnail <= 480px: luôn chờ tối đa 1.4s (không bao giờ đánh dấu native sub-1024)
                            # - Album đã xác nhận có ảnh HD (> 1024px): chờ tối đa 1.2s cho ảnh tiếp theo lên HD
                            # - Album chưa rõ độ phân giải gốc: chờ tối đa 0.9s; chỉ bỏ chờ sau 2 ảnh liên tiếp vốn <= 1024px
                            if cur_max_dim <= 480:
                                budget_ms = 1400
                            elif album_has_hd:
                                budget_ms = 1200
                            elif not album_native_sub1024:
                                budget_ms = 900
                            else:
                                budget_ms = 0
                            if budget_ms > 0:
                                if upgrade_started_at is None:
                                    upgrade_started_at = time.time()
                                    pre_upgrade_src = cur_main_src
                                    pre_upgrade_dim = cur_max_dim
                                    max_upgrade_polls = max(1, budget_ms // 80)
                                elif cur_main_src != pre_upgrade_src or cur_max_dim > pre_upgrade_dim:
                                    pre_upgrade_src = cur_main_src
                                    pre_upgrade_dim = cur_max_dim
                                elapsed_upgrade_ms = (time.time() - upgrade_started_at) * 1000.0
                                if upgrade_polls < max_upgrade_polls and elapsed_upgrade_ms < budget_ms:
                                    upgrade_polls += 1
                                    self._wait_page_ms(page, 80)
                                    continue
                                if cur_max_dim > 480 and not album_has_hd:
                                    consecutive_sub1024_slides += 1
                                    if consecutive_sub1024_slides >= 2:
                                        album_native_sub1024 = True
                        break
                    if time.time() >= poll_deadline:
                        break
                    self._wait_page_ms(page, 50)

                if slide_has_video:
                    skipped_videos += 1
                    if skipped_videos > max_skipped_videos:
                        stop_reason = "too_many_videos"
                        break
                    if len(hd_images) >= target_items or traversed_items >= slide_limit:
                        break
                    try:
                        self._advance_viewer_slide(page, prefer_button=True)
                        self._wait_page_ms(page, 120)
                    except Exception:
                        stop_reason = "advance_error"
                        break
                    continue

                if cur_main_src:
                    same_as_last = (cur_main_src == last_main_src) and (not cur_main_id or cur_main_id == last_main_id)
                    if same_as_last:
                        unchanged_steps += 1
                        if unchanged_steps >= 2:
                            stop_reason = "unchanged_slide"
                            break
                        try:
                            self._advance_viewer_slide(page, prefer_button=True)
                            self._wait_page_ms(page, 120)
                        except Exception:
                            stop_reason = "advance_error"
                            break
                        continue
                    else:
                        if cur_main_src in seen_main_srcs and _slide_idx > 0:
                            stop_reason = "seen_src_loop"
                            break
                        seen_main_srcs.add(cur_main_src)
                        unchanged_steps = 0
                        last_main_src = cur_main_src
                        last_main_id = cur_main_id

                if cur_nat_w > 0 or cur_nat_h > 0:
                    captured_dims.append(max(cur_nat_w, cur_nat_h))

                s_imgs, s_errs = self._save_message_images(
                    page.request,
                    viewer_root,
                    group_name,
                    v_text,
                    exclude_urls=thumb_urls if thumb_urls else None,
                )
                if s_errs:
                    hd_errors.extend(s_errs)
                if cur_main_src and len(s_imgs) > 1:
                    matched = [
                        vi
                        for vi in s_imgs
                        if (vi.get("url") == cur_main_src or vi.get("source_url") == cur_main_src)
                    ]
                    if matched:
                        s_imgs = matched[:1]

                crossed_to_other_room = False
                for vi in s_imgs:
                    v_path = vi.get("path")
                    v_hash = _image_content_hash(vi) or (Path(v_path).stem if v_path else None)
                    if v_path and v_path not in existing_hd_paths:
                        if v_hash and v_hash in viewer_seen_img_hashes and v_hash not in own_hashes:
                            crossed_to_other_room = True
                            break
                        hd_images.append(vi)
                        existing_hd_paths.add(v_path)
                        if v_hash:
                            viewer_seen_img_hashes.add(v_hash)
                if crossed_to_other_room:
                    stop_reason = "crossed_other_room"
                    break
                traversed_items += 1
                if len(hd_images) >= target_items or traversed_items >= slide_limit:
                    break
                try:
                    self._advance_viewer_slide(page, prefer_button=False)
                    self._wait_page_ms(page, 70)
                except Exception:
                    stop_reason = "advance_error"
                    break
        except Exception as viewer_err:
            stop_reason = f"exception:{type(viewer_err).__name__}"
        finally:
            if viewer_opened:
                try:
                    page.keyboard.press("Escape")
                    self._wait_page_ms(page, 70)
                    close_btn = page.locator(
                        "[class*='image-viewer'] [class*='close'], .photo-viewer .close-btn, "
                        ".image-show__close, .imageShow [class*='close'], "
                        "[data-translate-title='STR_CLOSE'], [title='Đóng']"
                    ).first
                    if close_btn.count() > 0 and close_btn.is_visible():
                        close_btn.click(timeout=500)
                    if top_anchor_info:
                        page.evaluate(
                            """(anc) => {
                                if (!anc) return;
                                let el = null;
                                if (anc.uid && (anc.uid.startsWith('bb_msg_id_') || anc.uid.startsWith('msg_') || anc.uid.startsWith('message-frame_'))) {
                                    el = document.getElementById(anc.uid);
                                }
                                if (!el && anc.qid) el = document.querySelector(`[data-qid="${anc.qid}"]`);
                                if (!el && anc.scanUid) el = document.querySelector(`[data-zalo-scan-uid="${anc.scanUid}"]`);
                                if (el && typeof el.scrollIntoView === 'function') {
                                    try { el.scrollIntoView({ behavior: 'instant', block: 'start' }); } catch (e) {}
                                }
                            }""",
                            top_anchor_info,
                        )
                except Exception:
                    pass
            _elapsed_ms = int((time.time() - started_at) * 1000)
            _min_dim = min(captured_dims) if captured_dims else 0
            _max_dim = max(captured_dims) if captured_dims else 0
            _log_scan_trace(
                f"  [viewer_hd] group='{group_name}' hd={len(hd_images)}/{target_items} "
                f"skip_vid={skipped_videos} dim={_min_dim}..{_max_dim} "
                f"reason={stop_reason} ms={_elapsed_ms}"
            )
        return hd_images, hd_errors

    def launch_for_login(self) -> Dict[str, Any]:
        return launch_zalo_login()

    @staticmethod
    def _stable_message_key(group_name: str, message: Dict[str, Any]) -> tuple:
        """Khóa định danh ổn định cho bài đăng giữa lượt quét chính và lượt retry
        (ưu tiên cli_msg_id, fallback về message hash đã bỏ tên người gửi/reaction)."""
        grp = str(group_name or message.get("group_name") or "").strip()
        cli_id = str(message.get("cli_msg_id") or "").strip()
        if cli_id:
            return (grp, f"cli:{cli_id}")
        raw_text = str(message.get("raw_text") or "")
        return (grp, f"h:{compute_hash(raw_text, grp)}")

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
        _skip_keys: Optional[set] = None,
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
        pass1_succeeded_keys = set()
        if _retry_only is None and _retry_groups is None:
            self.last_incomplete_groups = set()
        elif not hasattr(self, "last_incomplete_groups"):
            self.last_incomplete_groups = set()
        _log_scan_trace(f"=== START scan_group_messages groups={target_groups} skip_existing={skip_existing} ===", reset=True)
        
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

                for _group_idx, group_name in enumerate(target_groups):
                    group_name = group_name.strip()
                    if not group_name:
                        continue
                    
                    group_scan_started_at = datetime.now(VIETNAM_TIMEZONE)
                    existing_hashes = (
                        get_existing_message_hashes(group_name)
                        if (skip_existing and _retry_only is None and _retry_groups is None)
                        else set()
                    )
                    existing_cli_msg_ids = (
                        get_existing_cli_msg_ids(group_name)
                        if (skip_existing and _retry_only is None and _retry_groups is None)
                        else set()
                    )
                    existing_room_img_hashes = (
                        get_existing_room_image_hashes(group_name)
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
                        now_vn = datetime.now(VIETNAM_TIMEZONE)
                        # Khi có mốc quét trước (group_since_time), tính trần an toàn tỷ lệ thuận với khoảng cách thời gian
                        # để luôn cuộn lùi tới đúng mốc cũ (hoặc đỉnh lịch sử nhóm), không bao giờ giảm ngược khi age_hours > 48h.
                        if group_since_time is not None:
                            age_hours = max(1.0, (now_vn - group_since_time).total_seconds() / 3600.0)
                            scroll_attempts = min(5000, max(800, int(age_hours * 35)))
                        else:
                            scroll_attempts = min(12, max(3, (bubble_context_limit + 9) // 10))

                        # Đảm bảo khung chat ở vị trí đáy ổn định trước khi đọc ngày tham chiếu và thu thập cuốn chiếu từ dưới lên
                        try:
                            prev_bottom_sig = None
                            stable_bottom_hits = 0
                            stable_bottom_needed = 3 if _group_idx == 0 else 2
                            max_bottom_tries = 14 if _group_idx == 0 else 10
                            bottom_wait_ms = 400 if _group_idx == 0 else 350
                            for _bottom_try in range(max_bottom_tries):
                                bottom_state = page.evaluate(
                                    f"""(sel) => {{
                                        {_FIND_SCROLL_CONTAINER_JS}
                                        const jumpBtn = document.querySelector('[class*="scroll-to-bottom" i], [class*="unread-below" i], [data-id*="scrollBottom" i], [data-id*="scroll-to-bottom" i], [class*="scrollBottom" i]');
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
                                        const lastId = lastNode ? (lastNode.id || lastNode.getAttribute('data-qid') || '') : '';
                                        return {{
                                            scrollTop: el ? el.scrollTop : 0,
                                            scrollHeight: el ? el.scrollHeight : 0,
                                            clientHeight: el ? el.clientHeight : 0,
                                            bubbleCount: nodes.length,
                                            lastId: lastId,
                                            lastText: lastNode ? (lastNode.innerText || '').trim().slice(-80) : ''
                                        }};
                                    }}""",
                                    message_selector,
                                )
                                self._wait_page_ms(page, bottom_wait_ms)
                                if not isinstance(bottom_state, dict):
                                    break
                                cur_sig = (
                                    bottom_state.get("scrollHeight", 0),
                                    bottom_state.get("bubbleCount", 0),
                                    bottom_state.get("lastId", ""),
                                    bottom_state.get("lastText", ""),
                                )
                                at_bottom = (
                                    bottom_state.get("scrollHeight", 0) <= bottom_state.get("clientHeight", 0) + 20
                                    or (
                                        bottom_state.get("scrollTop", 0) + bottom_state.get("clientHeight", 0)
                                        >= bottom_state.get("scrollHeight", 0) - 20
                                    )
                                )
                                if at_bottom and cur_sig == prev_bottom_sig and bottom_state.get("bubbleCount", 0) > 0:
                                    stable_bottom_hits += 1
                                    if stable_bottom_hits >= stable_bottom_needed:
                                        break
                                else:
                                    stable_bottom_hits = 0
                                prev_bottom_sig = cur_sig
                        except Exception:
                            pass
                        bottom_settled_at = datetime.now(VIETNAM_TIMEZONE)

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

                        exact_since_cutoff = group_since_time
                        minute_since_cutoff = (
                            group_since_time.replace(second=0, microsecond=0)
                            if group_since_time is not None
                            else None
                        )
                        since_cutoff = exact_since_cutoff
                        bottom_fast_stopped = False
                        # Kiểm tra nhanh ở đáy khung chat: lọc bỏ node cha/con lồng nhau và dedupe để tránh 1 tin bị đếm thành 3.
                        if existing_hashes or existing_cli_msg_ids:
                            try:
                                bottom_candidates = page.evaluate(
                                    r"""(sel) => {
                                        const nodes = Array.from(document.querySelectorAll(sel));
                                        const rawSkip = nodes.map((el) => {
                                            if (el.classList && el.classList.contains('message-view')) {
                                                if (el.querySelector('.chat-item, div[id^="msg_"], div[id^="bb_msg_id_"], .chat-message, .card--text, .content-bubble')) return true;
                                            }
                                            const canonicalMsgs = el.querySelectorAll('div[id^="bb_msg_id_"], div[id^="msg_"]');
                                            if (canonicalMsgs.length > 1) return true;
                                            const chatMsgs = el.querySelectorAll('.chat-message[data-component="bubble-message"], .chat-message');
                                            if (canonicalMsgs.length === 0 && chatMsgs.length > 1) return true;
                                            const selfHasMsgId = !!(el.id && (el.id.startsWith('bb_msg_id_') || el.id.startsWith('msg_')));
                                            if (!selfHasMsgId && el.classList && el.classList.contains('chat-item')) {
                                                const childNodes = Array.from(el.querySelectorAll('div[id^="bb_msg_id_"], div[id^="msg_"], .chat-message'));
                                                if (childNodes.some(cn => cn !== el && nodes.includes(cn))) return true;
                                            }
                                            return false;
                                        });
                                        const keptSet = new Set();
                                        nodes.forEach((el, i) => { if (!rawSkip[i]) keptSet.add(el); });
                                        const out = [];
                                        const seenKeys = new Set();
                                        for (let idx = 0; idx < nodes.length; idx++) {
                                            const el = nodes[idx];
                                            if (rawSkip[idx]) continue;
                                            let hasKeptParent = false;
                                            let p = el.parentElement;
                                            while (p && p !== document.body) {
                                                if (keptSet.has(p)) { hasKeptParent = true; break; }
                                                p = p.parentElement;
                                            }
                                            if (hasKeptParent) continue;
                                            const txt = (el.innerText || '').trim();
                                            const qidNode = el.querySelector('[data-qid]');
                                            const qid = el.getAttribute('data-qid') || (qidNode ? qidNode.getAttribute('data-qid') : '') || '';
                                            const rawDid = el.getAttribute('data-id') || '';
                                            const validDid = (rawDid && !rawDid.startsWith('div_')) ? rawDid : '';
                                            const uid = el.id || qid || validDid || txt.slice(0, 80);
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
                                                const grp = el.closest('.chat-group, .message-group, .chat-item');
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
                                    consecutive_existing_timed = 0
                                    consecutive_existing_any = 0
                                    for item in reversed(bottom_candidates):
                                        b_txt = (item.get("text") or item.get("rawText") or "").strip()
                                        if len(b_txt) >= 15 and not is_ignorable_message(b_txt) and not _is_image_attachment_metadata(b_txt):
                                            _b_cli = ""
                                            for _btok in (item.get("uid"), item.get("qid")):
                                                _mb_cli = re.search(r"(?:bb_msg_id_|message-frame_|^|_)(\d{13})(?:\D|$)", str(_btok or ""))
                                                if _mb_cli:
                                                    _b_cli = _mb_cli.group(1)
                                                    break
                                            _is_existing_bottom = (
                                                (bool(_b_cli) and _b_cli in existing_cli_msg_ids)
                                                or (compute_hash(b_txt, group_name) in existing_hashes)
                                                or (bool(_b_cli) and compute_hash(b_txt, group_name, cli_msg_id=_b_cli) in existing_hashes)
                                            )
                                            if _is_existing_bottom:
                                                b_dom_time = None
                                                b_has_epoch = False
                                                if exact_since_cutoff is not None:
                                                    b_dom_time = self._extract_dom_epoch_time(item.get("uid"), item.get("qid"))
                                                    if b_dom_time is not None:
                                                        b_has_epoch = True
                                                    else:
                                                        dom_t_str = (item.get("domTime") or "").strip()
                                                        if dom_t_str:
                                                            b_dom_time = parse_zalo_message_time(dom_t_str, reference_dt=chat_ref_dt)
                                                        if b_dom_time is None:
                                                            b_dom_time = parse_zalo_message_time(b_txt, reference_dt=chat_ref_dt)
                                                    b_cmp_cutoff = exact_since_cutoff if b_has_epoch else minute_since_cutoff
                                                    if b_dom_time is not None and b_cmp_cutoff is not None and b_dom_time >= b_cmp_cutoff:
                                                        break
                                                consecutive_existing_any += 1
                                                if exact_since_cutoff is None or b_dom_time is not None:
                                                    consecutive_existing_timed += 1
                                                if consecutive_existing_timed >= 3 or consecutive_existing_any >= 5:
                                                    _safe_print(f"[Zalo] Nhóm '{group_name}': {max(consecutive_existing_timed, consecutive_existing_any)} tin mới nhất liên tiếp đã được quét ở lần trước, dừng cuộn.")
                                                    scroll_attempts = 0
                                                    bottom_fast_stopped = True
                                                    break
                                            elif self._is_room_listing_candidate(b_txt):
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

                        from src.zalo_pairing import (
                            _get_effective_preceding_groups,
                            _get_max_images_per_room,
                            _is_sender_compatible,
                            _is_time_compatible,
                        )
                        is_preceding_group = _is_group_in_set(group_name, _get_effective_preceding_groups())
                        max_room_imgs = _get_max_images_per_room()
                        try:
                            use_hd_viewer = bool(load_config().get("zalo_hd_images", True))
                        except Exception:
                            use_hd_viewer = True
                        group_id_token = ""
                        idb_meta: Dict[str, Any] = {}
                        idb_refresh_count = 0

                        had_dom_snapshot = False
                        stagnant_scrolls = 0
                        prev_top_real_key = None
                        group_messages = []
                        ambiguous_container_messages = []
                        bubble_records = []
                        seen_bubble_keys = set()
                        duplicate_img_urls = set()
                        viewer_seen_img_hashes = set(existing_room_img_hashes)
                        confirmed_room_img_hashes = set(existing_room_img_hashes)
                        scanned_bubble_keys_with_media = set()
                        incomplete_media_keys = set()
                        replaced_fallback_urls = set()
                        replaced_fallback_hashes = set()
                        total_seen_bubbles = 0

                        reached_since_time = False
                        reached_history_top = False
                        pre_cutoff_dom_keys = set()
                        older_timed_streak = 0
                        active_date_label_dt = None
                        cutoff_checked_keys = set()
                        consecutive_existing_in_scroll = 0
                        unknown_time_existing_streak = 0
                        existing_checked_keys = set()
                        running_ref_dt = chat_ref_dt
                        last_seen_b_time = None
                        prev_step_keys = set()
                        ordered_bubble_keys = []
                        unmounted_seen_counts = {}
                        min_processed_epoch_ms = None
                        processed_epoch_ms_set = set()
                        gap_retry_count = 0
                        prev_step_scroll = None
                        prev_step_top_anchor = None
                        bottom_resync_count = 0
                        _scroll_step = 0
                        _raw_scroll_iters = 0
                        _max_raw_scroll_iters = max(25, scroll_attempts * 2 + 25)
                        # Thu thập cuốn chiếu từ đáy lên trên để tránh virtualized list gỡ tin đáy khỏi DOM
                        while _scroll_step <= scroll_attempts and _raw_scroll_iters < _max_raw_scroll_iters:
                            _raw_scroll_iters += 1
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

                            # Chống nhảy cóc khi Zalo prepend tin cũ ở đỉnh (đặc biệt tại st=0->0) hoặc chèn thêm tin mới ở đáy
                            if isinstance(step_anchor_scroll, dict) and isinstance(prev_step_scroll, dict):
                                try:
                                    _p_sh = float(prev_step_scroll.get("scrollHeight") or 0)
                                    _p_st = float(prev_step_scroll.get("scrollTop") or 0)
                                    _c_sh = float(step_anchor_scroll.get("scrollHeight") or 0)
                                    _c_st = float(step_anchor_scroll.get("scrollTop") or 0)
                                    _c_ch = float(step_anchor_scroll.get("clientHeight") or 800)
                                    _d_sh = _c_sh - _p_sh
                                    _eff_up = _d_sh - (_c_st - _p_st)
                                    if _d_sh > 200 and _eff_up > _c_ch * 1.15:
                                        _reanchor_res = page.evaluate(
                                            f"""/* reanchorGuard */ (args) => {{
                                                {_FIND_SCROLL_CONTAINER_JS}
                                                const el = _findChatScrollEl();
                                                if (!el) return null;
                                                const anc = args && args.anc;
                                                const pSt = args.pSt;
                                                const dSh = args.dSh;
                                                const ch = el.clientHeight || 800;
                                                const fallbackStep = Math.max(480, Math.floor(ch * 0.82));
                                                let anchorEl = null;
                                                if (anc) {{
                                                    if (anc.uid && (anc.uid.startsWith('bb_msg_id_') || anc.uid.startsWith('msg_') || anc.uid.startsWith('message-frame_'))) {{
                                                        anchorEl = document.getElementById(anc.uid);
                                                    }}
                                                    if (!anchorEl && anc.qid) anchorEl = document.querySelector(`[data-qid="${{anc.qid}}"]`);
                                                    if (!anchorEl && anc.scanUid) anchorEl = document.querySelector(`[data-zalo-scan-uid="${{anc.scanUid}}"]`);
                                                }}
                                                if (anchorEl && typeof anchorEl.getBoundingClientRect === 'function') {{
                                                    const aRect = anchorEl.getBoundingClientRect();
                                                    const cRect = el.getBoundingClientRect();
                                                    const docBottom = (aRect.bottom - cRect.top) + el.scrollTop;
                                                    const prevDocBottom = (typeof anc.docBottom === 'number') ? anc.docBottom : null;
                                                    const movedDown = (prevDocBottom !== null) ? (docBottom - prevDocBottom) : dSh;
                                                    if (prevDocBottom !== null && movedDown < dSh * 0.35 && args.allowBottomResync) {{
                                                        // Zalo vừa đồng bộ và chèn thêm tin mới ở ĐÁY khung chat
                                                        el.scrollTop = el.scrollHeight;
                                                        return {{ action: 'bottom_resync', scrollTop: el.scrollTop, scrollHeight: el.scrollHeight, clientHeight: ch }};
                                                    }}
                                                    if (aRect.bottom > cRect.bottom + ch * 0.35) {{
                                                        const targetTop = Math.max(0, Math.min(el.scrollHeight - ch, Math.round(docBottom - ch * 0.85)));
                                                        el.scrollTop = targetTop;
                                                        return {{ action: 'reanchor_prepend', scrollTop: el.scrollTop, scrollHeight: el.scrollHeight, clientHeight: ch }};
                                                    }}
                                                }} else if (el.scrollTop <= 20) {{
                                                    const targetTop = Math.max(0, Math.min(el.scrollHeight - ch, Math.round(pSt + dSh - fallbackStep)));
                                                    el.scrollTop = targetTop;
                                                    return {{ action: 'reanchor_prepend_fallback', scrollTop: el.scrollTop, scrollHeight: el.scrollHeight, clientHeight: ch }};
                                                }}
                                                return null;
                                            }}""",
                                            {
                                                "anc": prev_step_top_anchor,
                                                "pSt": _p_st,
                                                "dSh": _d_sh,
                                                "allowBottomResync": (_scroll_step <= 3 and bottom_resync_count < 2),
                                            },
                                        )
                                        if isinstance(_reanchor_res, dict) and _reanchor_res.get("action"):
                                            _act = _reanchor_res["action"]
                                            if _act == "bottom_resync":
                                                bottom_resync_count += 1
                                            self._wait_page_ms(page, 250)
                                            step_anchor_scroll = {
                                                "scrollTop": _reanchor_res.get("scrollTop", _c_st),
                                                "scrollHeight": _reanchor_res.get("scrollHeight", _c_sh),
                                                "clientHeight": _reanchor_res.get("clientHeight", _c_ch),
                                            }
                                            _log_scan_trace(
                                                f"  [{_act.upper()}] group='{group_name}' step={_scroll_step} d_sh={_d_sh:.0f} eff_up={_eff_up:.0f} st={_c_st:.0f}->{step_anchor_scroll['scrollTop']:.0f}"
                                            )
                                except Exception:
                                    pass

                            curr_bubbles = message_locator.all()
                            dom_snapshot = []
                            try:
                                dom_snapshot = page.evaluate(
                                    r"""(sel) => {
                                        const scrollRoot = document.querySelector('#chatViewContainer, .chat-message-list, .message-view, .chat-scroll, [data-id="div_Messages_Wrapper"]') || document;
                                        const nodes = Array.from(document.querySelectorAll(sel));
                                        const dividers = Array.from(
                                            scrollRoot.querySelectorAll('.chat-date, .message-date, [class*="date-divider"], [class*="chat-date"]')
                                        ).map(d => ({
                                            top: d.getBoundingClientRect().top,
                                            text: (d.innerText || '').trim()
                                        })).filter(d => d.text).sort((a, b) => a.top - b.top);
                                        const rawSkip = nodes.map((el) => {
                                            if (el.classList && el.classList.contains('message-view')) {
                                                if (el.querySelector('.chat-item, div[id^="msg_"], div[id^="bb_msg_id_"], .chat-message, .card--text, .content-bubble')) {
                                                    return true;
                                                }
                                            }
                                            const canonicalMsgs = el.querySelectorAll('div[id^="bb_msg_id_"], div[id^="msg_"]');
                                            if (canonicalMsgs.length > 1) return true;
                                            const chatMsgs = el.querySelectorAll('.chat-message[data-component="bubble-message"], .chat-message');
                                            if (canonicalMsgs.length === 0 && chatMsgs.length > 1) return true;
                                            const selfHasMsgId = !!(el.id && (el.id.startsWith('bb_msg_id_') || el.id.startsWith('msg_')));
                                            if (!selfHasMsgId && el.classList && el.classList.contains('chat-item')) {
                                                const childNodes = Array.from(el.querySelectorAll('div[id^="bb_msg_id_"], div[id^="msg_"], .chat-message'));
                                                if (childNodes.some(cn => cn !== el && nodes.includes(cn))) {
                                                    return true;
                                                }
                                            }
                                            return false;
                                        });
                                        const keptSet = new Set();
                                        nodes.forEach((el, i) => {
                                            if (!rawSkip[i]) keptSet.add(el);
                                        });
                                        const vh = window.innerHeight || 900;
                                        const rootRect = (scrollRoot && scrollRoot !== document && typeof scrollRoot.getBoundingClientRect === 'function')
                                            ? scrollRoot.getBoundingClientRect()
                                            : { top: 0, bottom: vh, height: vh };
                                        const rHeight = (rootRect && rootRect.height > 0) ? rootRect.height : vh;
                                        const rTop = (rootRect && rootRect.height > 0) ? rootRect.top : 0;
                                        const rBottom = (rootRect && rootRect.height > 0) ? rootRect.bottom : vh;
                                        const bandTop = rTop - rHeight * 0.65;
                                        const bandBottom = rBottom + rHeight * 0.30;
                                        return nodes.map((el, idx) => {
                                            // Pass 2: nếu có bất kỳ node cha nào đã được giữ lại trong keptSet -> skip node con
                                            let skip = rawSkip[idx];
                                            if (!skip) {
                                                let p = el.parentElement;
                                                while (p && p !== document.body) {
                                                    if (keptSet.has(p)) {
                                                        skip = true;
                                                        break;
                                                    }
                                                    p = p.parentElement;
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
                                            const bbChild = skip ? null : el.querySelector('[id^="bb_msg_id_"], [id^="msg_"]');
                                            const bbAncestor = (!skip && !el.id && !bbChild) ? el.closest('[id^="bb_msg_id_"], [id^="msg_"]') : null;
                                            const validBbAncestor = (bbAncestor && bbAncestor.querySelectorAll('div[id^="bb_msg_id_"], div[id^="msg_"], .chat-message').length <= 1) ? bbAncestor : null;
                                            const rawDid = el.getAttribute('data-id') || '';
                                            const validDid = (rawDid && !rawDid.startsWith('div_')) ? rawDid : '';
                                            const uid = el.id || (bbChild ? bbChild.id : '') || (validBbAncestor ? validBbAncestor.id : '') || qid || frameId || validDid || scanUid;
                                            const elRect = el.getBoundingClientRect();
                                            const rectTop = elRect.top;
                                            const docBottom = (elRect.bottom - rTop) + (scrollRoot && typeof scrollRoot.scrollTop === 'number' ? scrollRoot.scrollTop : 0);
                                            const inViewport = !skip && elRect.height > 0 && elRect.bottom > 0 && elRect.top < vh;
                                            const inScanBand = !skip && elRect.height > 0 && elRect.bottom >= bandTop && elRect.top <= bandBottom;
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
                                                const grpEl = el.closest('.chat-group, .message-group, .chat-item');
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
                                            const quoteSel = '[class*="quote"], .quote-banner, .quote-content, [data-component*="quote"]';
                                            if (!skip && el.querySelector(quoteSel)) {
                                                const parts = [];
                                                const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT, null);
                                                let n;
                                                while ((n = walker.nextNode())) {
                                                    const p = n.parentElement;
                                                    if (p && p.closest(quoteSel)) continue;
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
                                            const isInsideQuote = (node) => !!(node && node.closest && node.closest(quoteSel));
                                            const imgEls = skip ? [] : Array.from(el.querySelectorAll('img')).filter(im => !isInsideQuote(im));
                                            const isStickerOnlyImg = (im) => {
                                                const s = (im.getAttribute('src') || im.getAttribute('data-src') || '').toLowerCase();
                                                return s.includes('sticker') || s.includes('stc-chat.zdn.vn') || s.includes('/api/emoticon/');
                                            };
                                            const isAvatarOrIcon = (im) => {
                                                const s = (im.getAttribute('src') || im.getAttribute('data-src') || '').toLowerCase();
                                                const cls = (im.className || '').toString().toLowerCase();
                                                return s.includes('avatar') || s.includes('ava-talk.zadn.vn') || s.includes('ava-grp-talk.zadn.vn') || s.includes('emoji') || s.includes('iconlike') || cls.includes('react-icon');
                                            };
                                            const contentImgs = imgEls.filter(im => !isStickerOnlyImg(im) && !isAvatarOrIcon(im));
                                            const albumItems = skip ? [] : Array.from(el.querySelectorAll('.album__item')).filter(
                                                pc => !isInsideQuote(pc)
                                                    && !pc.querySelector('.recalled-bg-color, [data-translate-inner="STR_RECALLED"]')
                                                    && !(pc.querySelector('video, [class*="video"]') && !pc.querySelector('img'))
                                            );
                                            const rawPhotoContainers = skip ? [] : (albumItems.length > 0 ? albumItems : Array.from(el.querySelectorAll('.photo-item, .chat-image, .picture-item, .card-image, .image-item, div.picture, [data-component="photo"], [data-component="album"], [data-component*="image"]')).filter(
                                                pc => !isInsideQuote(pc)
                                                    && !pc.querySelector('.recalled-bg-color, [data-translate-inner="STR_RECALLED"]')
                                                    && !(pc.querySelector('video, [class*="video"]') && !pc.querySelector('img'))
                                            ));
                                            const photoContainers = rawPhotoContainers.filter(
                                                (pc, idx, arr) => !arr.some((other, otherIdx) => otherIdx !== idx && pc.contains(other))
                                            );
                                            const videoCount = skip ? 0 : Array.from(el.querySelectorAll('video, [class*="video-msg"], [class*="video-item"]')).filter(v => !isInsideQuote(v)).length;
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
                                            return { skip, uid, qid, frameId, scanUid, rectTop, docBottom, inViewport, inScanBand, dateLabel, nextDateLabel, sender, senderUid, groupedWithPrev, domTime, isGroupTime, imgSrcs, albumTileCount: photoContainers.length, videoCount, rawText, nonQuoteText, hasExpandBtn, hasMedia, allImgsReady, hasSticker, hasPlusOverlay, plusCount };
                                        });
                                    }""",
                                    message_selector,
                                ) or []
                            except Exception as snap_err:
                                if callable(getattr(page, "evaluate", None)) and not isinstance(snap_err, AttributeError):
                                    _safe_print(f"[Zalo] Cảnh báo dom_snapshot lỗi: {snap_err}")
                                dom_snapshot = []

                            use_dom_snapshot = len(dom_snapshot) > 0
                            if use_dom_snapshot:
                                had_dom_snapshot = True
                            if not group_id_token and use_dom_snapshot:
                                for _s in dom_snapshot:
                                    if not isinstance(_s, dict):
                                        continue
                                    for _tok in (_s.get("uid"), _s.get("qid"), _s.get("frameId")):
                                        _gm = re.search(r"_(g\d+)(?:\D|$)", str(_tok or ""))
                                        if _gm:
                                            group_id_token = _gm.group(1)
                                            break
                                    if group_id_token:
                                        break
                                if group_id_token:
                                    since_ms = int(since_cutoff.timestamp() * 1000) if since_cutoff is not None else None
                                    idb_meta = self._read_indexeddb_group_metadata(page, group_id_token, since_ms=since_ms) or {}
                            idb_refreshed_this_step = False

                            step_seen_keys = set()
                            step_order_keys_rev = []
                            new_unseen_in_step = 0
                            deferred_viewer_tasks = []
                            top_anchor_info = None
                            skipped_out_of_band = 0
                            skipped_already_seen = 0
                            step_gap_detected = False

                            if use_dom_snapshot:
                                iter_items = [
                                    (
                                        orig_idx,
                                        snap,
                                        curr_bubbles[orig_idx] if orig_idx < len(curr_bubbles) else None,
                                    )
                                    for orig_idx, snap in enumerate(dom_snapshot)
                                    if isinstance(snap, dict) and not snap.get("skip")
                                ]
                                if any(isinstance(s.get("rectTop"), (int, float)) for _, s, _ in iter_items):
                                    iter_items.sort(
                                        key=lambda item: (
                                            float(item[1].get("rectTop"))
                                            if isinstance(item[1].get("rectTop"), (int, float))
                                            else float(item[0]),
                                            item[0],
                                        )
                                    )
                                iter_items.reverse()
                            else:
                                iter_items = [
                                    (orig_idx, {}, b)
                                    for orig_idx, b in reversed(list(enumerate(curr_bubbles)))
                                ]

                            for orig_idx, snap, bubble in iter_items:
                                if snap.get("skip"):
                                    continue
                                if use_dom_snapshot and not snap.get("inScanBand", snap.get("inViewport", True)):
                                    skipped_out_of_band += 1
                                    continue
                                if group_since_time is None and total_seen_bubbles >= bubble_context_limit:
                                    break
                                current_bubble_key = None
                                try:
                                    pre_text = snap["rawText"] if (use_dom_snapshot and "rawText" in snap) else bubble.inner_text().strip()
                                    non_quote_text = snap.get("nonQuoteText") or ""
                                    time_fallback_text = non_quote_text or pre_text

                                    # Tra cứu metadata thụ động từ IndexedDB (sendDttm, fromUid, originMsgType)
                                    idb_record = None
                                    if group_id_token:
                                        by_msg = idb_meta.get("by_msg_id") or {}
                                        by_ts_uid = idb_meta.get("by_ts_uid") or {}
                                        by_ts = idb_meta.get("by_ts") or {}
                                        qid_str = str(snap.get("qid") or "")
                                        msg_id_tok = qid_str.split("@", 1)[0].strip() if "@" in qid_str else ""
                                        if msg_id_tok and msg_id_tok in by_msg:
                                            idb_record = by_msg[msg_id_tok]
                                        if idb_record is None:
                                            for _tok in (snap.get("uid"), snap.get("qid"), snap.get("frameId")):
                                                _m_ts_uid = re.search(r"(\d{13})[_-](\d{12,24})[_-]g\d+", str(_tok or ""))
                                                if _m_ts_uid:
                                                    _k = f"{_m_ts_uid.group(1)}_{_m_ts_uid.group(2)}"
                                                    if _k in by_ts_uid:
                                                        idb_record = by_ts_uid[_k]
                                                        break
                                        if idb_record is None:
                                            for _tok in (snap.get("uid"), snap.get("qid"), snap.get("frameId")):
                                                _m_ts13 = re.search(r"(?:bb_msg_id_|message-frame_|^|_)(\d{13})(?:\D|$)", str(_tok or ""))
                                                if _m_ts13 and _m_ts13.group(1) in by_ts:
                                                    idb_record = by_ts[_m_ts13.group(1)]
                                                    break
                                        can_refresh_idb = bool(idb_meta.get("last_cursor_keys")) or idb_meta.get("count", 0) > 0
                                        if (
                                            idb_record is None
                                            and can_refresh_idb
                                            and not idb_refreshed_this_step
                                            and idb_refresh_count < 6
                                            and (msg_id_tok or str(snap.get("uid") or "").startswith("bb_msg_id_"))
                                        ):
                                            idb_refreshed_this_step = True
                                            idb_refresh_count += 1
                                            since_ms = int(since_cutoff.timestamp() * 1000) if since_cutoff is not None else None
                                            fresh_idb = self._read_indexeddb_group_metadata(
                                                page,
                                                group_id_token,
                                                since_ms=since_ms,
                                                resume_keys=idb_meta.get("last_cursor_keys"),
                                            ) or {}
                                            if fresh_idb:
                                                idb_meta.setdefault("by_msg_id", {}).update(fresh_idb.get("by_msg_id") or {})
                                                idb_meta.setdefault("by_ts_uid", {}).update(fresh_idb.get("by_ts_uid") or {})
                                                idb_meta.setdefault("by_ts", {}).update(fresh_idb.get("by_ts") or {})
                                                if fresh_idb.get("msg_timestamps"):
                                                    merged_ts = sorted(set(idb_meta.get("msg_timestamps") or []) | set(fresh_idb["msg_timestamps"]))
                                                    idb_meta["msg_timestamps"] = merged_ts
                                                if fresh_idb.get("last_cursor_keys"):
                                                    idb_meta["last_cursor_keys"] = fresh_idb["last_cursor_keys"]
                                                by_msg = idb_meta["by_msg_id"]
                                                by_ts_uid = idb_meta["by_ts_uid"]
                                                by_ts = idb_meta["by_ts"]
                                                if msg_id_tok and msg_id_tok in by_msg:
                                                    idb_record = by_msg[msg_id_tok]
                                                elif _k := next(
                                                    (
                                                        f"{m.group(1)}_{m.group(2)}"
                                                        for _t in (snap.get("uid"), snap.get("qid"), snap.get("frameId"))
                                                        if (m := re.search(r"(\d{13})[_-](\d{12,24})[_-]g\d+", str(_t or "")))
                                                    ),
                                                    "",
                                                ):
                                                    idb_record = by_ts_uid.get(_k)
                                                elif _ts13 := next(
                                                    (
                                                        m.group(1)
                                                        for _t in (snap.get("uid"), snap.get("qid"), snap.get("frameId"))
                                                        if (m := re.search(r"(?:bb_msg_id_|message-frame_|^|_)(\d{13})(?:\D|$)", str(_t or "")))
                                                    ),
                                                    "",
                                                ):
                                                    idb_record = by_ts.get(_ts13)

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

                                    idb_epoch_time = None
                                    if idb_record and isinstance(idb_record.get("sendDttm"), (int, float)):
                                        idb_epoch_time = self._extract_dom_epoch_time(idb_record.get("sendDttm"))
                                    epoch_b_time = idb_epoch_time or self._extract_dom_epoch_time(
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
                                                    const rawDid = el.getAttribute('data-id') || '';
                                                    const validDid = (rawDid && !rawDid.startsWith('div_')) ? rawDid : '';
                                                    const id = el.id || el.getAttribute('data-qid') || validDid || suid;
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
                                            _b_tstr_pre = b_time.strftime("%H:%M:%S") if b_time else "no_time"
                                            _b_snip_pre = " ".join(pre_text.splitlines())[:60]
                                            _log_scan_trace(f"  bubble key={bubble_key} type=out_of_stock_pre time={_b_tstr_pre} imgs=0 text={_b_snip_pre!r}")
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

                                    effective_cutoff = (
                                        exact_since_cutoff if epoch_b_time is not None else minute_since_cutoff
                                    )
                                    is_preceding_grace_media = False
                                    if effective_cutoff is not None:
                                        if b_time is not None and b_time < effective_cutoff:
                                            # Kiểm tra grace window chặt chẽ cho nhóm gửi ảnh TRƯỚC bài đăng:
                                            # chỉ lấy nốt bubble ảnh thuần của CÙNG người gửi trong <= 3 phút sát biên cho bài đăng hợp lệ ngay dưới.
                                            in_preceding_grace = False
                                            if (
                                                is_preceding_group
                                                and exact_since_cutoff is not None
                                                and (exact_since_cutoff - b_time) <= timedelta(minutes=3)
                                            ):
                                                last_real_msg = next(
                                                    (
                                                        m for m in reversed(group_messages)
                                                        if not m.get("_is_sender_marker")
                                                        and not m.get("_is_cutoff_skip")
                                                        and not m.get("_is_duplicate_listing")
                                                    ),
                                                    None,
                                                )
                                                idb_orig_t = str((idb_record or {}).get("originMsgType") or "").casefold()
                                                cand_has_media = bool(snap.get("hasMedia")) or idb_orig_t in ("chat.photo", "chat.video", "chat.gif")
                                                cand_not_listing = not (
                                                    len(_normalize_message_text(pre_text)) >= 25
                                                    and not _is_image_attachment_metadata(pre_text)
                                                    and not self._is_sub_album_label(pre_text)
                                                )
                                                if (
                                                    last_real_msg is not None
                                                    and not last_real_msg.get("_is_boundary_only")
                                                    and not last_real_msg.get("_is_sticker_separator")
                                                    and cand_has_media
                                                    and cand_not_listing
                                                ):
                                                    cand_sender_uid = self._extract_dom_sender_uid(
                                                        snap.get("senderUid"),
                                                        str((idb_record or {}).get("fromUid") or "").strip(),
                                                        snap.get("uid"),
                                                        snap.get("qid"),
                                                    )
                                                    cand_sender = snap.get("sender") or cand_sender_uid or "Thành viên nhóm"
                                                    cand_meta = {
                                                        "sender": cand_sender,
                                                        "_sender_uid": cand_sender_uid,
                                                        "_msg_time": b_time,
                                                        "raw_text": pre_text,
                                                    }
                                                    if _is_sender_compatible(last_real_msg, cand_meta) and (
                                                        (
                                                            last_real_msg.get("_is_text_candidate")
                                                            and len(last_real_msg.get("images") or []) < max_room_imgs
                                                        )
                                                        or (
                                                            not last_real_msg.get("_is_text_candidate")
                                                            and last_real_msg.get("images")
                                                            and last_real_msg.get("_preceding_grace_owner")
                                                        )
                                                    ):
                                                        in_preceding_grace = True
                                                        is_preceding_grace_media = True

                                            if not in_preceding_grace:
                                                def _mark_above_cutoff_dom():
                                                    _cur_top = snap.get("rectTop") if isinstance(snap, dict) else None
                                                    for _r_idx, _r_snap, _ in iter_items:
                                                        if not isinstance(_r_snap, dict):
                                                            continue
                                                        _r_top = _r_snap.get("rectTop")
                                                        _is_above_or_at = (
                                                            (_r_top <= _cur_top + 2)
                                                            if (isinstance(_cur_top, (int, float)) and isinstance(_r_top, (int, float)))
                                                            else (_r_idx <= orig_idx)
                                                        )
                                                        if _is_above_or_at:
                                                            for _kv in (
                                                                _r_snap.get("uid"),
                                                                _r_snap.get("qid"),
                                                                _r_snap.get("frameId"),
                                                                _r_snap.get("scanUid"),
                                                            ):
                                                                if _kv:
                                                                    pre_cutoff_dom_keys.add(str(_kv))
                                                                    pre_cutoff_dom_keys.add(f"id:{_kv}")
                                                            for _usrc in (_r_snap.get("imgSrcs") or []):
                                                                if _usrc and not _usrc.startswith("data:"):
                                                                    duplicate_img_urls.add(_usrc)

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
                                                            "_is_cutoff_skip": True,
                                                            "raw_text": pre_text,
                                                            "sender": snap.get("sender") or "Thành viên nhóm",
                                                            "_msg_time": b_time,
                                                            "_bubble_index": 0,
                                                            "_bubble_key": bubble_key,
                                                            "_scan_uid": scan_uid,
                                                        }
                                                    )
                                                for _kv_self in (snap.get("uid"), snap.get("qid"), snap.get("frameId"), scan_uid, bubble_key):
                                                    if _kv_self:
                                                        pre_cutoff_dom_keys.add(str(_kv_self))
                                                        pre_cutoff_dom_keys.add(f"id:{_kv_self}")
                                                for _usrc_self in (img_srcs or []):
                                                    if _usrc_self and not _usrc_self.startswith("data:"):
                                                        duplicate_img_urls.add(_usrc_self)

                                                # Khi có epoch_b_time xác thực tới mili-giây từ DOM/IndexedDB -> dừng NGAY đúng tại mốc cũ, không trượt sâu thêm.
                                                if epoch_b_time is not None:
                                                    _mark_above_cutoff_dom()
                                                    _log_scan_trace(
                                                        f"  [STOP_CUTOFF] group='{group_name}' reason=exact_epoch_cutoff key={bubble_key} b_time={b_time} epoch={epoch_b_time} since_cutoff={exact_since_cutoff}"
                                                    )
                                                    reached_since_time = True
                                                    break

                                                if existing_hashes and bubble_key not in existing_checked_keys:
                                                    chk_txt = (non_quote_text or pre_text).strip()
                                                    if (
                                                        len(chk_txt) >= 15
                                                        and not is_ignorable_message(chk_txt)
                                                        and not _is_image_attachment_metadata(chk_txt)
                                                        and self._is_room_listing_candidate(chk_txt)
                                                    ):
                                                        existing_checked_keys.add(bubble_key)
                                                        if compute_hash(chk_txt, group_name) in existing_hashes:
                                                            consecutive_existing_in_scroll += 1
                                                            if consecutive_existing_in_scroll + unknown_time_existing_streak >= 5:
                                                                _mark_above_cutoff_dom()
                                                                _log_scan_trace(
                                                                    f"  [STOP_CUTOFF] group='{group_name}' reason=existing_hashes_under_cutoff key={bubble_key} b_time={b_time} since_cutoff={effective_cutoff} streak={consecutive_existing_in_scroll + unknown_time_existing_streak}"
                                                                )
                                                                _safe_print(
                                                                    f"[Zalo] Nhóm '{group_name}': Gặp {consecutive_existing_in_scroll + unknown_time_existing_streak} tin phòng liên tiếp đã quét ở lần trước, dừng cuộn."
                                                                )
                                                                reached_since_time = True
                                                                break
                                                if is_reliable_time and bubble_key not in cutoff_checked_keys:
                                                    cutoff_checked_keys.add(bubble_key)
                                                    older_timed_streak += 1
                                                required_streak = 2 if dom_time_str else 3
                                                if older_timed_streak >= required_streak:
                                                    _mark_above_cutoff_dom()
                                                    _log_scan_trace(
                                                        f"  [STOP_CUTOFF] group='{group_name}' reason=older_timed_streak key={bubble_key} b_time={b_time} epoch={epoch_b_time} since_cutoff={effective_cutoff} streak={older_timed_streak}/{required_streak}"
                                                    )
                                                    reached_since_time = True
                                                    break
                                                _log_scan_trace(
                                                    f"  bubble key={bubble_key} type=cutoff_skip time={b_time.strftime('%H:%M:%S') if b_time else 'no_time'} imgs=0 text={' '.join(pre_text.splitlines())[:60]!r}"
                                                )
                                                continue
                                        elif b_time is not None and is_reliable_time and bubble_key not in seen_bubble_keys and bubble_key not in cutoff_checked_keys:
                                            cutoff_checked_keys.add(bubble_key)
                                            older_timed_streak = 0

                                    if bubble_key in seen_bubble_keys:
                                        skipped_already_seen += 1
                                        continue

                                    idb_origin_type = str((idb_record or {}).get("originMsgType") or "").casefold()
                                    is_media_from_idb = idb_origin_type in ("chat.photo", "chat.video", "chat.gif")
                                    is_sticker_from_idb = idb_origin_type == "chat.sticker"
                                    is_unmounted_shell = (
                                        use_dom_snapshot
                                        and str(snap.get("uid") or "").startswith("bb_msg_id_")
                                        and not snap.get("qid")
                                        and not pre_text.strip()
                                        and not snap.get("hasMedia")
                                        and int(snap.get("albumTileCount") or 0) == 0
                                        and not snap.get("hasSticker")
                                        and not is_media_from_idb
                                        and not is_sticker_from_idb
                                    )
                                    if is_unmounted_shell and unmounted_seen_counts.get(bubble_key, 0) < 2:
                                        unmounted_seen_counts[bubble_key] = unmounted_seen_counts.get(bubble_key, 0) + 1
                                        skipped_out_of_band += 1
                                        _log_scan_trace(f"  [defer_unmounted] group='{group_name}' key={bubble_key} attempt={unmounted_seen_counts[bubble_key]}")
                                        continue

                                    if use_dom_snapshot:
                                        top_anchor_info = {
                                            "uid": str(snap.get("uid") or ""),
                                            "qid": str(snap.get("qid") or ""),
                                            "scanUid": str(snap.get("scanUid") or ""),
                                            "docBottom": snap.get("docBottom"),
                                        }

                                    if epoch_b_time is not None:
                                        cur_ms = int(epoch_b_time.timestamp() * 1000)
                                        processed_epoch_ms_set.add(cur_ms)
                                        if min_processed_epoch_ms is not None and cur_ms < min_processed_epoch_ms - 45000:
                                            idb_ts_list = idb_meta.get("msg_timestamps") or []
                                            missed_ts = [
                                                t for t in idb_ts_list
                                                if cur_ms < t < min_processed_epoch_ms and t not in processed_epoch_ms_set
                                            ]
                                            if missed_ts:
                                                _log_scan_trace(
                                                    f"  [TIME_GAP] group='{group_name}' cur_ms={cur_ms} min_ms={min_processed_epoch_ms} missed_in_idb={len(missed_ts)}"
                                                )
                                                step_gap_detected = True
                                        if min_processed_epoch_ms is None or cur_ms < min_processed_epoch_ms:
                                            min_processed_epoch_ms = cur_ms

                                    seen_bubble_keys.add(bubble_key)
                                    total_seen_bubbles += 1
                                    new_unseen_in_step += 1

                                    if on_progress:
                                        on_progress(
                                            group_name,
                                            total_seen_bubbles,
                                            max(total_seen_bubbles, len(curr_bubbles)),
                                        )

                                    need_expand_check = (not use_dom_snapshot) or bool(snap.get("hasExpandBtn"))
                                    need_media_scan = (not use_dom_snapshot) or bool(snap.get("hasMedia")) or (is_media_from_idb and not is_sticker_from_idb)

                                    active_bubble = bubble
                                    if (need_expand_check or need_media_scan) and use_dom_snapshot:
                                        pinned = None
                                        snap_uid_val = str(snap.get("uid") or "")
                                        snap_qid_val = str(snap.get("qid") or "")
                                        snap_frame_val = str(snap.get("frameId") or "")
                                        if snap_uid_val.startswith(("bb_msg_id_", "msg_", "message-frame_")):
                                            id_loc = page.locator(f'#{snap_uid_val}').first
                                            if id_loc.count() > 0:
                                                pinned = id_loc
                                        if pinned is None and snap_qid_val:
                                            qid_loc = page.locator(f'[data-qid="{snap_qid_val}"]').first
                                            if qid_loc.count() > 0:
                                                pinned = qid_loc
                                        if pinned is None and snap_frame_val:
                                            frm_loc = page.locator(f'#{snap_frame_val}').first
                                            if frm_loc.count() > 0:
                                                pinned = frm_loc
                                        if pinned is None and scan_uid:
                                            suid_loc = page.locator(f'[data-zalo-scan-uid="{scan_uid}"]').first
                                            if suid_loc.count() > 0:
                                                pinned = suid_loc
                                        if pinned is not None:
                                            active_bubble = pinned
                                        elif active_bubble is None or hasattr(bubble, "wait_for"):
                                            # Node bị virtual scroll gỡ khỏi DOM trước khi đọc -> bỏ khỏi seen_bubble_keys để bước sau quét lại
                                            seen_bubble_keys.discard(bubble_key)
                                            continue
                                    if active_bubble is None:
                                        seen_bubble_keys.discard(bubble_key)
                                        continue

                                    has_expanded = False
                                    skip_scroll_into_view = bool(
                                        use_dom_snapshot
                                        and snap.get("inViewport")
                                        and snap.get("allImgsReady")
                                        and not need_expand_check
                                    )
                                    if (need_expand_check or need_media_scan) and not skip_scroll_into_view:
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
                                        try:
                                            expanded_non_quote = active_bubble.evaluate(
                                                r"""(el) => {
                                                    const quoteSel = '[class*="quote"], .quote-banner, .quote-content, [data-component*="quote"]';
                                                    if (!el.querySelector(quoteSel)) return (el.innerText || '').trim();
                                                    const parts = [];
                                                    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT, null);
                                                    let n;
                                                    while ((n = walker.nextNode())) {
                                                        const p = n.parentElement;
                                                        if (p && p.closest(quoteSel)) continue;
                                                        const t = (n.nodeValue || '').trim();
                                                        if (t) parts.push(t);
                                                    }
                                                    return parts.join('\n');
                                                }"""
                                            )
                                        except Exception:
                                            expanded_non_quote = ""
                                        text = (expanded_non_quote or active_bubble.inner_text(timeout=3000)).strip()
                                    elif not use_dom_snapshot and need_media_scan:
                                        # Trong fallback không có snapshot, đọc lại inner_text sau scroll để tránh lệch DOM
                                        post_text = active_bubble.inner_text().strip()
                                        text = post_text or pre_text
                                    else:
                                        text = non_quote_text or pre_text
                                    idb_from_uid = str((idb_record or {}).get("fromUid") or "").strip()
                                    sender_uid = self._extract_dom_sender_uid(
                                        snap.get("senderUid"),
                                        idb_from_uid,
                                        snap.get("uid"),
                                        snap.get("qid"),
                                    )
                                    sender_name = snap.get("sender") or sender_uid or "Thành viên nhóm"

                                    cli_msg_id = str((idb_record or {}).get("cliMsgId") or "").strip()
                                    if not cli_msg_id:
                                        for _tok in (snap.get("uid"), snap.get("qid"), snap.get("frameId")):
                                            _m_cli = re.search(r"(?:bb_msg_id_|message-frame_|^|_)(\d{13})(?:\D|$)", str(_tok or ""))
                                            if _m_cli:
                                                cli_msg_id = _m_cli.group(1)
                                                break

                                    is_text_candidate = (
                                        len(text) >= 15
                                        and not is_ignorable_message(text)
                                        and not _is_image_attachment_metadata(text)
                                        and self._is_room_listing_candidate(text)
                                    )

                                    is_same_cli_msg = bool(
                                        cli_msg_id and existing_cli_msg_ids and cli_msg_id in existing_cli_msg_ids
                                    )
                                    has_existing_content_hash = bool(
                                        existing_hashes and compute_hash(text, group_name) in existing_hashes
                                    )
                                    repost_cutoff = (
                                        exact_since_cutoff if epoch_b_time is not None else minute_since_cutoff
                                    )
                                    is_repost_after_cutoff = bool(
                                        not is_same_cli_msg
                                        and has_existing_content_hash
                                        and b_time is not None
                                        and repost_cutoff is not None
                                        and b_time >= repost_cutoff
                                    )
                                    is_duplicate_hash = bool(
                                        is_text_candidate
                                        and (
                                            is_same_cli_msg
                                            or (has_existing_content_hash and not is_repost_after_cutoff)
                                        )
                                    )

                                    if is_text_candidate and existing_hashes and bubble_key not in existing_checked_keys:
                                        existing_checked_keys.add(bubble_key)
                                        if is_duplicate_hash:
                                            if repost_cutoff is None or (b_time is not None and b_time < repost_cutoff):
                                                consecutive_existing_in_scroll += 1
                                                unknown_time_existing_streak = 0
                                            elif b_time is None:
                                                unknown_time_existing_streak += 1
                                            else:
                                                consecutive_existing_in_scroll = 0
                                                unknown_time_existing_streak = 0
                                        else:
                                            consecutive_existing_in_scroll = 0
                                            unknown_time_existing_streak = 0

                                    if is_duplicate_hash:
                                        duplicate_img_urls.update(
                                            u for u in img_srcs
                                            if u and not u.startswith(("data:", "blob:")) and "R0lGODlhAQAB" not in u
                                        )
                                        scanned_bubble_keys_with_media.add(bubble_key)
                                        if scan_uid:
                                            scanned_bubble_keys_with_media.add(scan_uid)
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
                                                "sender_uid": sender_uid,
                                                "msg_time": b_time,
                                            }
                                        )
                                        group_messages.append(
                                            {
                                                "_is_boundary_only": True,
                                                "_is_duplicate_listing": True,
                                                "raw_text": text,
                                                "sender": sender_name,
                                                "_sender_uid": sender_uid,
                                                "_msg_time": b_time,
                                                "_bubble_index": 0,
                                                "_bubble_key": bubble_key,
                                                "_scan_uid": scan_uid,
                                            }
                                        )
                                        _log_scan_trace(
                                            f"  bubble key={bubble_key} type=duplicate_hash time={b_time.strftime('%H:%M:%S') if b_time else 'no_time'} imgs=0 text={' '.join(text.splitlines())[:60]!r}"
                                        )
                                        if consecutive_existing_in_scroll + unknown_time_existing_streak >= 5:
                                            _log_scan_trace(
                                                f"  [STOP_CUTOFF] group='{group_name}' reason=duplicate_hash_streak key={bubble_key} b_time={b_time} since_cutoff={repost_cutoff} streak={consecutive_existing_in_scroll + unknown_time_existing_streak}"
                                            )
                                            _safe_print(
                                                f"[Zalo] Nhóm '{group_name}': Gặp {consecutive_existing_in_scroll + unknown_time_existing_streak} tin phòng liên tiếp đã quét ở lần trước, dừng cuộn."
                                            )
                                            reached_since_time = True
                                            break
                                        continue

                                    # Tối ưu tốc độ cho nhóm gửi ảnh TRƯỚC bài chữ (vd 3m home): nếu chùm ảnh rời nằm ngay trên
                                    # bài đăng đã tồn tại trong DB (_is_duplicate_listing) của cùng người gửi -> bỏ qua tải ảnh & Photo Viewer.
                                    if (
                                        is_preceding_group
                                        and need_media_scan
                                        and not is_text_candidate
                                        and not self._is_boundary_non_candidate(text)
                                    ):
                                        _owner_below = next(
                                            (
                                                _m for _m in reversed(group_messages)
                                                if not _m.get("_is_sender_marker") and not _m.get("_is_duplicate_media")
                                            ),
                                            None,
                                        )
                                        _cur_media_meta = {
                                            "sender": sender_name,
                                            "_sender_uid": sender_uid,
                                            "_msg_time": b_time,
                                            "raw_text": text,
                                        }
                                        if (
                                            _owner_below is not None
                                            and _owner_below.get("_is_duplicate_listing")
                                            and _is_sender_compatible(_owner_below, _cur_media_meta)
                                            and _is_time_compatible(_owner_below, _cur_media_meta, direction="preceding")
                                        ):
                                            duplicate_img_urls.update(
                                                u for u in img_srcs
                                                if u and not u.startswith("data:") and "R0lGODlhAQAB" not in u
                                            )
                                            scanned_bubble_keys_with_media.add(bubble_key)
                                            if scan_uid:
                                                scanned_bubble_keys_with_media.add(scan_uid)
                                            for _ebk in (snap.get("uid"), snap.get("qid"), snap.get("frameId")):
                                                if _ebk:
                                                    scanned_bubble_keys_with_media.add(str(_ebk))
                                                    scanned_bubble_keys_with_media.add(f"id:{_ebk}")
                                            bubble_records.append(
                                                {
                                                    "bubble_index": 0,
                                                    "bubble_key": bubble_key,
                                                    "scan_uid": scan_uid,
                                                    "raw_text": text,
                                                    "is_text_candidate": False,
                                                    "is_duplicate": True,
                                                    "is_boundary_only": True,
                                                    "sender": sender_name,
                                                    "sender_uid": sender_uid,
                                                    "msg_time": b_time,
                                                }
                                            )
                                            group_messages.append(
                                                {
                                                    "_is_boundary_only": True,
                                                    "_is_duplicate_media": True,
                                                    "raw_text": text,
                                                    "sender": sender_name,
                                                    "_sender_uid": sender_uid,
                                                    "_msg_time": b_time,
                                                    "_bubble_index": 0,
                                                    "_bubble_key": bubble_key,
                                                    "_scan_uid": scan_uid,
                                                }
                                            )
                                            _log_scan_trace(f"  [skip_dup_media_preceding] group='{group_name}' key={bubble_key}")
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
                                                                    return !s.includes('ava-talk.zadn.vn') && !s.includes('ava-grp-talk.zadn.vn') && !s.includes('iconlike') && !cls.includes('react-icon');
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
                                            video_count = int(snap.get("videoCount") or 0) if use_dom_snapshot else 0
                                            album_tile_cnt_for_viewer = int(snap.get("albumTileCount") or 0) if use_dom_snapshot else 0
                                            if has_plus_overlay:
                                                if plus_count > 0:
                                                    expected_album_count = min(
                                                        max_room_imgs,
                                                        (max(1, len(images) - 1) + plus_count)
                                                        if len(images) >= 2
                                                        else (len(images) + plus_count),
                                                    )
                                                else:
                                                    expected_album_count = max_room_imgs
                                            else:
                                                expected_album_count = min(
                                                    max_room_imgs,
                                                    max(len(images), album_tile_cnt_for_viewer),
                                                )
                                            own_hashes = {
                                                _h
                                                for _im in images
                                                for _h in (
                                                    _image_content_hash(_im)
                                                    or (Path(_im["path"]).stem if _im.get("path") else None),
                                                )
                                                if _h
                                            }
                                            all_previews_already_saved = bool(
                                                not has_plus_overlay
                                                and images
                                                and own_hashes
                                                and len(own_hashes) == len(images)
                                                and own_hashes.issubset(existing_room_img_hashes)
                                            )
                                            should_open_viewer = (
                                                not all_previews_already_saved
                                                and (
                                                    (has_plus_overlay and (len(images) + video_count) < expected_album_count)
                                                    or (use_hd_viewer and len(images) > 0)
                                                )
                                            )
                                            if should_open_viewer:
                                                deferred_viewer_tasks.append(
                                                    {
                                                        "bubble": active_bubble,
                                                        "snap_uid": str(snap.get("uid") or ""),
                                                        "snap_qid": str(snap.get("qid") or ""),
                                                        "snap_frame": str(snap.get("frameId") or ""),
                                                        "scan_uid": scan_uid,
                                                        "bubble_key": bubble_key,
                                                        "album_tile_count": album_tile_cnt_for_viewer,
                                                        "text": text,
                                                        "plus_count": plus_count,
                                                        "video_count": video_count,
                                                        "expected_album_count": expected_album_count,
                                                        "own_bubble_hashes": own_hashes,
                                                        "target_msg": None,
                                                        "images": images,
                                                        "image_errors": image_errors,
                                                    }
                                                )
                                        except Exception:
                                            pass
                                    else:
                                        images, image_errors = [], []
                                    album_tile_count = int(snap.get("albumTileCount") or 0) if use_dom_snapshot else 0
                                    effective_tile_target = min(album_tile_count, max_room_imgs) if album_tile_count > 0 else 0
                                    if (images or image_errors) and not image_errors and (effective_tile_target == 0 or len(images) >= effective_tile_target):
                                        scanned_bubble_keys_with_media.add(bubble_key)
                                        if scan_uid:
                                            scanned_bubble_keys_with_media.add(scan_uid)
                                        for _extra_bk in (snap.get("uid"), snap.get("qid"), snap.get("frameId")):
                                            if _extra_bk:
                                                scanned_bubble_keys_with_media.add(str(_extra_bk))
                                                scanned_bubble_keys_with_media.add(f"id:{_extra_bk}")
                                    elif need_media_scan and (effective_tile_target > len(images) or image_errors or (not is_text_candidate and not images)):
                                        incomplete_media_keys.add(bubble_key)

                                    if _is_chat_page_transcript(text):
                                        _log_scan_trace(
                                            f"  bubble key={bubble_key} type=transcript_skip time={b_time.strftime('%H:%M:%S') if b_time else 'no_time'} imgs={len(images)} text={' '.join(text.splitlines())[:60]!r}"
                                        )
                                        if images or image_errors:
                                            ambiguous_container_messages.append(
                                                {
                                                    "raw_text": text,
                                                    "images": images,
                                                    "image_errors": image_errors,
                                                }
                                            )
                                        continue

                                    for _saved_im in images:
                                        _ih = _image_content_hash(_saved_im) or (Path(_saved_im["path"]).stem if _saved_im.get("path") else None)
                                        if _ih:
                                            viewer_seen_img_hashes.add(_ih)

                                    if is_text_candidate and not self._is_room_listing_candidate(text):
                                        is_text_candidate = False

                                    is_sticker_sep = (
                                        (bool(snap.get("hasSticker")) or is_sticker_from_idb)
                                        and not is_text_candidate
                                        and not images
                                        and not image_errors
                                    )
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
                                    _b_snip = " ".join(text.splitlines())[:60]
                                    _b_tstr = b_time.strftime("%H:%M:%S") if b_time else "no_time"
                                    if is_boundary or is_sticker_sep:
                                        _cls_tag = "sticker" if is_sticker_sep else "boundary"
                                        _log_scan_trace(f"  bubble key={bubble_key} type={_cls_tag} time={_b_tstr} imgs=0 text={_b_snip!r}")
                                        group_messages.append(
                                            {
                                                "_is_boundary_only": is_boundary,
                                                "_is_sticker_separator": is_sticker_sep,
                                                "raw_text": text,
                                                "sender": sender_name,
                                                "_sender_uid": sender_uid,
                                                "_grouped_with_prev": bool(snap.get("groupedWithPrev")),
                                                "_msg_time": b_time,
                                                "_bubble_index": 0,
                                                "_bubble_key": bubble_key,
                                                "_scan_uid": scan_uid,
                                            }
                                        )
                                        continue
                                    if not is_text_candidate and not images and not image_errors:
                                        if _normalize_message_text(sender_name) not in {"", "thành viên nhóm", "zalo", "người dùng"}:
                                            _log_scan_trace(f"  bubble key={bubble_key} type=sender_marker time={_b_tstr} imgs=0 text={_b_snip!r}")
                                            group_messages.append(
                                                {
                                                    "_is_sender_marker": True,
                                                    "raw_text": text,
                                                    "sender": sender_name,
                                                    "_sender_uid": sender_uid,
                                                    "_grouped_with_prev": bool(snap.get("groupedWithPrev")),
                                                    "_msg_time": b_time,
                                                    "_bubble_index": 0,
                                                    "_bubble_key": bubble_key,
                                                    "_scan_uid": scan_uid,
                                                }
                                            )
                                        else:
                                            _log_scan_trace(f"  bubble key={bubble_key} type=ignored_non_candidate time={_b_tstr} imgs=0 text={_b_snip!r}")
                                        continue

                                    _cls_tag = "text_candidate" if is_text_candidate else "media"
                                    _log_scan_trace(f"  bubble key={bubble_key} type={_cls_tag} time={_b_tstr} imgs={len(images)} text={_b_snip!r}")
                                    message = {
                                        "group_name": group_name,
                                        "sender": sender_name,
                                        "_sender_uid": sender_uid,
                                        "_grouped_with_prev": bool(snap.get("groupedWithPrev")),
                                        "raw_text": text,
                                        "images": images,
                                        "image_errors": image_errors,
                                        "cli_msg_id": cli_msg_id,
                                        "_is_repost": is_repost_after_cutoff,
                                        "_is_text_candidate": is_text_candidate,
                                        "_is_preceding_grace_media": is_preceding_grace_media,
                                        "_preceding_grace_owner": is_preceding_grace_media,
                                        "_msg_time": b_time,
                                        "_bubble_index": 0,
                                        "_bubble_key": bubble_key,
                                        "_scan_uid": scan_uid,
                                    }
                                    if deferred_viewer_tasks and deferred_viewer_tasks[-1].get("bubble_key") == bubble_key:
                                        deferred_viewer_tasks[-1]["target_msg"] = message
                                    group_messages.append(message)
                                except Exception as b_err:
                                    if current_bubble_key:
                                        seen_bubble_keys.discard(current_bubble_key)
                                    _safe_print(f"[Zalo] Bỏ qua tạm bubble lỗi ở bước cuộn ({b_err})")
                                    continue

                            # Xử lý các album +N sau khi đã đọc xong toàn bộ bubble trong màn hình hiện tại
                            for vtask in deferred_viewer_tasks:
                                try:
                                    # Tối ưu tốc độ cho nhóm gửi ảnh SAU bài chữ: nếu chùm ảnh rời nằm ngay dưới
                                    # một bài đăng đã tồn tại trong DB (_is_duplicate_listing) của cùng người gửi -> bỏ qua mở Photo Viewer.
                                    v_tmsg = vtask.get("target_msg")
                                    if (
                                        not is_preceding_group
                                        and isinstance(v_tmsg, dict)
                                        and not v_tmsg.get("_is_text_candidate")
                                    ):
                                        _t_pos = next((_i for _i, _m in enumerate(group_messages) if _m is v_tmsg), None)
                                        if _t_pos is not None:
                                            _dup_owner_above = None
                                            for _upper_m in group_messages[_t_pos + 1:]:
                                                if _upper_m.get("_is_sender_marker"):
                                                    continue
                                                if _upper_m.get("_is_duplicate_listing"):
                                                    if _is_sender_compatible(_upper_m, v_tmsg) and _is_time_compatible(
                                                        _upper_m, v_tmsg, direction="following"
                                                    ):
                                                        _dup_owner_above = _upper_m
                                                    break
                                                if (
                                                    _upper_m.get("_is_text_candidate")
                                                    or _upper_m.get("_is_boundary_only")
                                                    or _upper_m.get("_is_sticker_separator")
                                                ):
                                                    break
                                                # Bubble ảnh trung gian giữa v_tmsg và bài chữ phía trên phải cùng người gửi
                                                if not _is_sender_compatible(_upper_m, v_tmsg):
                                                    break
                                            if _dup_owner_above is not None:
                                                for _old_im in (v_tmsg.get("images") or []):
                                                    for _uk in ("url", "source_url"):
                                                        if isinstance(_old_im, dict) and _old_im.get(_uk):
                                                            duplicate_img_urls.add(_old_im[_uk])
                                                v_tmsg["images"] = []
                                                v_tmsg["image_errors"] = []
                                                v_tmsg["_is_boundary_only"] = True
                                                v_tmsg["_is_duplicate_media"] = True
                                                _vbk = vtask.get("bubble_key")
                                                if _vbk:
                                                    scanned_bubble_keys_with_media.add(_vbk)
                                                    pre_cutoff_dom_keys.add(_vbk)
                                                    incomplete_media_keys.discard(_vbk)
                                                if vtask.get("scan_uid"):
                                                    scanned_bubble_keys_with_media.add(vtask["scan_uid"])
                                                    pre_cutoff_dom_keys.add(vtask["scan_uid"])
                                                for _evk in (vtask.get("snap_uid"), vtask.get("snap_qid"), vtask.get("snap_frame")):
                                                    if _evk:
                                                        scanned_bubble_keys_with_media.add(str(_evk))
                                                        scanned_bubble_keys_with_media.add(f"id:{_evk}")
                                                        pre_cutoff_dom_keys.add(str(_evk))
                                                        pre_cutoff_dom_keys.add(f"id:{_evk}")
                                                _log_scan_trace(f"  [skip_viewer_dup_following] group='{group_name}' key={_vbk}")
                                                continue
                                    v_bubble = None
                                    if use_dom_snapshot:
                                        v_uid = vtask.get("snap_uid") or ""
                                        v_qid = vtask.get("snap_qid") or ""
                                        v_frm = vtask.get("snap_frame") or ""
                                        v_suid = vtask.get("scan_uid") or ""
                                        if v_uid.startswith(("bb_msg_id_", "msg_", "message-frame_")):
                                            loc = page.locator(f"#{v_uid}").first
                                            if loc.count() > 0:
                                                v_bubble = loc
                                        if v_bubble is None and v_qid:
                                            loc = page.locator(f'[data-qid="{v_qid}"]').first
                                            if loc.count() > 0:
                                                v_bubble = loc
                                        if v_bubble is None and v_frm:
                                            loc = page.locator(f"#{v_frm}").first
                                            if loc.count() > 0:
                                                v_bubble = loc
                                        if v_bubble is None and v_suid:
                                            loc = page.locator(f'[data-zalo-scan-uid="{v_suid}"]').first
                                            if loc.count() > 0:
                                                v_bubble = loc
                                    if v_bubble is None:
                                        v_bubble = vtask.get("bubble")
                                    if v_bubble is None:
                                        continue
                                    v_images = vtask["images"]
                                    v_errors = vtask["image_errors"]
                                    v_text = vtask["text"]
                                    v_video = vtask["video_count"]
                                    v_expected = vtask["expected_album_count"]
                                    v_own_hashes = vtask.get("own_bubble_hashes") or set()
                                    original_fallback = list(v_images)
                                    hd_images, hd_errs = self._capture_viewer_hd_images(
                                        page=page,
                                        v_bubble=v_bubble,
                                        group_name=group_name,
                                        v_text=v_text,
                                        expected_count=v_expected,
                                        video_count=v_video,
                                        max_room_imgs=max_room_imgs,
                                        viewer_seen_img_hashes=viewer_seen_img_hashes,
                                        own_bubble_hashes=v_own_hashes,
                                        top_anchor_info=top_anchor_info,
                                    )
                                    if hd_errs:
                                        v_errors.extend(hd_errs)
                                    if hd_images:
                                        merged_imgs = list(hd_images)
                                        if len(merged_imgs) < len(original_fallback):
                                            has_visual_sigs = any(
                                                _image_visual_signature(im) is not None
                                                for im in merged_imgs
                                            )
                                            fallback_pool = (
                                                original_fallback
                                                if has_visual_sigs
                                                else original_fallback[len(hd_images):]
                                            )
                                            seen_paths = {im.get("path") for im in merged_imgs if im.get("path")}
                                            seen_hashes = {
                                                _h
                                                for im in merged_imgs
                                                for _h in (
                                                    _image_content_hash(im)
                                                    or (Path(im["path"]).stem if im.get("path") else None),
                                                )
                                                if _h
                                            }
                                            for fb_img in fallback_pool:
                                                fb_path = fb_img.get("path")
                                                fb_hash = _image_content_hash(fb_img) or (
                                                    Path(fb_path).stem if fb_path else None
                                                )
                                                if (fb_path and fb_path in seen_paths) or (
                                                    fb_hash and fb_hash in seen_hashes
                                                ):
                                                    continue
                                                merged_imgs.append(fb_img)
                                                if fb_path:
                                                    seen_paths.add(fb_path)
                                                if fb_hash:
                                                    seen_hashes.add(fb_hash)
                                        v_images[:] = _dedupe_images(
                                            merged_imgs, max_images=max_room_imgs
                                        )
                                        kept_paths = {im.get("path") for im in v_images if im.get("path")}
                                        kept_urls = {
                                            u
                                            for im in v_images
                                            for u in (im.get("url"), im.get("source_url"))
                                            if u
                                        }
                                        for fb_img in original_fallback:
                                            fb_path = fb_img.get("path")
                                            fb_url = fb_img.get("url")
                                            fb_src = fb_img.get("source_url")
                                            if (
                                                (fb_path and fb_path in kept_paths)
                                                or (fb_url and fb_url in kept_urls)
                                                or (fb_src and fb_src in kept_urls)
                                            ):
                                                continue
                                            if fb_url:
                                                replaced_fallback_urls.add(fb_url)
                                            if fb_src:
                                                replaced_fallback_urls.add(fb_src)
                                            fb_hash = _image_content_hash(fb_img)
                                            if fb_hash:
                                                replaced_fallback_hashes.add(fb_hash)
                                            if fb_path:
                                                replaced_fallback_hashes.add(Path(fb_path).stem)
                                        for _h_img in hd_images:
                                            _hh = _image_content_hash(_h_img) or (
                                                Path(_h_img["path"]).stem if _h_img.get("path") else None
                                            )
                                            if _hh:
                                                viewer_seen_img_hashes.add(_hh)
                                    v_bkey = vtask["bubble_key"]
                                    v_tile_cnt = vtask["album_tile_count"]
                                    v_tile_target = min(v_tile_cnt, max_room_imgs) if v_tile_cnt > 0 else 0
                                    if (v_images or v_errors) and not v_errors and (
                                        v_tile_target == 0
                                        or len(v_images) >= v_tile_target
                                        or (hd_images and len(v_images) >= len(original_fallback))
                                    ):
                                        scanned_bubble_keys_with_media.add(v_bkey)
                                        incomplete_media_keys.discard(v_bkey)
                                        if vtask.get("scan_uid"):
                                            scanned_bubble_keys_with_media.add(vtask["scan_uid"])
                                        for _extra_vk in (vtask.get("snap_uid"), vtask.get("snap_qid"), vtask.get("snap_frame")):
                                            if _extra_vk:
                                                scanned_bubble_keys_with_media.add(str(_extra_vk))
                                                scanned_bubble_keys_with_media.add(f"id:{_extra_vk}")
                                except Exception:
                                    pass

                            _log_scan_trace(
                                f"step={_scroll_step} group='{group_name}' "
                                f"st={step_anchor_scroll.get('scrollTop') if isinstance(step_anchor_scroll, dict) else '?'} "
                                f"sh={step_anchor_scroll.get('scrollHeight') if isinstance(step_anchor_scroll, dict) else '?'} "
                                f"ch={step_anchor_scroll.get('clientHeight') if isinstance(step_anchor_scroll, dict) else '?'} "
                                f"snap={len(dom_snapshot)} new={new_unseen_in_step} "
                                f"skipped_seen={skipped_already_seen} out_band={skipped_out_of_band} "
                                f"viewer_tasks={len(deferred_viewer_tasks)} gap={step_gap_detected}"
                            )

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
                                _log_scan_trace(f"  [STOP_LOOP] group='{group_name}' reason=reached_since_time step={_scroll_step}")
                                break
                            if _scroll_step >= scroll_attempts:
                                _log_scan_trace(f"  [STOP_LOOP] group='{group_name}' reason=max_scroll_attempts step={_scroll_step}/{scroll_attempts}")
                                break
                            if group_since_time is None and total_seen_bubbles >= bubble_context_limit:
                                _log_scan_trace(f"  [STOP_LOOP] group='{group_name}' reason=bubble_context_limit total={total_seen_bubbles}/{bubble_context_limit}")
                                break

                            # Cuộn lên neo theo phần tử trên cùng đã xử lý (anchor), chặn nhảy quá vùng quét inScanBand
                            scroll_res = None
                            anchor_st_val = (
                                float(step_anchor_scroll.get("scrollTop"))
                                if isinstance(step_anchor_scroll, dict) and isinstance(step_anchor_scroll.get("scrollTop"), (int, float))
                                else None
                            )
                            anchor_sh_val = (
                                float(step_anchor_scroll.get("scrollHeight"))
                                if isinstance(step_anchor_scroll, dict) and isinstance(step_anchor_scroll.get("scrollHeight"), (int, float))
                                else None
                            )
                            try:
                                if step_gap_detected and gap_retry_count < 2:
                                    gap_retry_count += 1
                                    scroll_res = page.evaluate(
                                        f"""/* anchorTop */ () => {{
                                            {_FIND_SCROLL_CONTAINER_JS}
                                            const el = _findChatScrollEl();
                                            if (!el) return null;
                                            const before = el.scrollTop;
                                            const halfBack = Math.max(240, Math.floor((el.clientHeight || 800) * 0.45));
                                            el.scrollTop = Math.min(el.scrollHeight, before + halfBack);
                                            return {{ before, after: el.scrollTop, step: -halfBack }};
                                        }}"""
                                    )
                                else:
                                    scroll_res = page.evaluate(
                                        f"""/* anchorTop */ (args) => {{
                                            const anc = (args && args.anc) ? args.anc : args;
                                            const anchorSt = (args && typeof args.anchorSt === 'number') ? args.anchorSt : null;
                                            const anchorSh = (args && typeof args.anchorSh === 'number') ? args.anchorSh : null;
                                            {_FIND_SCROLL_CONTAINER_JS}
                                            const el = _findChatScrollEl();
                                            if (!el) return null;
                                            const before = el.scrollTop;
                                            const ch = el.clientHeight || 800;
                                            const curSh = el.scrollHeight || 0;
                                            const deltaSh = (anchorSh !== null && curSh > anchorSh) ? (curSh - anchorSh) : 0;
                                            // Bù phần chiều cao Zalo vừa prepend ở đỉnh để không giật scrollTop về tọa độ cũ
                                            const effectiveAnchorSt = (anchorSt !== null) ? (anchorSt + deltaSh) : null;
                                            const fallbackStep = Math.max(480, Math.floor(ch * 0.82));
                                            const maxJump = Math.max(600, Math.floor(ch * 1.10));
                                            const minAllowedTop = (effectiveAnchorSt !== null) ? Math.max(0, effectiveAnchorSt - maxJump) : 0;
                                            if (effectiveAnchorSt !== null && before <= minAllowedTop + 10) {{
                                                // scrollIntoView trong bước đã tự cuộn lên đủ xa -> giữ nguyên vị trí để không bỏ sót vùng quét
                                                return {{ before, after: before, step: 0, anchored: false, clamped: true }};
                                            }}
                                            let anchorEl = null;
                                            if (anc) {{
                                                if (anc.uid && (anc.uid.startsWith('bb_msg_id_') || anc.uid.startsWith('msg_') || anc.uid.startsWith('message-frame_'))) {{
                                                    anchorEl = document.getElementById(anc.uid);
                                                }}
                                                if (!anchorEl && anc.qid) anchorEl = document.querySelector(`[data-qid="${{anc.qid}}"]`);
                                                if (!anchorEl && anc.scanUid) anchorEl = document.querySelector(`[data-zalo-scan-uid="${{anc.scanUid}}"]`);
                                            }}
                                            if (anchorEl && typeof anchorEl.getBoundingClientRect === 'function') {{
                                                const aRect = anchorEl.getBoundingClientRect();
                                                const cRect = el.getBoundingClientRect();
                                                const aHeight = aRect.height || 0;
                                                if (aHeight > 0 && aHeight < ch * 0.85) {{
                                                    const relBottom = aRect.bottom - cRect.top;
                                                    const targetRelBottom = ch * 0.95;
                                                    const delta = relBottom - targetRelBottom;
                                                    if (delta < -40) {{
                                                        const clampedStep = Math.min(maxJump, Math.round(-delta));
                                                        const targetTop = Math.max(minAllowedTop, before - clampedStep);
                                                        el.scrollTop = targetTop;
                                                        return {{ before, after: el.scrollTop, step: Math.round(before - el.scrollTop), anchored: true }};
                                                    }}
                                                }}
                                            }}
                                            const baseTop = (effectiveAnchorSt !== null) ? Math.min(before, effectiveAnchorSt) : before;
                                            const targetTop = Math.max(minAllowedTop, baseTop - fallbackStep);
                                            el.scrollTop = targetTop;
                                            return {{ before, after: el.scrollTop, step: Math.round(before - el.scrollTop), anchored: false }};
                                        }}""",
                                        {"anc": top_anchor_info, "anchorSt": anchor_st_val, "anchorSh": anchor_sh_val},
                                    )
                                if isinstance(scroll_res, dict) and scroll_res.get("after") == scroll_res.get("before") and not scroll_res.get("clamped"):
                                    page.mouse.wheel(0, -550)
                            except Exception:
                                pass
                            _prev_sh_for_step = (
                                float(prev_step_scroll.get("scrollHeight") or 0)
                                if isinstance(prev_step_scroll, dict)
                                else 0.0
                            )
                            _cur_sh_for_step = (
                                float(step_anchor_scroll.get("scrollHeight") or 0)
                                if isinstance(step_anchor_scroll, dict)
                                else 0.0
                            )
                            _cur_st_after = (
                                float(scroll_res.get("after"))
                                if isinstance(scroll_res, dict) and isinstance(scroll_res.get("after"), (int, float))
                                else (anchor_st_val if anchor_st_val is not None else 999.0)
                            )
                            prev_step_scroll = step_anchor_scroll
                            if top_anchor_info:
                                prev_step_top_anchor = top_anchor_info
                            self._wait_page_ms(page, 260 if _cur_st_after > 200 else 350)
                            prev_step_keys = step_seen_keys
                            last_scroll_moved = (
                                isinstance(scroll_res, dict)
                                and (scroll_res.get("after") != scroll_res.get("before") or scroll_res.get("after", 0) > 2)
                            )
                            # Không trừ bước cuộn hiệu dụng ở nhịp đệm st=0 khi Zalo vừa prepend thêm lịch sử cũ
                            _is_prepend_wait_step = (
                                group_since_time is not None
                                and new_unseen_in_step == 0
                                and (anchor_st_val is not None and anchor_st_val <= 5)
                                and _cur_sh_for_step > _prev_sh_for_step
                            )
                            if not _is_prepend_wait_step:
                                _scroll_step += 1
                            try:
                                def _read_top_sig():
                                    sig_info = None
                                    try:
                                        sig_info = page.evaluate(
                                            f"""(sel) => {{
                                                {_FIND_SCROLL_CONTAINER_JS}
                                                const el = _findChatScrollEl();
                                                const nodes = Array.from(document.querySelectorAll(sel));
                                                let firstKey = '';
                                                let realCount = 0;
                                                for (const n of nodes) {{
                                                    if (n.classList && n.classList.contains('message-view') && n.querySelector('.chat-item, div[id^="msg_"], div[id^="bb_msg_id_"], .chat-message')) continue;
                                                    const cMsgs = n.querySelectorAll('div[id^="bb_msg_id_"], div[id^="msg_"]');
                                                    if (cMsgs.length > 1) continue;
                                                    realCount++;
                                                    if (!firstKey) {{
                                                        const q = n.getAttribute('data-qid') || '';
                                                        const rawDid = n.getAttribute('data-id') || '';
                                                        const validDid = (rawDid && !rawDid.startsWith('div_')) ? rawDid : '';
                                                        firstKey = n.id || q || validDid || n.getAttribute('data-zalo-scan-uid') || (n.innerText || '').trim().slice(0, 60);
                                                    }}
                                                }}
                                                return {{
                                                    count: realCount,
                                                    topKey: firstKey,
                                                    sh: el ? (el.scrollHeight || 0) : 0,
                                                    st: el ? (el.scrollTop || 0) : 0
                                                }};
                                            }}""",
                                            message_selector,
                                        )
                                    except Exception:
                                        sig_info = None
                                    if isinstance(sig_info, dict) and (sig_info.get("count", 0) > 0 or sig_info.get("sh", 0) > 0):
                                        return (sig_info.get("count", 0), sig_info.get("topKey", ""), sig_info.get("sh", 0), sig_info.get("st", 0))
                                    bubbles_now = message_locator.all()
                                    first_t = bubbles_now[0].inner_text().strip()[:80] if bubbles_now else ""
                                    return (len(bubbles_now), first_t, 0, 0)

                                cur_top_sig = _read_top_sig()
                                cur_top_key = cur_top_sig[1] if cur_top_sig else ""
                                is_same_view = (cur_top_sig == prev_top_real_key)
                                if is_same_view and not last_scroll_moved:
                                    # Chờ Zalo Web tải thêm tin nhắn cũ từ server khi mạng chậm
                                    loaded_more = False
                                    for _ in range(5):
                                        time.sleep(0.35)
                                        retry_sig = _read_top_sig()
                                        if retry_sig != cur_top_sig:
                                            cur_top_sig = retry_sig
                                            loaded_more = True
                                            break
                                    if not loaded_more:
                                        stagnant_scrolls += 1
                                        if stagnant_scrolls >= 4:
                                            reached_history_top = True
                                            _log_scan_trace(f"  [STOP_LOOP] group='{group_name}' reason=stagnant_scrolls_server step={_scroll_step} cur_top_sig={cur_top_sig}")
                                            break
                                    else:
                                        stagnant_scrolls = 0
                                elif new_unseen_in_step == 0 and is_same_view:
                                    stagnant_scrolls += 1
                                    if stagnant_scrolls >= 4:
                                        reached_history_top = True
                                        _log_scan_trace(f"  [STOP_LOOP] group='{group_name}' reason=stagnant_scrolls_view step={_scroll_step} cur_top_sig={cur_top_sig}")
                                        break
                                else:
                                    stagnant_scrolls = 0
                                prev_top_real_key = cur_top_sig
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
                        is_following_grp = not is_preceding_group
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
                                                const selfHasMsgId = !!(el.id && (el.id.startsWith('bb_msg_id_') || el.id.startsWith('msg_')));
                                                if (childMsgs.length > 1) return ['__SKIP__', '', '', '', '', false];
                                                if (!selfHasMsgId && el.classList && el.classList.contains('chat-item') && childMsgs.length === 1) return ['__SKIP__', '', '', '', '', false];
                                                const suid = el.getAttribute('data-zalo-scan-uid') || '';
                                                const qEl = el.querySelector('[data-qid]');
                                                const qid = el.getAttribute('data-qid') || (qEl ? qEl.getAttribute('data-qid') : '') || '';
                                                const rawDid = el.getAttribute('data-id') || '';
                                                const validDid = (rawDid && !rawDid.startsWith('div_')) ? rawDid : '';
                                                const id = el.id || qid || validDid || suid;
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
                                        if use_hd_viewer and extra_imgs:
                                            extra_own_hashes = {
                                                _h
                                                for _im in extra_imgs
                                                for _h in (
                                                    _image_content_hash(_im)
                                                    or (Path(_im["path"]).stem if _im.get("path") else None),
                                                )
                                                if _h
                                            }
                                            extra_hd_imgs, extra_hd_errs = self._capture_viewer_hd_images(
                                                page=page,
                                                v_bubble=extra_b,
                                                group_name=group_name,
                                                v_text=extra_text,
                                                expected_count=len(extra_imgs),
                                                video_count=0,
                                                max_room_imgs=max_room_imgs,
                                                viewer_seen_img_hashes=viewer_seen_img_hashes,
                                                own_bubble_hashes=extra_own_hashes,
                                            )
                                            if extra_hd_errs:
                                                extra_errs.extend(extra_hd_errs)
                                            if extra_hd_imgs:
                                                for _old_extra in extra_imgs:
                                                    if _old_extra.get("url"):
                                                        replaced_fallback_urls.add(_old_extra["url"])
                                                    if _old_extra.get("source_url"):
                                                        replaced_fallback_urls.add(_old_extra["source_url"])
                                                    _old_eh = _image_content_hash(_old_extra)
                                                    if _old_eh:
                                                        replaced_fallback_hashes.add(_old_eh)
                                                    if _old_extra.get("path"):
                                                        replaced_fallback_hashes.add(Path(_old_extra["path"]).stem)
                                                extra_imgs = extra_hd_imgs
                                        if extra_imgs or extra_errs:
                                            seen_bubble_keys.add(extra_key)
                                            scanned_bubble_keys_with_media.add(extra_key)
                                            if extra_scan_uid:
                                                scanned_bubble_keys_with_media.add(extra_scan_uid)
                                            target_msg["images"] = _dedupe_images(
                                                target_msg.get("images", []) + extra_imgs,
                                                max_images=max_room_imgs,
                                            )
                                            target_msg["image_errors"].extend(extra_errs)
                            except Exception:
                                pass
                        for msg in group_messages:
                            msg.pop("_scan_uid", None)

                        # Chốt chặn hậu kiểm mốc quét: loại bỏ mọi tin hoặc ảnh cũ hơn mốc lần trước
                        # (bao gồm cả bubble gộp không có giờ riêng nhưng nằm phía trên một bubble đã xác nhận < cutoff).
                        grace_only_img_keys = set()
                        if group_since_time is not None and group_messages:
                            last_leading_cutoff_idx = -1
                            for _idx_gm, _gm in enumerate(group_messages):
                                if _gm.get("_is_cutoff_skip"):
                                    last_leading_cutoff_idx = _idx_gm
                                    continue
                                if _gm.get("_is_preceding_grace_media"):
                                    continue
                                _gm_t = _gm.get("_msg_time")
                                _gm_cli = str(_gm.get("cli_msg_id") or "")
                                _gm_is_epoch = _gm_cli.isdigit() and len(_gm_cli) == 13
                                _gm_cut = exact_since_cutoff if _gm_is_epoch else minute_since_cutoff
                                if _gm_t is not None and _gm_cut is not None:
                                    if _gm_t >= _gm_cut:
                                        break
                                    last_leading_cutoff_idx = _idx_gm

                            for _idx_gm, _gm in enumerate(group_messages):
                                if _gm.get("_is_preceding_grace_media"):
                                    for _gim in (_gm.get("images") or []):
                                        if isinstance(_gim, dict):
                                            for _gk in ("path", "url", "source_url"):
                                                if _gim.get(_gk):
                                                    grace_only_img_keys.add(_gim[_gk])
                                    continue
                                _gm_t = _gm.get("_msg_time")
                                _gm_cli = str(_gm.get("cli_msg_id") or "")
                                _gm_is_epoch = _gm_cli.isdigit() and len(_gm_cli) == 13
                                _gm_cut = exact_since_cutoff if _gm_is_epoch else minute_since_cutoff
                                _is_before_cutoff = (_idx_gm <= last_leading_cutoff_idx) or (
                                    _gm_t is not None and _gm_cut is not None and _gm_t < _gm_cut
                                )
                                if _is_before_cutoff and not _gm.get("_is_cutoff_skip"):
                                    for _old_im in (_gm.get("images") or []):
                                        if isinstance(_old_im, dict):
                                            for _uk in ("url", "source_url"):
                                                if _old_im.get(_uk):
                                                    duplicate_img_urls.add(_old_im[_uk])
                                    _gm["_is_boundary_only"] = True
                                    _gm["_is_cutoff_skip"] = True
                                    _gm["_is_text_candidate"] = False
                                    _gm["images"] = []
                                    _gm["image_errors"] = []
                                    _bidx = _gm.get("_bubble_index")
                                    if isinstance(_bidx, int) and 0 <= _bidx < len(bubble_records):
                                        bubble_records[_bidx]["is_text_candidate"] = False
                                        bubble_records[_bidx]["is_boundary_only"] = True

                        # Ghi nhận thời gian tin nhắn mới nhất trong nhóm trước khi xóa khóa nội bộ _msg_time
                        parsed_group_times = [
                            m.get("_msg_time") or parse_zalo_message_time(m.get("raw_text", ""), reference_dt=chat_ref_dt)
                            for m in group_messages
                            if not m.get("_is_cutoff_skip")
                        ]
                        newest_group_msg_ts = max((t for t in parsed_group_times if t is not None), default=None)

                        messages_to_process, unmatched_image_messages = _prepare_group_messages(
                            group_name, group_messages
                        )
                        if grace_only_img_keys and unmatched_image_messages:
                            attached_grace_keys = {
                                _im.get(_gk)
                                for _m in messages_to_process
                                for _im in (_m.get("images") or [])
                                if isinstance(_im, dict)
                                for _gk in ("path", "url", "source_url")
                                if _im.get(_gk)
                            }
                            unmatched_image_messages = [
                                _um
                                for _um in (
                                    {
                                        **_um,
                                        "images": [
                                            _im
                                            for _im in (_um.get("images") or [])
                                            if not any(
                                                isinstance(_im, dict)
                                                and _im.get(_gk) in grace_only_img_keys
                                                and _im.get(_gk) not in attached_grace_keys
                                                for _gk in ("path", "url", "source_url")
                                            )
                                        ],
                                    }
                                    for _um in unmatched_image_messages
                                )
                                if _um.get("images") or _um.get("image_errors")
                            ]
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
                        } | duplicate_img_urls | replaced_fallback_urls
                        # Chỉ quét ảnh bù toàn trang khi fallback không có dom_snapshot hoặc còn phòng bị thiếu/lỗi ảnh
                        has_empty_rooms = any(
                            m.get("_is_text_candidate") and not m.get("images")
                            for m in messages_to_process
                        )
                        needs_page_fallback = (
                            (not had_dom_snapshot and (not existing_hashes or any(m.get("_is_text_candidate") for m in group_messages)))
                            or has_empty_rooms
                            or bool(incomplete_media_keys)
                        )
                        if needs_page_fallback:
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
                        duplicate_or_boundary_keys = set(pre_cutoff_dom_keys)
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
                        confirmed_room_img_hashes.update(replaced_fallback_hashes)
                        for _m in messages_to_process:
                            for _im in _m.get("images", []):
                                _ih = _image_content_hash(_im) or (Path(_im["path"]).stem if _im.get("path") else None)
                                if _ih:
                                    confirmed_room_img_hashes.add(_ih)
                        page_images = _pair_page_images_with_messages(
                            group_name,
                            filtered_page_images,
                            bubble_records,
                            messages_to_process,
                            existing_room_image_hashes=confirmed_room_img_hashes,
                        )
                        confirmed_room_img_hashes.update(replaced_fallback_hashes)
                        for _m in messages_to_process:
                            for _im in _m.get("images", []):
                                _ih = _image_content_hash(_im) or (Path(_im["path"]).stem if _im.get("path") else None)
                                if _ih:
                                    confirmed_room_img_hashes.add(_ih)
                        unmatched_image_messages = [
                            um for um in (
                                {
                                    **um,
                                    "images": [
                                        _im for _im in um.get("images", [])
                                        if (_image_content_hash(_im) or (Path(_im["path"]).stem if _im.get("path") else None)) not in confirmed_room_img_hashes
                                    ],
                                }
                                for um in unmatched_image_messages
                            )
                            if um.get("images") or um.get("image_errors")
                        ]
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
                        group_had_failure = False
                        retry_existing_cli_ids = (
                            get_existing_cli_msg_ids(group_name)
                            if (_retry_only is not None and skip_existing)
                            else set()
                        )
                        retry_existing_hashes = (
                            get_existing_message_hashes(group_name)
                            if (_retry_only is not None and skip_existing)
                            else set()
                        )
                        for message in messages_to_process:
                            message.pop("_bubble_index", None)
                            message.pop("_msg_time", None)
                            message.pop("_sender_uid", None)
                            message.pop("_grouped_with_prev", None)
                            message.pop("_is_preceding_grace_media", None)
                            message.pop("_preceding_grace_owner", None)
                            message_key = self._stable_message_key(group_name, message)
                            if (
                                _retry_only is not None
                                and message_key not in _retry_only
                                and group_name not in (_retry_groups or set())
                            ):
                                # Ở lượt retry, vẫn nhận các phòng bị sót ở lượt 1 (chưa thành công ở lượt 1 và chưa có trong DB)
                                is_recovered_missed = False
                                if (
                                    message.get("_is_text_candidate", False)
                                    and message_key not in (_skip_keys or set())
                                ):
                                    m_cli = str(message.get("cli_msg_id") or "").strip()
                                    m_hash = compute_hash(message.get("raw_text", ""), group_name)
                                    already_in_db = (
                                        (bool(m_cli) and m_cli in retry_existing_cli_ids)
                                        or (m_hash in retry_existing_hashes)
                                    )
                                    if not already_in_db:
                                        is_recovered_missed = True
                                if not is_recovered_missed:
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
                                has_incomplete_media_risk = is_candidate and not message.get("images") and bool(incomplete_media_keys)
                                if (is_candidate and (image_errors or should_retry or has_incomplete_media_risk)) or should_retry:
                                    group_had_failure = True
                                    if _retry_only is None and is_candidate:
                                        retry_keys.add(message_key)
                                elif _retry_only is None:
                                    pass1_succeeded_keys.add(message_key)
                                
                        # Chỉ cập nhật mốc thời gian quét khi nhóm không có lỗi retry VÀ đã thực sự quét lùi chạm mốc cũ (hoặc đỉnh lịch sử chat).
                        try:
                            group_has_retry = (
                                group_had_failure
                                or (group_name in retry_groups)
                                or any(k[0] == group_name for k in retry_keys)
                            )
                            completed_since_window = (
                                group_since_time is None
                                or reached_since_time
                                or reached_history_top
                                or bottom_fast_stopped
                            )
                            if not completed_since_window:
                                self.last_incomplete_groups.add(group_name)
                                _log_scan_trace(
                                    f"  [KEEP_OLD_SCAN_TIME] group='{group_name}' since={group_since_time} steps={_scroll_step}/{scroll_attempts}"
                                )
                                _safe_print(
                                    f"[Zalo] Cảnh báo: Nhóm '{group_name}' dừng trước khi chạm mốc quét cũ, giữ nguyên mốc thời gian cũ để lần sau quét bù."
                                )
                            elif not group_has_retry:
                                self.last_incomplete_groups.discard(group_name)
                                anchor_scan_dt = bottom_settled_at or group_scan_started_at
                                target_ts = (
                                    max(newest_group_msg_ts + timedelta(milliseconds=1), anchor_scan_dt)
                                    if newest_group_msg_ts is not None
                                    else anchor_scan_dt
                                )
                                set_last_scan_time(group_name=group_name, scan_time=target_ts)
                                _safe_print(f"[Zalo] Đã lưu mốc thời gian quét nhóm {group_name}: {target_ts.strftime('%Y-%m-%d %H:%M:%S')}")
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
                    _skip_keys=pass1_succeeded_keys,
                )
                retried_by_key = {
                    self._stable_message_key(message["group_name"], message): message
                    for message in retried_messages
                }
                original_keys = {
                    self._stable_message_key(message["group_name"], message)
                    for message in collected_messages
                }
                collected_messages = [
                    retried_by_key.get(
                        self._stable_message_key(message["group_name"], message),
                        message,
                    )
                    for message in collected_messages
                ]
                collected_messages.extend(
                    message
                    for message in retried_messages
                    if self._stable_message_key(message["group_name"], message) not in original_keys
                )
            except Exception as error:
                for message in collected_messages:
                    if self._stable_message_key(message["group_name"], message) in retry_keys:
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
