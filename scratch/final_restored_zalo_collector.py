import base64
import hashlib
import re
import time
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Dict, Any, Callable, Optional
from urllib.parse import unquote_to_bytes, urlparse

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

SESSION_DIR = Path(__file__).resolve().parent.parent / "data" / "zalo_session"
IMAGE_DIR = Path(__file__).resolve().parent.parent / "data" / "zalo_images"
MAX_IMAGE_SIZE_BYTES = 20 * 1024 * 1024
MIN_PHOTO_DIMENSION = 48
PRECEDING_IMAGE_GROUPS = {
    "star homes 3 - nguồn hàng",
    "nguồn hàng 3m home",
    "nguồn hàng 3m home (04)",
}
FOLLOWING_IMAGE_GROUPS = {
    "nguồn hàng - lan gấu home",
    "diamond homes 3",
    "333 housing- tổng kho phòng trọ hn",
    "nguồn phòng nv home",
    "nguồn trọ 333land",
    "nguồn phòng - ctv - th homes",
}
PAGE_IMAGE_ADJACENCY_GAPS = {
    "nguồn phòng - ctv - th homes": 2,
    # NV HOME: có thể có 5-10 ảnh, video duration 00:xx, reaction, sticker mèo xen kẽ
    "nguồn phòng nv home": 15,
    # LAN GẤU HOME: có video 00:xx, chia trục 01, trục 02 và nhiều ảnh đi sau
    "nguồn hàng - lan gấu home": 15,
    # DIAMOND HOMES 3: có nhãn Trục 01, Trục 02 và nhiều chùm ảnh theo sau
    "diamond homes 3": 15,
    # 333 HOUSING: có video 00:xx và nhiều ảnh đi sau
    "333 housing- tổng kho phòng trọ hn": 10,
    # 333LAND: có video 00:xx và nhiều ảnh đi sau
    "nguồn trọ 333land": 10,
}


def is_ignored_image_url(url: str) -> bool:
    if not url:
        return False
    host = (urlparse(url).hostname or "").casefold()
    path = urlparse(url).path.casefold()
    lowered_url = url.casefold()
    return (
        lowered_url.startswith(("data:", "blob:"))
        or "avatar" in lowered_url
        or "emoji" in lowered_url
        or "sticker" in lowered_url
        or "iconlike" in path
        or path.startswith("/api/emoticon/")
        or path.startswith("/images/stickers/")
        or "/ic_pin_" in path
        or host.endswith(("ava-talk.zadn.vn", "qr-talk.zdn.vn"))
        or host == "stc-chat.zdn.vn"
    )


def _safe_print(message: str) -> None:
    try:
        print(message)
    except UnicodeEncodeError:
        escaped = str(message).encode("ascii", "backslashreplace").decode("ascii")
        print(escaped)


def _normalize_group_label(value: str) -> str:
    value = unicodedata.normalize("NFKC", value)
    value = re.sub(r"[\u200b-\u200f\u2060\ufeff]", "", value)
    value = value.translate(str.maketrans({
        "\u2010": "-",
        "\u2011": "-",
        "\u2012": "-",
        "\u2013": "-",
        "\u2014": "-",
        "\u2212": "-",
    }))
    value = re.sub(r"\s*-\s*", "-", value)
    return " ".join(value.split()).casefold()


def _group_label_matches(candidate_text: str, group_name: str) -> bool:
    target = _normalize_group_label(group_name)
    for line in candidate_text.splitlines():
        label = _normalize_group_label(line)
        start = label.find(target)
        if start < 0:
            continue
        prefix = label[:start]
        suffix = label[start + len(target):]
        unread_badge = re.fullmatch(r"\s*\d+\+\s*", suffix)
        if not any(char.isalnum() for char in prefix + suffix) or unread_badge:
            return True
    return False


def _group_label_is_truncated_match(candidate_text: str, group_name: str) -> bool:
    target = _normalize_group_label(group_name)
    for line in candidate_text.splitlines():
        label = _normalize_group_label(line)
        label = re.sub(r"\s+\d+\+\s*$", "", label)
        if label.endswith("..."):
            prefix = label[:-3].rstrip()
        elif label.endswith("…"):
            prefix = label[:-1].rstrip()
        else:
            continue
        if len(prefix) >= 12 and target.startswith(prefix):
            return True
    return False


def _is_image_attachment_metadata(raw_text: str) -> bool:
    media_labels = {
        "ảnh", "hình ảnh", "image", "photo", "video", "hd", "original",
        "gửi ảnh original", "gửi ảnh hd", "xem ảnh gốc", "ảnh gốc"
    }
    reaction_pattern = re.compile(
        r"/-[A-Za-z]+|:[()><oODPpdSshH=~-]+|<3|(?<!\w):[-=]?[A-Za-z]+|:[()]+",
        re.IGNORECASE,
    )
    content_lines = []
    for line in raw_text.replace("\xa0", " ").splitlines():
        line = line.strip()
        if not line or line.casefold() == "tin nhắn":
            continue
        cleaned_line = reaction_pattern.sub("", line).strip()
        cleaned_line = re.sub(
            r"^(?:hd|original|ảnh gốc)\s*\|?\s*",
            "",
            cleaned_line,
            flags=re.IGNORECASE,
        ).strip()
        if not cleaned_line:
            continue
        # Bỏ qua dòng giờ/phút hoặc số đếm reaction (ví dụ '1', '2', '11')
        if re.fullmatch(r"\d{1,2}:\d{2}(?::\d{2})?", cleaned_line) or re.fullmatch(r"\d+", cleaned_line):
            continue
        if cleaned_line.strip("[]() ").casefold() in media_labels:
            continue
        content_lines.append(line)

    content = "\n".join(content_lines)
    return not content or is_sender_metadata_message(content)


def _is_chat_page_transcript(raw_text: str) -> bool:
    lines = [
        line.strip().casefold()
        for line in str(raw_text or "").replace("\xa0", " ").splitlines()
        if line.strip()
    ]
    if not lines or lines[0] != "tin nhắn":
        return False

    marker_count = 0
    for line in lines:
        if line in {"hôm nay", "hôm qua"}:
            marker_count += 1
        elif re.fullmatch(r"\+\s*\d+\s+ghim", line):
            marker_count += 1
        elif "tin nhắn đã được thu hồi" in line or line == "đã thu hồi":
            marker_count += 1
        elif re.fullmatch(r"\d{1,2}:\d{2}(?::\d{2})?", line):
            marker_count += 1

    return marker_count >= 3


def _click_exact_group(page, group_name: str) -> None:
    for attempt in range(8):
        matches = page.get_by_text(group_name, exact=True)
        for group_element in matches.all():
            if group_element.is_visible():
                group_element.click(timeout=2000)
                return

        candidates = [page.get_by_text(group_name, exact=False)]
        candidates.extend(
            page.locator(selector)
            for selector in (".conv-item", ".search-item", "div[data-id]")
        )
        truncated_matches = {}
        for locator in candidates:
            for group_element in locator.all():
                if not group_element.is_visible():
                    continue
                candidate_text = group_element.inner_text()
                if (
                    isinstance(candidate_text, str)
                    and _group_label_matches(candidate_text, group_name)
                ):
                    group_element.click(timeout=2000)
                    return
                if (
                    isinstance(candidate_text, str)
                    and _group_label_is_truncated_match(candidate_text, group_name)
                ):
                    truncated_matches.setdefault(
                        _normalize_group_label(candidate_text), group_element
                    )

        if len(truncated_matches) == 1:
            next(iter(truncated_matches.values())).click(timeout=2000)
            return

        if attempt < 7:
            time.sleep(0.5)

    raise RuntimeError(f"Không tìm thấy nhóm khớp chính xác: {group_name}")


def _dedupe_images(images: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    unique_images = []
    seen = set()
    for image in images:
        identity = image.get("path") or image.get("url") or image.get("source_url")
        if identity and identity not in seen:
            seen.add(identity)
            unique_images.append(image)
    return unique_images


def _unmatched_image_message(
    group_name: str,
    source_messages: List[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    images = _dedupe_images(
        [
            image
            for message in source_messages
            for image in message.get("images", [])
        ]
    )
    errors = [
        error
        for message in source_messages
        for error in message.get("image_errors", [])
    ]
    if not images and not errors:
        return None
    return {
        "group_name": group_name,
        "sender": "Thành viên nhóm",
        "raw_text": "\n".join(
            message.get("raw_text", "").strip()
            for message in source_messages
            if message.get("raw_text", "").strip()
        ),
        "images": images,
        "image_errors": errors,
        "_unmatched_images": True,
    }


def _normalize_message_text(text: str) -> str:
    lines = [
        line.strip()
        for line in str(text or "").replace("\xa0", " ").splitlines()
        if line.strip()
    ]
    if lines and lines[0].casefold() == "a":
        lines.pop(0)
    lines = [
        re.sub(r"\b\d{1,2}:\d{2}(?::\d{2})?\b", "", line).strip()
        for line in lines
    ]
    return " ".join(" ".join(lines).split()).casefold()


def _is_different_listing_boundary(text: str, current_target_text: str) -> bool:
    """Kiểm tra xem một tin nhắn có phải là ranh giới của một bài đăng / bảng giá khác
    so với bài đăng hiện đang gom ảnh hay không."""
    if not text or not current_target_text:
        return False

    norm_text = _normalize_message_text(text)
    norm_target = _normalize_message_text(current_target_text)

    # 1. Bảng giá dịch vụ của tòa nhà khác hoặc bài độc lập
    if re.search(r"\bbảng\s*giá(?:\s*dịch\s*vụ)?\b", norm_text):
        target_first_line = norm_target.splitlines()[0] if norm_target.splitlines() else ""
        if "bảng giá" not in target_first_line:
            return True

    # 2. Mở đầu bài đăng phòng trọ mới với các biểu tượng đặc trưng
    if re.search(r"^(?:💰|🏡|🏠|🎯|🌹|🌷|🌺|✨|\ud83c\udf39)\s*(?:phòng|căn\s*hộ|studio|ccmn|khu|\d+\s*%)", norm_text):
        return True

    # 3. Mã tin khác nhau (ví dụ Ts496 vs Ts975, NVH389 vs NVH401)
    codes_msg = set(re.findall(r"\b(?:mã|ma)\s*[:\-]?\s*([a-z0-9_\-]+)\b", norm_text))
    codes_target = set(re.findall(r"\b(?:mã|ma)\s*[:\-]?\s*([a-z0-9_\-]+)\b", norm_target))
    if codes_msg and codes_target and not (codes_msg & codes_target):
        return True

    # 4. Địa chỉ rõ ràng sau "địa chỉ:"
    addrs_msg = set(re.findall(r"(?:địa\s*chỉ|dia\s*chi)\s*[:\-]?\s*([^,\n]+)", norm_text))
    for addr in addrs_msg:
        addr_clean = addr.strip()
        if len(addr_clean) >= 6 and addr_clean not in norm_target:
            return True

    # 5. Tên ngõ / đường / phố rõ ràng khác với bài hiện tại
    street_matches = set(re.findall(
        r"\b(?:ngõ|ngo|ngách|ngach|đường|duong|phố|pho)\s+([0-9a-z\s/]{3,30}?)(?=[,\n\.\-\(\)]|\s+(?:oto|ô\s*tô|oto\s*đỗ|giá|p\d|phòng|$))",
        norm_text
    ))
    for m in street_matches:
        m_str = m.strip()
        if len(m_str) >= 6 and not re.fullmatch(r"\d+", m_str) and m_str not in norm_target:
            return True

    return False


def _attach_preceding_images(
    messages: List[Dict[str, Any]],
) -> tuple:
    pending_messages = []
    paired_messages = []
    unmatched_messages = []
    for source_message in messages:
        message = dict(source_message)
        if not message.pop("_is_text_candidate", False):
            if message.get("images") or message.get("image_errors"):
                pending_messages.append(message)
            continue

        # Kiểm tra xem trong pending_messages có tin nào thuộc bài khác không
        valid_pending = []
        for pending in pending_messages:
            p_text = pending.get("raw_text", "")
            if _is_different_listing_boundary(p_text, message.get("raw_text", "")):
                # Tin pending này là bài khác -> gửi những pending trước đó ra unmatched
                unmatched = _unmatched_image_message(
                    pending.get("group_name", ""),
                    valid_pending + [pending],
                )
                if unmatched:
                    unmatched_messages.append(unmatched)
                valid_pending = []
            else:
                valid_pending.append(pending)

        message["images"] = _dedupe_images(
            [
                image
                for pending in valid_pending
                for image in pending.get("images", [])
            ]
            + message.get("images", [])
        )
        message["image_errors"] = [
            error
            for pending in valid_pending
            for error in pending.get("image_errors", [])
        ] + message.get("image_errors", [])
        pending_messages = []
        paired_messages.append(message)
    if pending_messages:
        unmatched = _unmatched_image_message(
            pending_messages[0].get("group_name", ""),
            pending_messages,
        )
        if unmatched:
            unmatched_messages.append(unmatched)
    return paired_messages, unmatched_messages


def _attach_following_images(
    messages: List[Dict[str, Any]],
) -> tuple:
    paired_messages = []
    unmatched_messages = []
    current_target = None
    previous_target = None

    for source_message in messages:
        message = dict(source_message)
        message["images"] = list(source_message.get("images", []))
        message["image_errors"] = list(source_message.get("image_errors", []))
        if message.pop("_is_text_candidate", False):
            previous_target = current_target
            paired_messages.append(message)
            current_target = paired_messages[-1]
        elif current_target is not None:
            raw_text = message.get("raw_text", "")
            if _is_different_listing_boundary(raw_text, current_target.get("raw_text", "")):
                # Gặp ranh giới bài viết/bảng giá khác -> Đóng target ngay
                current_target = None
                if message.get("images") or message.get("image_errors"):
                    unmatched = _unmatched_image_message(
                        message.get("group_name", ""),
                        [message],
                    )
                    if unmatched:
                        unmatched_messages.append(unmatched)
            else:
                current_target["images"] = _dedupe_images(
                    current_target["images"] + message["images"]
                )
                current_target["image_errors"] = list(dict.fromkeys(
                    current_target["image_errors"] + message["image_errors"]
                ))
        elif message.get("images") or message.get("image_errors"):
            # Ảnh không có target hiện tại -> thử ghép vào bài phòng ngay trước đó
            # (trường hợp ảnh gửi xen kẽ giữa 2 bài đăng, thuộc bài trước)
            if (
                previous_target is not None
                and not _is_different_listing_boundary(
                    message.get("raw_text", ""),
                    previous_target.get("raw_text", ""),
                )
            ):
                previous_target["images"] = _dedupe_images(
                    previous_target["images"] + message["images"]
                )
                previous_target["image_errors"] = list(dict.fromkeys(
                    previous_target["image_errors"] + message["image_errors"]
                ))
            else:
                unmatched = _unmatched_image_message(
                    message.get("group_name", ""),
                    [message],
                )
                if unmatched:
                    unmatched_messages.append(unmatched)
    return paired_messages, unmatched_messages


def _is_group_in_set(group_name: str, group_set: set) -> bool:
    norm = _normalize_group_label(group_name)
    for target in group_set:
        norm_target = _normalize_group_label(target)
        if norm == norm_target or norm_target in norm or norm in norm_target:
            return True
    return False


def _prepare_group_messages(
    group_name: str,
    messages: List[Dict[str, Any]],
) -> tuple:
    if _is_group_in_set(group_name, PRECEDING_IMAGE_GROUPS):
        return _attach_preceding_images(messages)
    # Mọi nhóm khác mặc định dùng _attach_following_images (có hỗ trợ ghép cả trước lẫn sau)
    return _attach_following_images(messages)


def _has_multiple_listing_addresses(raw_text: str) -> bool:
    addresses = {
        " ".join(match.split()).casefold()
        for match in re.findall(
            r"(?im)^\s*.*?địa\s*chỉ\s*:\s*(.+?)\s*$",
            str(raw_text or "").replace("\xa0", " "),
        )
    }
    return len(addresses) > 1


def _separate_ambiguous_listing_images(
    group_name: str,
    messages: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    unmatched_messages = []
    for message in messages:
        if not _has_multiple_listing_addresses(message.get("raw_text", "")):
            continue
        unmatched = _unmatched_image_message(group_name, [message])
        if unmatched:
            unmatched_messages.append(unmatched)
        message["images"] = []
        message["image_errors"] = []
    return unmatched_messages


def _pair_page_images_with_messages(
    group_name: str,
    page_images: List[Dict[str, Any]],
    bubble_records: List[Dict[str, Any]],
    room_messages: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    norm_group = _normalize_group_label(group_name)
    max_bubble_gap = 2
    for gap_group, gap in PAGE_IMAGE_ADJACENCY_GAPS.items():
        norm_gap = _normalize_group_label(gap_group)
        if norm_gap == norm_group or norm_gap in norm_group or norm_group in norm_gap:
            max_bubble_gap = gap
            break
    is_preceding = _is_group_in_set(group_name, PRECEDING_IMAGE_GROUPS)
    is_following = not is_preceding
    unmatched = []
    room_by_index = {
        message.get("_bubble_index"): message
        for message in room_messages
        if message.get("_bubble_index") is not None
    }

    def target_for_bubble_index(bubble_index):
        record = next(
            (
                candidate
                for candidate in bubble_records
                if candidate["bubble_index"] == bubble_index
            ),
            None,
        )
        if not record:
            return None
        if record.get("is_text_candidate"):
            return room_by_index.get(bubble_index)
        if is_following:
            previous_room_indices = [
                index for index in room_by_index if index < bubble_index
            ]
            if previous_room_indices:
                nearest_index = max(previous_room_indices)
                if bubble_index - nearest_index <= max_bubble_gap:
                    target_candidate = room_by_index[nearest_index]
                    has_boundary = False
                    for b_rec in bubble_records:
                        r_idx = b_rec.get("bubble_index")
                        if r_idx is not None and nearest_index < r_idx <= bubble_index:
                            if _is_different_listing_boundary(
                                b_rec.get("raw_text", ""),
                                target_candidate.get("raw_text", ""),
                            ):
                                has_boundary = True
                                break
                    if not has_boundary:
                        return target_candidate
        if is_preceding:
            next_room_indices = [
                index for index in room_by_index if index > bubble_index
            ]
            if next_room_indices:
                nearest_index = min(next_room_indices)
                if nearest_index - bubble_index <= max_bubble_gap:
                    target_candidate = room_by_index[nearest_index]
                    has_boundary = False
                    for b_rec in bubble_records:
                        r_idx = b_rec.get("bubble_index")
                        if r_idx is not None and bubble_index <= r_idx < nearest_index:
                            if _is_different_listing_boundary(
                                b_rec.get("raw_text", ""),
                                target_candidate.get("raw_text", ""),
                            ):
                                has_boundary = True
                                break
                    if not has_boundary:
                        return target_candidate
        return None

    for image in page_images:
        source_text = image.get("source_text", "")
        normalized_source = _normalize_message_text(source_text)
        target = None
        source_bubble_index = image.get("source_bubble_index")
        has_source_bubble_index = isinstance(source_bubble_index, int)
        if has_source_bubble_index:
            target = target_for_bubble_index(source_bubble_index)

        if target is None and not has_source_bubble_index:
            matching_records = [
                record
                for record in bubble_records
                if normalized_source
                and _normalize_message_text(record.get("raw_text"))
                == normalized_source
            ]
            if len(matching_records) == 1:
                target = target_for_bubble_index(
                    matching_records[0]["bubble_index"]
                )

        if target is None and not has_source_bubble_index and normalized_source:
            if not _has_multiple_listing_addresses(source_text) and not _is_chat_page_transcript(source_text):
                matching_rooms = [
                    message
                    for message in room_messages
                    if len(_normalize_message_text(message.get("raw_text"))) >= 40
                    and _normalize_message_text(message.get("raw_text"))
                    in normalized_source
                ]
                if len(matching_rooms) == 1:
                    target = matching_rooms[0]

        if target is not None and source_text:
            if _is_different_listing_boundary(source_text, target.get("raw_text", "")):
                target = None

        image.pop("source_bubble_index", None)
        if target is None:
            unmatched.append(image)
            continue

        image.pop("source_text", None)
        target["images"] = _dedupe_images(
            target.get("images", []) + [image]
        )

    return unmatched


class MessageHandlerError(RuntimeError):
    """Raised when processing a collected message fails."""


class ZaloCollector:
    def __init__(self, headless: bool = False):
        self.headless = headless
        SESSION_DIR.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _raise_if_profile_in_use(error: Exception) -> None:
        if "opening in existing browser session" in str(error).casefold():
            raise RuntimeError(
                "Profile Zalo đang được Chrome hoặc Edge sử dụng. "
                "Hãy đóng cửa sổ Zalo Web và chờ trình duyệt thoát hẳn trước khi thử lại."
            ) from error

    def _get_browser_context(self, p, headless: bool = False):
        """Khởi chạy trình duyệt đáng tin cậy: ưu tiên Chrome/Edge thật của máy tính để tránh bị Windows chặn."""
        base_args = [
            "--disable-blink-features=AutomationControlled",
            "--no-first-run",
            "--no-default-browser-check"
        ]
        
        # 1. Thử dùng Google Chrome chính thức trên máy
        try:
            return p.chromium.launch_persistent_context(
                user_data_dir=str(SESSION_DIR),
                channel="chrome",
                headless=headless,
                viewport={"width": 1600, "height": 1080},
                args=base_args
            )
        except Exception as e_chrome:
            self._raise_if_profile_in_use(e_chrome)
            _safe_print(
                f"Không thể mở Chrome: {e_chrome}. Đang thử Microsoft Edge..."
            )

        # 2. Thử dùng Microsoft Edge chính thức trên máy
        try:
            return p.chromium.launch_persistent_context(
                user_data_dir=str(SESSION_DIR),
                channel="msedge",
                headless=headless,
                viewport={"width": 1600, "height": 1080},
                args=base_args
            )
        except Exception as e_edge:
            self._raise_if_profile_in_use(e_edge)
            _safe_print(
                f"Không thể mở Edge: {e_edge}. Đang thử Chromium mặc định..."
            )

        # 3. Fallback dùng Chromium mặc định
        try:
            return p.chromium.launch_persistent_context(
                user_data_dir=str(SESSION_DIR),
                headless=headless,
                viewport={"width": 1600, "height": 1080},
                args=base_args
            )
        except Exception as e_chromium:
            self._raise_if_profile_in_use(e_chromium)
            raise

    def launch_direct_browser(self) -> Dict[str, Any]:
        """Tương thích ngược; đăng nhập qua Playwright để đóng profile trước khi quét."""
        return self.launch_for_login()

    def _dismiss_popups(self, page):
        """Tự động đóng các popup thông báo, đồng bộ thường gặp của Zalo Web."""
        for text in ["Để sau", "Bỏ qua", "Đóng", "Không phải bây giờ", "Sau"]:
            try:
                elem = page.locator(f"button:has-text('{text}'), div:has-text('{text}')").first
                if elem.count() > 0 and elem.is_visible():
                    elem.click(timeout=1500)
                    time.sleep(0.5)
            except Exception:
                pass

    def _save_message_images(
        self,
        request_context,
        bubble,
        group_name: str,
        raw_text: str,
        exclude_urls: Optional[set] = None,
        include_context: bool = False,
    ) -> tuple:
        images = []
        errors = []
        seen_urls = set()

        try:
            image_infos = bubble.evaluate(
                """async (bubble) => {
                    const selector =
                        'img, [style*="background-image"], [data-src], ' +
                        '[data-original], [data-lazy-src], [data-image], [data-url], ' +
                        '[data-origin-src], [data-orig], [data-hd], [data-download-url], source[srcset], ' +
                        '.photo-item, .chat-image, .picture-item, .card-image, .image-item, div.picture';
                    const messageSelector =
                        '.message-view, .chat-item, .card--text, ' +
                        'div[id^="msg_"], .content-bubble, .chat-message';
                    const messageNodes = Array.from(
                        document.querySelectorAll(messageSelector)
                    );
                    const elements = Array.from(
                        bubble.querySelectorAll(selector)
                    );

                    // Nếu bubble chứa cụm nhiều ảnh (album / grid > 2 ảnh), cuộn qua các ảnh để kích hoạt lazy-load
                    if (elements.length > 2) {
                        for (const el of elements) {
                            try {
                                el.scrollIntoView({ block: 'nearest', inline: 'nearest' });
                            } catch (e) {}
                        }
                        await new Promise((resolve) => setTimeout(resolve, 500));
                    }

                    return Promise.all(elements.map(async (element) => {
                        try {
                            const srcset = element.getAttribute('srcset');
                            const srcsetUrl = srcset
                                ? srcset.split(',')[0].trim().split(/\\s+/)[0]
                                : null;
                            const rect = element.getBoundingClientRect();
                            let bgUrl = null;
                            try {
                                const bg = getComputedStyle(element).backgroundImage || '';
                                const match = bg.match(/url\\(["']?(.*?)["']?\\)/);
                                if (match && match[1]) {
                                    bgUrl = match[1].replace(/&quot;/g, '').replace(/["']/g, '').trim();
                                }
                            } catch (e) {}
                            const rawSrc = (element.currentSrc || element.getAttribute('src') || '').trim();
                            const isPlaceholder = !rawSrc || rawSrc.startsWith('data:image/svg') || rawSrc.includes('R0lGODlhAQAB');
                            const dataSrc = element.getAttribute('data-src') ||
                                element.getAttribute('data-original') ||
                                element.getAttribute('data-lazy-src') ||
                                element.getAttribute('data-image') ||
                                element.getAttribute('data-url') ||
                                element.getAttribute('data-origin-src') ||
                                element.getAttribute('data-orig') ||
                                element.getAttribute('data-hd') ||
                                element.getAttribute('data-download-url') ||
                                srcsetUrl ||
                                bgUrl;
                            const src = (!isPlaceholder ? rawSrc : '') || dataSrc || rawSrc;
                            let sourceText = '';
                            let sourceBubbleIndex = -1;
                            let ancestor = element.parentElement;
                            while (ancestor && ancestor !== document.body) {
                                if (ancestor.matches(messageSelector)) {
                                const ancestorIndex = messageNodes.indexOf(
                                    ancestor
                                );
                                if (
                                    sourceBubbleIndex < 0
                                    && ancestorIndex >= 0
                                ) {
                                    sourceBubbleIndex = ancestorIndex;
                                }
                                    const text = (ancestor.innerText || '').trim();
                                    if (text.length >= 15) {
                                        sourceText = text;
                                    if (ancestorIndex >= 0) {
                                        sourceBubbleIndex = ancestorIndex;
                                    }
                                        break;
                                    }
                                }
                                ancestor = ancestor.parentElement;
                            }
                            let embeddedDataUrl = null;
                            if (src && src.startsWith('data:')) {
                                embeddedDataUrl = src;
                            } else if (src && src.startsWith('blob:')) {
                                const response = await fetch(src);
                                if (!response.ok) {
                                    throw new Error(
                                        `Ảnh blob trả về HTTP ${response.status}.`
                                    );
                                }
                                const blob = await response.blob();
                                embeddedDataUrl = await new Promise(
                                    (resolve, reject) => {
                                        const reader = new FileReader();
                                        reader.onload = () => resolve(reader.result);
                                        reader.onerror = () => reject(reader.error);
                                        reader.readAsDataURL(blob);
                                    }
                                );
                            }
                            return {
                                src,
                                embeddedDataUrl,
                                width: element.naturalWidth || element.width ||
                                    rect.width || 0,
                                height: element.naturalHeight || element.height ||
                                    rect.height || 0,
                                sourceText,
                                sourceBubbleIndex
                            };
                        } catch (error) {
                            return { error: error.message || String(error) };
                        }
                    }));
                }"""
            )
        except Exception as error:
            return images, [f"Không thể đọc ảnh trong vùng tin: {error}"]

        for image_index, image_info in enumerate(image_infos):
            try:
                if isinstance(image_info, dict) and image_info.get("error"):
                    errors.append(
                        f"Không thể tải/lưu một ảnh: {image_info['error']}"
                    )
                    continue
                if isinstance(image_info, dict):
                    src = image_info.get("src")
                    width = image_info.get("width", 0)
                    height = image_info.get("height", 0)
                    embedded_data_url = image_info.get("embeddedDataUrl")
                else:
                    src = image_info
                    width = 0
                    height = 0
                    embedded_data_url = None
                is_embedded = bool(
                    src and src.startswith(("data:", "blob:"))
                )
                if not is_embedded and (
                    (not width and not height)
                    or (width and width < MIN_PHOTO_DIMENSION)
                    or (height and height < MIN_PHOTO_DIMENSION)
                ):
                    continue
                elif is_embedded and (
                    (width and width < MIN_PHOTO_DIMENSION)
                    or (height and height < MIN_PHOTO_DIMENSION)
                ):
                    continue
                if (
                    not src
                    or src in seen_urls
                    or src in (exclude_urls or set())
                    or (is_ignored_image_url(src) and not is_embedded)
                ):
                    continue
                seen_urls.add(src)

                image_data = {
                    "url": "" if is_embedded else src,
                    "path": "",
                }
                if include_context and isinstance(image_info, dict):
                    image_data["source_text"] = image_info.get("sourceText", "")
                    source_bubble_index = image_info.get("sourceBubbleIndex")
                    if (
                        isinstance(source_bubble_index, int)
                        and source_bubble_index >= 0
                    ):
                        image_data["source_bubble_index"] = (
                            source_bubble_index
                        )
                if is_embedded:
                    image_data["source_url"] = src
                    if not embedded_data_url or "," not in embedded_data_url:
                        errors.append("Không đọc được dữ liệu ảnh nhúng trong Zalo.")
                        continue
                    header, encoded_data = embedded_data_url.split(",", 1)
                    content_type = header[5:].split(";", 1)[0].strip().lower()
                    try:
                        if ";base64" in header.casefold():
                            image_bytes = base64.b64decode(
                                encoded_data, validate=True
                            )
                        else:
                            image_bytes = unquote_to_bytes(encoded_data)
                    except (ValueError, base64.binascii.Error) as error:
                        errors.append(f"Dữ liệu ảnh nhúng không hợp lệ: {error}")
                        continue
                    filename_stem = hashlib.sha256(image_bytes).hexdigest()
                else:
                    identity = f"{group_name}\0{raw_text}\0{image_index}\0{src}"
                    filename_stem = hashlib.sha256(
                        identity.encode("utf-8")
                    ).hexdigest()
                    existing_path = next(
                        (
                            IMAGE_DIR / f"{filename_stem}{extension}"
                            for extension in (
                                ".jpg", ".png", ".webp", ".gif", ".bmp"
                            )
                            if (IMAGE_DIR / f"{filename_stem}{extension}").is_file()
                        ),
                        None,
                    )
                    if existing_path:
                        image_data["path"] = existing_path.relative_to(
                            IMAGE_DIR.parent.parent
                        ).as_posix()
                        images.append(image_data)
                        continue

                    response = request_context.get(src, timeout=15000)
                    if not response.ok:
                        errors.append(f"Ảnh trả về HTTP {response.status}.")
                        images.append(image_data)
                        continue

                    content_type = response.headers.get(
                        "content-type", ""
                    ).split(";")[0].strip().lower()
                    if not content_type.startswith("image/"):
                        errors.append(
                            "Liên kết trong tin nhắn không trả về dữ liệu ảnh."
                        )
                        images.append(image_data)
                        continue

                    content_length = response.headers.get("content-length")
                    if (
                        content_length
                        and int(content_length) > MAX_IMAGE_SIZE_BYTES
                    ):
                        errors.append("Ảnh vượt quá giới hạn lưu 20 MB.")
                        images.append(image_data)
                        continue

                    image_bytes = response.body()

                if not image_bytes:
                    errors.append("Ảnh tải về không có dữ liệu.")
                    if not is_embedded:
                        images.append(image_data)
                    continue
                if len(image_bytes) > MAX_IMAGE_SIZE_BYTES:
                    errors.append("Ảnh vượt quá giới hạn lưu 20 MB.")
                    if not is_embedded:
                        images.append(image_data)
                    continue

                if content_type == "image/jpg":
                    content_type = "image/jpeg"

                extensions = {
                    "image/jpeg": ".jpg",
                    "image/png": ".png",
                    "image/webp": ".webp",
                    "image/gif": ".gif",
                    "image/bmp": ".bmp",
                }
                extension = extensions.get(content_type)
                if not extension:
                    errors.append(f"Định dạng ảnh không hỗ trợ: {content_type}.")
                    if not is_embedded:
                        images.append(image_data)
                    continue

                if is_embedded:
                    existing_path = IMAGE_DIR / f"{filename_stem}{extension}"
                    if existing_path.is_file():
                        image_data["path"] = existing_path.relative_to(
                            IMAGE_DIR.parent.parent
                        ).as_posix()
                        images.append(image_data)
                        continue

                image_path = IMAGE_DIR / f"{filename_stem}{extension}"
                IMAGE_DIR.mkdir(parents=True, exist_ok=True)
                if not image_path.exists():
                    image_path.write_bytes(image_bytes)
                image_data["path"] = image_path.relative_to(IMAGE_DIR.parent.parent).as_posix()
                images.append(image_data)
            except Exception as error:
                errors.append(f"Không thể tải/lưu một ảnh: {error}")

        return images, errors

    def launch_for_login(self) -> Dict[str, Any]:
        """
        Mở trình duyệt có giao diện để người dùng quét mã QR đăng nhập Zalo Web.
        Session đăng nhập sẽ được tự động lưu lại trong thư mục data/zalo_session.
        """
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            return {"success": False, "message": "Playwright chưa được cài đặt."}

        try:
            with sync_playwright() as p:
                browser = self._get_browser_context(p, headless=False)
                try:
                    page = browser.pages[0] if len(browser.pages) > 0 else browser.new_page()
                    page.goto("https://chat.zalo.me", wait_until="domcontentloaded", timeout=45000)
                    
                    _safe_print("Đang chờ người dùng quét mã QR Zalo...")
                    
                    # Chờ người dùng quét QR và VÀO HẲN BÊN TRONG MÀN HÌNH CHAT (tối đa 120s)
                    is_logged_in = False
                    for _ in range(60):
                        time.sleep(2)
                        
                        if page.is_closed():
                            break

                        self._dismiss_popups(page)
                        try:
                            is_inside_chat = (
                                page.locator("#contact-search-input").count() > 0 or 
                                page.locator("input[placeholder*='Tìm kiếm']").count() > 0 or 
                                page.locator(".zl-avatar").count() > 0 or 
                                page.locator("#nav_tabs").count() > 0 or 
                                page.locator(".nav-tabs").count() > 0 or 
                                page.locator(".conv-item").count() > 0 or 
                                page.locator(".left-sidebar").count() > 0 or
                                page.locator("#chat-input").count() > 0
                            )
                            if is_inside_chat:
                                is_logged_in = True
                                _safe_print(
                                    "Đã phát hiện vào màn hình chat Zalo! "
                                    "Đợi 5 giây để lưu phiên..."
                                )
                                time.sleep(5)
                                break
                        except Exception:
                            continue
                finally:
                    browser.close()

                if is_logged_in:
                    return {"success": True, "message": "Đăng nhập Zalo Web thành công! Phiên làm việc đã được lưu."}
                else:
                    return {"success": False, "message": "Chưa hoàn tất quét mã QR hoặc cửa sổ đã bị đóng."}
        except Exception as e:
            return {"success": False, "message": f"Lỗi khởi chạy Zalo: {str(e)}"}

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
                        # 1. Tìm kiếm tên nhóm
                        if search_input and search_input.is_visible():
                            search_input.click()
                            time.sleep(0.5)
                            search_input.fill("")
                            search_input.fill(group_name)
                            time.sleep(2)
                            
                            # Chỉ mở kết quả trùng tên chính xác, tránh nhóm có tên gần giống.
                            _click_exact_group(page, group_name)
                            time.sleep(3)
                        else:
                            _click_exact_group(page, group_name)
                            time.sleep(3)
                        
                        message_locator = page.locator(
                            ".message-view, .chat-item, .card--text, "
                            "div[id^='msg_'], .content-bubble, .chat-message"
                        )
                        # One listing can span separate text, sticker, and photo bubbles.
                        bubble_context_limit = max(
                            1, max_messages_per_group * 3
                        )
                        scroll_attempts = min(
                            12, max(3, (bubble_context_limit + 9) // 10)
                        )
                        # Kiểm tra nhanh: nếu tin nhắn văn bản mới nhất ở đáy chat đã được quét thì không cần cuộn ngược lại
                        if group_since_time:
                            try:
                                initial_bubbles = message_locator.all()
                                has_newer_message = False
                                for b in reversed(initial_bubbles[-6:]):
                                    b_txt = b.inner_text().strip()
                                    b_time = parse_zalo_message_time(b_txt)
                                    if b_time is not None:
                                        if b_time >= group_since_time - timedelta(minutes=1):
                                            has_newer_message = True
                                            break
                                    elif len(b_txt) >= 15 and not is_ignorable_message(b_txt) and not _is_image_attachment_metadata(b_txt):
                                        if existing_hashes and compute_hash(b_txt, group_name) not in existing_hashes:
                                            has_newer_message = True
                                            break
                                if not has_newer_message and len(initial_bubbles) > 0:
                                    last_b_txt = initial_bubbles[-1].inner_text().strip()
                                    last_b_time = parse_zalo_message_time(last_b_txt)
                                    if last_b_time and last_b_time < group_since_time - timedelta(minutes=1):
                                        _safe_print(
                                            f"[Zalo] Nhóm '{group_name}': Không có tin nhắn mới nào kể từ lần quét trước ({group_since_time.strftime('%H:%M %d/%m')}), dừng cuộn."
                                        )
                                        scroll_attempts = 0
                            except Exception:
                                pass
                        elif existing_hashes:
                            try:
                                initial_bubbles = message_locator.all()
                                for b in reversed(initial_bubbles[-6:]):
                                    b_txt = b.inner_text().strip()
                                    if len(b_txt) >= 15 and not is_ignorable_message(b_txt) and not _is_image_attachment_metadata(b_txt):
                                        if compute_hash(b_txt, group_name) in existing_hashes:
                                            _safe_print(f"[Zalo] Nhóm '{group_name}': Tin mới nhất đã được quét ở lần trước, dừng cuộn.")
                                            scroll_attempts = 0
                                            break
                            except Exception:
                                pass

                        # Đảm bảo chuột hover vào giữa khung chat để sự kiện cuộn (wheel / PageUp) có tác dụng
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
                        for _ in range(scroll_attempts):
                            if message_locator.count() >= bubble_context_limit:
                                break
                            # Cuộn ngược lên bằng cả evaluate, mouse wheel và PageUp
                            try:
                                page.evaluate(
                                    """() => {
                                        const el = document.querySelector(
                                            '#chatViewContainer, .chat-message-list, .message-view__scroll, [data-id="div_Messages_Wrapper"], .message-view'
                                        );
                                        if (el) {
                                            el.scrollTop -= 1500;
                                        }
                                    }"""
                                )
                                page.mouse.wheel(0, -1500)
                            except Exception:
                                pass
                            page.keyboard.press("PageUp")
                            time.sleep(0.6)
                            # Với nhóm ảnh gửi trước (PRECEDING), không dừng sớm theo mốc giờ
                            # để đảm bảo cuộn tới cụm ảnh gửi trước của bài đăng
                            if group_since_time and not is_preceding_grp:
                                try:
                                    curr_bubbles = message_locator.all()
                                    if curr_bubbles:
                                        oldest_txt = curr_bubbles[0].inner_text().strip()
                                        oldest_time = parse_zalo_message_time(oldest_txt)
                                        if oldest_time and oldest_time < group_since_time - timedelta(minutes=1):
                                            break
                                except Exception:
                                    pass

                        message_bubbles = message_locator.all()
                        
                        group_messages = []
                        ambiguous_container_messages = []
                        selected_bubbles = message_bubbles[
                            -bubble_context_limit:
                        ]
                        bubble_index_offset = max(
                            0, len(message_bubbles) - len(selected_bubbles)
                        )
                        total_bubbles = len(selected_bubbles)
                        bubble_records = []
                        for bubble_index, bubble in enumerate(selected_bubbles):
                            if on_progress:
                                on_progress(
                                    group_name, bubble_index + 1, total_bubbles
                                )
                            try:
                                bubble.scroll_into_view_if_needed(timeout=1500)
                                # Chờ tối thiểu để Zalo bắt đầu render nội dung bubble
                                time.sleep(0.1)

                                # Click "Xem thêm" nếu Zalo cắt bớt nội dung bài đăng dài.
                                # Phải click trước khi đọc inner_text() để lấy đủ toàn bộ text
                                # (giá, địa chỉ, dịch vụ...) và để ảnh trong bubble render đầy đủ.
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
                                            # Chờ Zalo render lại nội dung đầy đủ sau khi expand và trigger lazy load ảnh HD
                                            time.sleep(1.0)
                                            break
                                except Exception:
                                    pass

                                text = bubble.inner_text().strip()
                                msg_time = parse_zalo_message_time(text)

                                is_text_candidate = (
                                    len(text) >= 15
                                    and not is_ignorable_message(text)
                                    and not _is_image_attachment_metadata(text)
                                )

                                is_older_than_last_scan = (
                                    is_text_candidate
                                    and group_since_time is not None
                                    and msg_time is not None
                                    and msg_time < group_since_time - timedelta(minutes=1)
                                )

                                is_duplicate_hash = (
                                    is_text_candidate
                                    and existing_hashes
                                    and compute_hash(text, group_name) in existing_hashes
                                )

                                # Bỏ qua nếu tin nhắn này đã gửi trước mốc quét lần trước hoặc đã có trong DB
                                if is_older_than_last_scan or is_duplicate_hash:
                                    continue

                                # Smart wait: thay vì fixed sleep, chờ cho đến khi ảnh trong bubble
                                # thực sự có src attribute (lazy-load xong) trước khi quét.
                                try:
                                    img_candidates = bubble.locator("img, [style*='background-image'], [data-src], .photo-item, .chat-image")
                                    candidate_count = img_candidates.count()
                                    if candidate_count > 2:
                                        # Với cụm nhiều ảnh (album/grid > 2 ảnh), cuộn toàn bộ vào tầm nhìn và chờ Zalo nạp đầy đủ
                                        try:
                                            bubble.evaluate("""(b) => {
                                                const items = b.querySelectorAll('img, .photo-item, .chat-image, div.picture');
                                                items.forEach(el => el.scrollIntoView({ block: 'nearest', inline: 'nearest' }));
                                            }""")
                                        except Exception:
                                            pass
                                        time.sleep(0.8)
                                    elif candidate_count > 0:
                                        bubble.wait_for_selector(
                                            "img[src]:not([src='']), [style*='background-image'], [data-src]",
                                            timeout=2000,
                                            state="attached",
                                        )
                                    elif has_expanded:
                                        time.sleep(0.5)
                                except Exception:
                                    # Fallback: sleep ngắn nếu selector không xuất hiện
                                    time.sleep(0.1)

                                # Tải ảnh về máy để không phụ thuộc URL tạm của Zalo.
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

                                # Nếu bubble có ảnh nhưng nội dung text không chứa thông tin phòng trọ (không có giá và không có địa chỉ/loại phòng)
                                # thì đây là cụm ảnh của bài đăng lân cận, không phải một bài đăng mới.
                                if images and is_text_candidate:
                                    norm_candidate = _normalize_message_text(text)
                                    has_price = bool(re.search(r"\b(?:\d+(?:[.,]\d+)?\s*(?:triệu|trieu|tr|k)|giá\s*[:\-]?\s*\d)\b", norm_candidate))
                                    has_addr = bool(re.search(r"\b(?:địa chỉ|dia chi|ngõ|ngo|ngách|ngach|phố|pho|đường|duong|quận|quan|huyện|huyen|số\s*\d)\b", norm_candidate))
                                    has_room = bool(re.search(r"\b(?:phòng trọ|phong tro|studio|1n1k|2n1k|gác xép|gac xep|ccmn|căn hộ|can ho|duplex)\b", norm_candidate))
                                    if not ((has_price and (has_addr or has_room)) or (has_addr and has_room)):
                                        is_text_candidate = False

                                bubble_records.append(
                                    {
                                        "bubble_index": bubble_index,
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
                                    "_bubble_index": bubble_index,
                                }
                                group_messages.append(message)
                            except Exception:
                                continue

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
                                                group_messages[-1].get("images", []) + extra_imgs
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
                            # Chờ các request ảnh đang chạy hoàn thành trước khi quét toàn trang.
                            # networkidle = không còn request mạng nào trong 500ms → ảnh lazy-load đã xong.
                            try:
                                page.wait_for_load_state("networkidle", timeout=2500)
                            except Exception:
                                time.sleep(0.5)
                            page_images, page_image_errors = self._save_message_images(
                                page.request,
                                page.locator("body"),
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
                                image["source_bubble_index"] = (
                                    source_bubble_index - bubble_index_offset
                                )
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
                                if _retry_only is None and (image_errors or should_retry):
                                    retry_keys.add(message_key)
                                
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
