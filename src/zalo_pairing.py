import base64
import hashlib
import re
import difflib  # for text similarity
import time
import unicodedata
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import List, Dict, Any, Callable, Optional
from urllib.parse import unquote_to_bytes, urlparse

# ---------------------------------------------------------------------------
# Helper utilities for image‑handling robustness (added per plan)
# ---------------------------------------------------------------------------
import difflib  # for lightweight text similarity

def _text_similarity(a: str, b: str) -> float:
    """Return a similarity ratio between two strings (0‑1).
    Uses difflib.SequenceMatcher which is part of the stdlib.
    """
    return difflib.SequenceMatcher(None, a, b).ratio()

LOG_DIR = Path(__file__).resolve().parent.parent / "logs"


def _log_image_issue(level: str, description: str, raw_text: str, img_count: int) -> None:
    """Append a line to logs/image_issues.log.
    level: e.g. "WARN" or "MISMATCH".
    description: short message.
    raw_text: snippet of the related message (first 50 chars).
    img_count: number of images involved.
    """
    from datetime import datetime
    log_dir = LOG_DIR
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "image_issues.log"
    snippet = raw_text.replace("\n", " ")[:50].replace('"', '')
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{timestamp}] {level}: {description} – raw_text=\"{snippet}\" – images={img_count}\n"
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(line)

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

SESSION_DIR = Path(__file__).resolve().parent.parent / "data" / "zalo_session"
IMAGE_DIR = Path(__file__).resolve().parent.parent / "data" / "zalo_images"
MAX_IMAGE_SIZE_BYTES = 20 * 1024 * 1024
MIN_PHOTO_DIMENSION = 48
MAX_IMAGES_PER_ROOM = 12
PRECEDING_IMAGE_GROUPS = {
    "star homes 3 - nguồn hàng",
    "nguồn hàng 3m home",
    "nguồn hàng 3m home (04)",
}
FOLLOWING_IMAGE_GROUPS = {
    "nguồn hàng - lan gấu home",
    "new homes 03",
    "333 housing- tổng kho phòng trọ hn",
    "nguồn phòng nv home",
    "nguồn trọ 333land",
    "nguồn phòng - ctv - th homes",
    "margot realty - nguồn phòng",
}
STICKER_SEPARATOR_GROUPS = {
    "margot realty - nguồn phòng",
}
PAGE_IMAGE_ADJACENCY_GAPS = {
    "nguồn phòng - ctv - th homes": 2,
    # MARGOT REALTY: sticker -> text -> album ảnh HD (có thể tách nhiều bubble ảnh)
    "margot realty - nguồn phòng": 8,
    # NV HOME: có thể có 5-10 ảnh, video duration 00:xx, reaction, sticker mèo xen kẽ
    "nguồn phòng nv home": 15,
    # LAN GẤU HOME: có video 00:xx, chia trục 01, trục 02 và nhiều ảnh đi sau
    "nguồn hàng - lan gấu home": 25,
    # NEW HOMES 03: có nhãn Trục 01, Trục 02 và nhiều chùm ảnh theo sau
    "new homes 03": 15,
    # 333 HOUSING: có video 00:xx và nhiều ảnh đi sau
    "333 housing- tổng kho phòng trọ hn": 10,
    # 333LAND: có video 00:xx và nhiều ảnh đi sau
    "nguồn trọ 333land": 10,
    # STAR HOMES 3: ảnh gửi trước tin text, có thể nhiều bubble ảnh/video liên tiếp
    "star homes 3 - nguồn hàng": 10,
    # 3M HOME: ảnh gửi trước tin text, có thể nhiều bubble ảnh/video liên tiếp
    "nguồn hàng 3m home": 10,
    "nguồn hàng 3m home (04)": 10,
}


def _get_effective_preceding_groups() -> set:
    groups = set(PRECEDING_IMAGE_GROUPS)
    try:
        from config import load_config
        cfg = load_config()
        extra = cfg.get("zalo_preceding_image_groups") or []
        for g in extra:
            if isinstance(g, str) and g.strip():
                groups.add(g.strip().casefold())
    except Exception:
        pass
    return groups


def _get_max_images_per_room() -> int:
    try:
        from config import load_config
        cfg = load_config()
        val = int(cfg.get("max_images_per_room") or MAX_IMAGES_PER_ROOM)
        return max(1, min(30, val))
    except Exception:
        return MAX_IMAGES_PER_ROOM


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
        or host.endswith(("ava-talk.zadn.vn", "ava-grp-talk.zadn.vn", "qr-talk.zdn.vn"))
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
        unread_badge = re.fullmatch(r"\s*(?:\(\d+\+?\)|\d+\+?)\s*", suffix)
        if not any(char.isalnum() for char in prefix + suffix) or unread_badge:
            return True
    return False


def _group_label_is_truncated_match(candidate_text: str, group_name: str) -> bool:
    target = _normalize_group_label(group_name)
    min_prefix_len = min(12, max(6, len(target) - 3))
    for line in candidate_text.splitlines():
        label = _normalize_group_label(line)
        label = re.sub(r"\s+\d+\+?\s*$", "", label)
        if label.endswith("..."):
            prefix = label[:-3].rstrip()
        elif label.endswith("…"):
            prefix = label[:-1].rstrip()
        else:
            continue
        if len(prefix) >= min_prefix_len and target.startswith(prefix):
            return True
    return False


def _is_image_attachment_metadata(raw_text: str) -> bool:
    clean_raw = str(raw_text or "").replace("\xa0", " ").strip()
    # Thẻ tệp video Zalo (vd: 'Trụ c 01.mp4 10.02 MB Tải về để xem lâu dài')
    if re.search(r"\.(?:mp4|mov|avi|mkv|webm)\b.*\b(?:kb|mb|gb)\b", clean_raw, re.IGNORECASE) and (
        "tải về" in clean_raw.casefold() or len(clean_raw) <= 140
    ):
        return True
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
    raw_str = str(raw_text or "").replace("\xa0", " ")
    lines = [
        line.strip().casefold()
        for line in raw_str.splitlines()
        if line.strip()
    ]
    if not lines:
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

    if lines[0] == "tin nhắn":
        return marker_count >= 3

    if lines[0].startswith("ghi chú"):
        multi_codes = len(re.findall(r"(?im)^[ \t]*(?:mã|ma)\s*[:\-]?\s*[a-z0-9_/.-]+", raw_str)) >= 2
        multi_addrs = len(re.findall(r"(?im)^[ \t]*.*?(?:địa\s*chỉ|dia\s*chi)\s*:", raw_str)) >= 2
        if marker_count >= 2 or multi_codes or multi_addrs:
            return True

    return False


def _click_exact_group(page, group_name: str, max_attempts: int = 8) -> None:
    for attempt in range(max_attempts):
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

        if attempt < max_attempts - 1:
            time.sleep(0.35)

    raise RuntimeError(f"Không tìm thấy nhóm khớp chính xác: {group_name}")


_PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _resolve_image_file(path_str: Optional[str]) -> Optional[Path]:
    if not path_str:
        return None
    try:
        file_path = Path(path_str)
        if file_path.is_file():
            return file_path
        if not file_path.is_absolute():
            candidate = _PROJECT_ROOT / file_path
            if candidate.is_file():
                return candidate
    except OSError:
        return None
    return None


def _image_content_hash(image: Dict[str, Any]) -> Optional[str]:
    if image.get("sha256"):
        return str(image["sha256"])
    file_path = _resolve_image_file(image.get("path"))
    if not file_path:
        return None
    try:
        return hashlib.sha256(file_path.read_bytes()).hexdigest()
    except OSError:
        return None


@lru_cache(maxsize=2048)
def _compute_file_visual_signature(
    resolved_path: str, file_size: int, mtime_ns: int
):
    try:
        from PIL import Image
    except ImportError:
        return None
    try:
        with Image.open(resolved_path) as img:
            width, height = img.size
            if width <= 0 or height <= 0:
                return None
            gray = img.convert("L").resize((9, 8), Image.Resampling.BILINEAR)
            gp = list(gray.getdata())
            dhash = 0
            bit = 0
            for row in range(8):
                base = row * 9
                for col in range(8):
                    if gp[base + col] > gp[base + col + 1]:
                        dhash |= 1 << bit
                    bit += 1
            rgb_img = img.convert("RGB").resize((32, 32), Image.Resampling.BILINEAR)
            rgb32 = bytes(c for px in rgb_img.getdata() for c in px)
            return (width, height, width * height, file_size, dhash, rgb32)
    except Exception:
        return None


def _image_visual_signature(image: Dict[str, Any]):
    if not isinstance(image, dict):
        return None
    file_path = _resolve_image_file(image.get("path"))
    if not file_path:
        return None
    try:
        st = file_path.stat()
        return _compute_file_visual_signature(
            str(file_path.resolve()), st.st_size, st.st_mtime_ns
        )
    except OSError:
        return None


def _is_visual_duplicate_signature(sig1, sig2) -> bool:
    if not sig1 or not sig2:
        return False
    w1, h1, _, _, dh1, rgb1 = sig1
    w2, h2, _, _, dh2, rgb2 = sig2
    if abs((w1 / h1) - (w2 / h2)) > 0.03:
        return False
    if bin(dh1 ^ dh2).count("1") > 4:
        return False
    if len(rgb1) != len(rgb2) or not rgb1:
        return False
    mae = sum(abs(a - b) for a, b in zip(rgb1, rgb2)) / len(rgb1)
    return mae <= 4.5


def _dedupe_images(
    images: List[Dict[str, Any]],
    max_images: Optional[int] = None,
) -> List[Dict[str, Any]]:
    unique_images = []
    unique_sigs = []
    seen_identities = set()
    seen_hashes = set()
    for image in images:
        if not isinstance(image, dict):
            continue
        identities = [
            value
            for value in (
                image.get("path"),
                image.get("url"),
                image.get("source_url"),
            )
            if value
        ]
        if any(identity in seen_identities for identity in identities):
            continue
        content_hash = _image_content_hash(image)
        if content_hash and content_hash in seen_hashes:
            continue
        if not identities and not content_hash:
            continue

        visual_sig = _image_visual_signature(image)
        if visual_sig is not None:
            dup_index = next(
                (
                    idx
                    for idx, existing_sig in enumerate(unique_sigs)
                    if existing_sig is not None
                    and _is_visual_duplicate_signature(existing_sig, visual_sig)
                ),
                None,
            )
            if dup_index is not None:
                seen_identities.update(identities)
                if content_hash:
                    seen_hashes.add(content_hash)
                old_sig = unique_sigs[dup_index]
                # Ưu tiên giữ bản ảnh độ phân giải cao hơn (HD từ Photo Viewer thay vì thumbnail)
                if (visual_sig[2], visual_sig[3]) > (old_sig[2], old_sig[3]):
                    unique_images[dup_index] = image
                    unique_sigs[dup_index] = visual_sig
                continue

        if max_images is not None and len(unique_images) >= max_images:
            continue
        seen_identities.update(identities)
        if content_hash:
            seen_hashes.add(content_hash)
        unique_images.append(image)
        unique_sigs.append(visual_sig)
    return unique_images


_REACTION_TOKEN_ONLY_RE = re.compile(
    r"(?:^|\s)(?:/-[A-Za-z]+|:[()><oODPpdSshH=~-]+|<3|(?<!\w):[-=]?[A-Za-z]+|:[()]+)(?=\s|$)",
    re.IGNORECASE,
)
_REACTION_TOKEN_RE = re.compile(
    r"(?:^|\s)(?:/-[A-Za-z]+|:[()><oODPpdSshH=~-]+|<3|(?<!\w):[-=]?[A-Za-z]+|:[()]+|\d+)(?=\s|$)",
    re.IGNORECASE,
)
_UNICODE_REACTION_LINE_RE = re.compile(
    r"^(?=.*[\U0001F300-\U0001FAFF\u2600-\u27BF])[\s\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F\u200D\d]+$"
)
_EXPAND_BTN_LINE_RE = re.compile(r"^(?:xem\s+thêm|see\s+more)$", re.IGNORECASE)


def strip_zalo_ui_noise(text: str, multiline: bool = False) -> str:
    """Loại bỏ nhiễu giao diện Zalo (thanh reaction, số lượt react, giờ gửi, nút Xem thêm, marker 'a')."""
    raw = str(text or "").replace("\xa0", " ")
    if not raw.strip():
        return ""
    has_reaction_marker = bool(_REACTION_TOKEN_ONLY_RE.search(raw))
    raw_lines = [line.strip() for line in raw.splitlines() if line.strip()]
    if raw_lines and raw_lines[0].casefold() == "a":
        raw_lines.pop(0)
    # Cắt từ cuối các dòng chỉ gồm reaction, số đếm lượt react, giờ hoặc nút Xem thêm
    while raw_lines:
        tail = raw_lines[-1]
        tail_no_rx = _REACTION_TOKEN_ONLY_RE.sub(" ", tail).strip()
        tail_no_ts = re.sub(r"\b\d{1,2}:\d{2}(?::\d{2})?\b", "", tail_no_rx).strip()
        is_react_count = bool(
            has_reaction_marker
            and re.fullmatch(r"\d{1,3}", tail_no_ts)
            and (len(tail_no_ts) <= 2 or len(raw_lines) > 1)
        )
        if (
            not tail_no_ts
            or is_react_count
            or _EXPAND_BTN_LINE_RE.match(tail_no_ts)
            or (len(tail_no_ts) <= 20 and _UNICODE_REACTION_LINE_RE.match(tail_no_ts) and not re.search(r"[A-Za-zÀ-ỹ]", tail_no_ts))
        ):
            raw_lines.pop()
            continue
        break
    cleaned_lines = []
    for line in raw_lines:
        no_rx = _REACTION_TOKEN_ONLY_RE.sub(" ", line)
        no_ts = re.sub(r"\b\d{1,2}:\d{2}(?::\d{2})?\b", " ", no_rx)
        compact = " ".join(no_ts.split()).strip()
        if not compact or _EXPAND_BTN_LINE_RE.match(compact):
            continue
        cleaned_lines.append(compact)
    if multiline:
        return "\n".join(cleaned_lines).strip()
    return " ".join(cleaned_lines).strip()


def _strip_reaction_tokens(text: str) -> str:
    """Loại bỏ các ký tự thanh reaction của Zalo; trả về chuỗi rỗng nếu chỉ là reaction."""
    raw = str(text or "").replace("\xa0", " ").strip()
    if not raw:
        return ""
    has_reaction_marker = bool(_REACTION_TOKEN_ONLY_RE.search(raw))
    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    while lines:
        tail = lines[-1]
        tail_no_rx = _REACTION_TOKEN_ONLY_RE.sub(" ", tail).strip()
        is_react_count = bool(
            has_reaction_marker
            and re.fullmatch(r"\d{1,3}", tail_no_rx)
            and (len(tail_no_rx) <= 2 or len(lines) > 1)
        )
        if (
            not tail_no_rx
            or is_react_count
            or (len(tail_no_rx) <= 20 and _UNICODE_REACTION_LINE_RE.match(tail_no_rx) and not re.search(r"[A-Za-zÀ-ỹ]", tail_no_rx))
        ):
            lines.pop()
            continue
        break
    cleaned_lines = []
    for line in lines:
        no_rx = _REACTION_TOKEN_ONLY_RE.sub(" ", line)
        compact = " ".join(no_rx.split()).strip()
        if not compact:
            continue
        cleaned_lines.append(compact)
    return "\n".join(cleaned_lines).strip()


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
            _strip_reaction_tokens(message.get("raw_text", ""))
            for message in source_messages
            if _strip_reaction_tokens(message.get("raw_text", ""))
        ),
        "images": images,
        "image_errors": errors,
        "_unmatched_images": True,
    }


def _normalize_message_text(text: str) -> str:
    return strip_zalo_ui_noise(text, multiline=False).casefold()


def _extract_sender_uid_token(msg: Dict[str, Any]) -> str:
    uid = str(msg.get("_sender_uid") or msg.get("sender_uid") or "").strip()
    if uid:
        return uid.casefold()
    s = str(msg.get("sender") or "").strip().casefold()
    if s.startswith("uid:"):
        return s
    return ""


def _is_sender_compatible(target_msg: Dict[str, Any], candidate_msg: Dict[str, Any]) -> bool:
    """Kiểm tra hai bubble có tương thích người gửi không (ưu tiên đối chiếu sender_uid nếu cả hai đều có)."""
    u1 = _extract_sender_uid_token(target_msg)
    u2 = _extract_sender_uid_token(candidate_msg)
    if u1 and u2:
        return u1 == u2
    s1 = _normalize_message_text(target_msg.get("sender", ""))
    s2 = _normalize_message_text(candidate_msg.get("sender", ""))
    generic = {"", "thành viên nhóm", "zalo", "người dùng"}
    if s1.startswith("uid:") or s2.startswith("uid:"):
        # Một bên có uid:xxx, bên kia là tên hiển thị (do tin gộp không có avatar) -> cho phép nếu một bên chưa có uid
        if not u1 or not u2:
            return True
    if s1 in generic or s2 in generic:
        return True
    return s1 == s2


def _has_confirmed_same_sender(msg_a: Dict[str, Any], msg_b: Dict[str, Any]) -> bool:
    u1 = _extract_sender_uid_token(msg_a)
    u2 = _extract_sender_uid_token(msg_b)
    if u1 and u2 and u1 == u2:
        return True
    s1 = _normalize_message_text(msg_a.get("sender", ""))
    s2 = _normalize_message_text(msg_b.get("sender", ""))
    generic = {"", "thành viên nhóm", "zalo", "người dùng"}
    return bool(s1 not in generic and s2 not in generic and s1 == s2)


_LISTING_CODE_RE = re.compile(
    r"(?:^|[\s(\[,\"'🌹🌷🌺✨📍🏠🏡🏢])(?:mã|ma)(?:\s*[:\-]\s*|\s+)([a-z0-9][a-z0-9_/\-\.]{0,48}(?:\s+\d{2,5})?)(?=$|[\s,;\)\].!?\"'])",
    re.IGNORECASE,
)


def _extract_listing_codes(text: str) -> set:
    """Trích xuất mã tin phòng trọ hợp lệ (loại bỏ từ thông dụng như 'max', 'mai')."""
    norm = _normalize_message_text(text)
    if not norm:
        return set()
    codes = set()
    for match in _LISTING_CODE_RE.findall(norm):
        cleaned = re.sub(r"\s+", "", match.strip("._-/")).casefold()
        if len(cleaned) >= 2 and any(ch.isdigit() for ch in cleaned):
            codes.add(cleaned)
    return codes


def _extract_listing_locations(norm_text: str) -> set:
    locs = set()
    for m in re.findall(r"(?:địa\s*chỉ|dia\s*chi)\s*[:\-]?\s*([^\n\r\.\–\-]+)", norm_text):
        clean = m.strip()
        for part in clean.split(","):
            part_clean = part.strip()
            if len(part_clean) >= 4 and not re.fullmatch(r"số\s*\d+[a-z]?", part_clean):
                locs.add(part_clean)
    for m in re.findall(
        r"\b(?:ngõ|ngách|đường|phố|hẻm)\s+([0-9a-z\s/]{3,30}?)(?=[,\n\.\-\(\)]|\s+(?:oto|ô\s*tô|oto\s*đỗ|giá|p\d|phòng|$))",
        norm_text,
    ):
        loc_clean = m.strip()
        if len(loc_clean) >= 3 and not re.fullmatch(r"\d+", loc_clean):
            locs.add(loc_clean)
    return locs


def _has_shared_listing_identity(msg_a: Dict[str, Any], msg_b: Dict[str, Any]) -> bool:
    t1 = _normalize_message_text(msg_a.get("raw_text", ""))
    t2 = _normalize_message_text(msg_b.get("raw_text", ""))
    if not t1 or not t2:
        return False
    codes1 = _extract_listing_codes(t1)
    codes2 = _extract_listing_codes(t2)
    if not (codes1 and codes2 and (codes1 & codes2)):
        return False
    locs1 = _extract_listing_locations(t1)
    locs2 = _extract_listing_locations(t2)
    if locs1 and locs2:
        has_overlap = any(loc in t2 for loc in locs1) or any(loc in t1 for loc in locs2)
        if not has_overlap:
            return False
    return True


def _is_time_compatible(
    target_msg: Dict[str, Any],
    candidate_msg: Dict[str, Any],
    direction: str = "following",
    max_gap_minutes: Optional[int] = None,
) -> bool:
    """Kiểm tra mốc thời gian gửi giữa bài đăng và bubble ảnh có nằm trong cửa sổ hợp lệ không."""
    t_target = target_msg.get("_msg_time")
    t_cand = candidate_msg.get("_msg_time")
    if not isinstance(t_target, datetime) or not isinstance(t_cand, datetime):
        return True
    if _has_shared_listing_identity(target_msg, candidate_msg):
        return True
    if max_gap_minutes is None:
        if _has_confirmed_same_sender(target_msg, candidate_msg):
            if candidate_msg.get("_grouped_with_prev") or target_msg.get("_grouped_with_prev"):
                # Các bubble nằm trong cùng cụm gộp trực tiếp của Zalo (không có avatar mới xen giữa) -> cho phép tới 35 phút khi tải video/album nặng
                max_gap_minutes = 35
            else:
                max_gap_minutes = 10
        else:
            max_gap_minutes = 2
    if direction == "following":
        diff_seconds = (t_cand - t_target).total_seconds()
    else:
        diff_seconds = (t_target - t_cand).total_seconds()
    if diff_seconds < -30:
        return False
    return diff_seconds <= max_gap_minutes * 60


def _is_different_listing_boundary(text: str, current_target_text: str) -> bool:
    """Kiểm tra xem một tin nhắn có phải là ranh giới của một bài đăng / bảng giá khác
    so với bài đăng hiện đang gom ảnh hay không."""
    text = _strip_reaction_tokens(text)
    if not text or not current_target_text:
        return False

    if (
        is_out_of_stock_message(text)
        or is_master_lease_solicitation(text)
        or is_group_invite_message(text)
        or is_sales_push_notice(text)
        or is_onboarding_or_policy_notice(text)
    ):
        # Ngoại trừ tin hô hào trích dẫn chính mã/địa chỉ đang gom ảnh (call-to-action cuối bài)
        codes_msg = _extract_listing_codes(text)
        codes_target = _extract_listing_codes(current_target_text)
        if is_sales_push_notice(text) and codes_msg and codes_target and (codes_msg & codes_target):
            return False
        return True

    norm_text = _normalize_message_text(text)
    norm_target = _normalize_message_text(current_target_text)

    # Cùng một nội dung bài đăng (hoặc chỉ khác phần tên người gửi/reaction bọc ngoài) -> không phải ranh giới khác
    if norm_text == norm_target:
        return False
    if (
        len(norm_target) >= 40
        and norm_target in norm_text
        and len(norm_text) - len(norm_target) <= 45
        and not _has_multiple_listing_addresses(text)
    ):
        return False
    if (
        len(norm_text) >= 40
        and norm_text in norm_target
        and len(norm_target) - len(norm_text) <= 45
        and not _has_multiple_listing_addresses(current_target_text)
    ):
        return False

    # 1. Bảng giá dịch vụ của tòa nhà khác hoặc bài độc lập
    if re.search(r"\bbảng\s*giá(?:\s*dịch\s*vụ)?\b", norm_text):
        target_first_line = norm_target.splitlines()[0] if norm_target.splitlines() else ""
        if "bảng giá" not in target_first_line:
            return True

    # 2. Mã tin (ví dụ Ts496 vs Ts975, NVH389 vs NVH401) và kiểm tra xung đột địa chỉ khi dùng chung mã giỏ hàng (NH434, Q23...)
    codes_msg = _extract_listing_codes(norm_text)
    codes_target = _extract_listing_codes(norm_target)
    locs_msg = _extract_listing_locations(norm_text)
    locs_target = _extract_listing_locations(norm_target)
    has_loc_conflict = False
    if locs_msg and locs_target:
        has_overlap = any(loc in norm_target for loc in locs_msg) or any(loc in norm_text for loc in locs_target)
        if not has_overlap:
            has_loc_conflict = True
    if has_loc_conflict:
        return True

    same_listing_code = bool(codes_msg and codes_target and (codes_msg & codes_target))
    if codes_msg and codes_target and not same_listing_code:
        return True

    # 3. Mở đầu bài đăng phòng trọ mới với các biểu tượng hoặc tiêu đề đặc trưng
    # (bỏ qua nếu caption ảnh nhắc lại đúng mã phòng đang gom)
    if not same_listing_code:
        new_post_indicators = [
            r"^(?:💰|🏡|🏠|🎯|📍|🏢|🏬|🌹|🌷|🌺|✨|\ud83c\udf39)\s*(?:phòng|căn\s*hộ|studio|ccmn|khu|\d+\s*%|mã|địa\s*chỉ|tưng\s*bừng|chỉ\s*còn|còn\s*duy\s*nhất)",
            r"^(?:mã|ma)\s*[:\-]?\s*[a-z0-9_\-]+",
            r"^(?:💳\s*giá|✧\s*phòng|📍\s*địa\s*chỉ|🏠\s*địa\s*chỉ)\s*:",
            r"^(?:tưng\s*bừng\s*khai\s*trương|khai\s*trương\s*toà\s*nhà|chỉ\s*còn\s*duy\s*nhất|còn\s*duy\s*nhất\s*\d*\s*phòng)",
        ]
        for pattern in new_post_indicators:
            if re.search(pattern, norm_text):
                return True

    # 4. Ngưỡng mô tả giá + loại phòng/diện tích riêng (>= 25 ký tự) không phải nhãn trục ngắn
    is_short_axis = bool(
        len(norm_text) <= 65
        and (
            re.match(r"^(?:trục|truc|p\.?\s*\d+|phòng\s*\d+|phong\s*\d+|căn\s*\d+|can\s*\d+|tầng\s*\d+|tang\s*\d+|mẫu\s*\d+|mau\s*\d+)\b", norm_text)
            or re.fullmatch(r"\d{3,4}[a-z]?(?:\s*[-–:]\s*\d+(?:[.,]\d+)?\s*(?:tr|triệu|trieu|k))?", norm_text)
        )
    )
    if not is_short_axis and len(norm_text) >= 25:
        has_price_signal = bool(re.search(r"\b\d+(?:[.,]\d+)?\s*(?:triệu|trieu|tr)\b", norm_text))
        has_room_signal = bool(
            re.search(r"\b(?:phòng|phong|studio|1n1k|2n1k|duplex|ccmn|căn hộ|can ho|\d+\s*m2|tầng\s*\d|tang\s*\d)\b", norm_text)
        )
        if has_price_signal and has_room_signal:
            if not same_listing_code:
                return True

    return False


def _attach_preceding_images(
    messages: List[Dict[str, Any]],
) -> tuple:
    max_images = _get_max_images_per_room()
    pending_messages = []
    paired_messages = []
    unmatched_messages = []
    for msg_idx, source_message in enumerate(messages):
        if source_message.get("_is_duplicate_listing"):
            # Bài phòng cũ đã tồn tại trong DB -> hủy pending_messages thuộc bài cũ này (không đẩy vào unmatched)
            pending_messages = []
            continue
        if source_message.get("_is_boundary_only"):
            if pending_messages:
                unmatched = _unmatched_image_message(
                    pending_messages[0].get("group_name", ""),
                    pending_messages,
                )
                if unmatched:
                    unmatched_messages.append(unmatched)
            pending_messages = []
            continue
        if source_message.get("_is_sender_marker"):
            if pending_messages and (
                not _is_sender_compatible(pending_messages[-1], source_message)
                or not _is_time_compatible(source_message, pending_messages[-1], direction="preceding")
            ):
                unmatched = _unmatched_image_message(
                    pending_messages[0].get("group_name", ""),
                    pending_messages,
                )
                if unmatched:
                    unmatched_messages.append(unmatched)
                pending_messages = []
            continue
        message = dict(source_message)
        if not message.get("_is_text_candidate", False):
            if pending_messages:
                last_p = pending_messages[-1]
                if (
                    not _is_sender_compatible(last_p, message)
                    or (
                        not message.get("_grouped_with_prev")
                        and isinstance(last_p.get("_msg_time"), datetime)
                        and isinstance(message.get("_msg_time"), datetime)
                        and abs((message["_msg_time"] - last_p["_msg_time"]).total_seconds()) > 300
                    )
                ):
                    unmatched = _unmatched_image_message(
                        pending_messages[0].get("group_name", ""),
                        pending_messages,
                    )
                    if unmatched:
                        unmatched_messages.append(unmatched)
                    pending_messages = []
            if message.get("images") or message.get("image_errors"):
                has_upcoming_candidate = False
                for nxt in messages[msg_idx + 1:]:
                    if nxt.get("_is_boundary_only") or nxt.get("_is_duplicate_listing"):
                        break
                    if nxt.get("_is_sender_marker"):
                        if not _is_sender_compatible(message, nxt):
                            break
                        continue
                    if nxt.get("_is_text_candidate"):
                        if _is_sender_compatible(message, nxt) and _is_time_compatible(nxt, message, direction="preceding"):
                            has_upcoming_candidate = True
                        break
                has_explicit_same_code = bool(
                    paired_messages
                    and _has_shared_listing_identity(paired_messages[-1], message)
                )
                can_attach_trailing = (
                    paired_messages
                    and not pending_messages
                    and _has_confirmed_same_sender(paired_messages[-1], message)
                    and (
                        has_explicit_same_code
                        or (
                            len(paired_messages[-1].get("images", [])) == 0
                            and not has_upcoming_candidate
                            and message.get("_grouped_with_prev")
                        )
                    )
                    and _is_time_compatible(paired_messages[-1], message, direction="following", max_gap_minutes=2)
                    and (
                        not isinstance(paired_messages[-1].get("_msg_time"), datetime)
                        or not isinstance(message.get("_msg_time"), datetime)
                        or (message["_msg_time"] - paired_messages[-1]["_msg_time"]).total_seconds() <= 90
                    )
                    and not _is_different_listing_boundary(
                        message.get("raw_text", ""),
                        paired_messages[-1].get("raw_text", ""),
                    )
                )
                if can_attach_trailing:
                    paired_messages[-1]["images"] = _dedupe_images(
                        paired_messages[-1].get("images", []) + message.get("images", []),
                        max_images=max_images,
                    )
                    paired_messages[-1]["image_errors"] = list(dict.fromkeys(
                        paired_messages[-1].get("image_errors", []) + message.get("image_errors", [])
                    ))
                    continue
                pending_messages.append(message)
            else:
                norm_gap_text = _normalize_message_text(message.get("raw_text", ""))
                is_short_label = (
                    len(norm_gap_text) <= 65
                    and bool(re.match(r"^(?:trục|truc|p\.?\s*\d+|phòng\s*\d+|phong\s*\d+|căn\s*\d+|can\s*\d+|tầng\s*\d+|tang\s*\d+|mẫu\s*\d+|mau\s*\d+|video|clip|ảnh)\b", norm_gap_text))
                )
                is_non_listing_gap = (
                    len(norm_gap_text) >= 25
                    and not is_short_label
                    and not _is_image_attachment_metadata(message.get("raw_text", ""))
                    and bool(_strip_reaction_tokens(message.get("raw_text", "")))
                )
                if is_non_listing_gap or _is_different_listing_boundary(
                    message.get("raw_text", ""),
                    (pending_messages[-1].get("raw_text") or "__listing__") if pending_messages else "__listing__",
                ):
                    if pending_messages:
                        unmatched = _unmatched_image_message(
                            pending_messages[0].get("group_name", ""),
                            pending_messages,
                        )
                        if unmatched:
                            unmatched_messages.append(unmatched)
                        pending_messages = []
            continue

        valid_pending = []
        for pending in pending_messages:
            p_text = pending.get("raw_text", "")
            if (
                _is_different_listing_boundary(p_text, message.get("raw_text", ""))
                or not _is_sender_compatible(message, pending)
                or not _is_time_compatible(message, pending, direction="preceding")
            ):
                # Tin pending này là bài/người/thời điểm khác -> gửi những pending trước đó ra unmatched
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
            + message.get("images", []),
            max_images=max_images,
        )
        message["image_errors"] = [
            error
            for pending in valid_pending
            for error in pending.get("image_errors", [])
        ] + message.get("image_errors", [])
        if not message.get("images") and not message.get("image_errors"):
            _safe_print(f"[WARN] Message '{message.get('raw_text','').splitlines()[0][:30]}…' có thể thiếu ảnh.")
            _log_image_issue("WARN", "Missing images for text candidate", message.get('raw_text',''), 0)
        pending_messages = []
        paired_messages.append(message)
    if pending_messages:
        if paired_messages and len(paired_messages[-1].get("images", [])) == 0:
            last_target = paired_messages[-1]
            remaining_unmatched = []
            for pending in pending_messages:
                if (
                    not _is_different_listing_boundary(
                        pending.get("raw_text", ""),
                        last_target.get("raw_text", ""),
                    )
                    and _is_sender_compatible(last_target, pending)
                    and _is_time_compatible(last_target, pending, direction="following")
                ):
                    last_target["images"] = _dedupe_images(
                        last_target.get("images", []) + pending.get("images", []),
                        max_images=max_images,
                    )
                    last_target["image_errors"] = list(dict.fromkeys(
                        last_target.get("image_errors", []) + pending.get("image_errors", [])
                    ))
                else:
                    remaining_unmatched.append(pending)
            pending_messages = remaining_unmatched
        if pending_messages:
            unmatched = _unmatched_image_message(
                pending_messages[0].get("group_name", ""),
                pending_messages,
            )
            if unmatched:
                unmatched_messages.append(unmatched)
    return paired_messages, unmatched_messages


def _is_soft_sub_label_in_context(
    boundary_msg: Dict[str, Any],
    current_target: Optional[Dict[str, Any]],
    upcoming_messages: List[Dict[str, Any]],
) -> bool:
    """Lưới an toàn cho nhóm ảnh-gửi-sau: tin ngắn không phải ranh giới cứng, cùng người gửi,
    cách bài đăng <= 2 phút và nằm ngay trước bubble ảnh thì coi là nhãn phụ chứ không cắt ranh giới."""
    if current_target is None:
        return False
    if boundary_msg.get("_is_duplicate_listing") or boundary_msg.get("_is_cutoff_skip"):
        return False
    raw_b = str(boundary_msg.get("raw_text") or "")
    if (
        is_out_of_stock_message(raw_b)
        or is_master_lease_solicitation(raw_b)
        or is_group_invite_message(raw_b)
        or is_sales_push_notice(raw_b)
        or is_onboarding_or_policy_notice(raw_b)
    ):
        return False
    norm_b = _normalize_message_text(raw_b)
    if len(norm_b) > 95:
        return False
    if (
        re.search(r"\b(?:mã|ma)\s*[:\-]?\s*[a-z0-9]|\b(?:địa chỉ|dia chi|đ/c)\b", norm_b)
        or any(em in raw_b for em in ("🌷", "🌹", "🌺"))
    ):
        return False
    if not _is_sender_compatible(current_target, boundary_msg):
        return False
    if not _is_time_compatible(current_target, boundary_msg, direction="following", max_gap_minutes=5):
        return False
    for nxt in upcoming_messages:
        if nxt.get("_is_sender_marker"):
            if not _is_sender_compatible(current_target, nxt):
                return False
            continue
        if nxt.get("_is_text_candidate") or nxt.get("_is_boundary_only") or nxt.get("_is_duplicate_listing"):
            return False
        return bool(nxt.get("images") or nxt.get("image_errors"))
    return False


def _attach_following_images(
    messages: List[Dict[str, Any]],
    group_name: str = "",
) -> tuple:
    max_images = _get_max_images_per_room()
    paired_messages = []
    unmatched_messages = []
    current_target = None
    previous_target = None
    last_attached_time = None
    leading_orphan_images = []
    is_sticker_separator_group = bool(
        group_name and _is_group_in_set(group_name, STICKER_SEPARATOR_GROUPS)
    )

    skip_following_of_duplicate = False
    duplicate_anchor_msg = None

    def _flush_leading_orphans():
        if not leading_orphan_images:
            return
        unmatched = _unmatched_image_message(
            leading_orphan_images[0].get("group_name", group_name),
            leading_orphan_images,
        )
        if unmatched:
            unmatched_messages.append(unmatched)
        leading_orphan_images.clear()

    for msg_idx, source_message in enumerate(messages):
        if source_message.get("_is_sticker_separator"):
            _flush_leading_orphans()
            skip_following_of_duplicate = False
            duplicate_anchor_msg = None
            if current_target is not None and (
                is_sticker_separator_group or len(current_target.get("images", [])) > 0
            ):
                current_target = None
                previous_target = None
                last_attached_time = None
            continue
        if source_message.get("_is_duplicate_listing"):
            _flush_leading_orphans()
            current_target = None
            previous_target = None
            last_attached_time = None
            skip_following_of_duplicate = True
            duplicate_anchor_msg = source_message
            continue
        if source_message.get("_is_boundary_only"):
            if _is_soft_sub_label_in_context(source_message, current_target, messages[msg_idx + 1:]):
                continue
            skip_following_of_duplicate = False
            duplicate_anchor_msg = None
            _flush_leading_orphans()
            current_target = None
            previous_target = None
            last_attached_time = None
            continue
        if source_message.get("_is_sender_marker"):
            if skip_following_of_duplicate and duplicate_anchor_msg is not None and (
                not _is_sender_compatible(duplicate_anchor_msg, source_message)
                or not _is_time_compatible(duplicate_anchor_msg, source_message, direction="following")
            ):
                skip_following_of_duplicate = False
                duplicate_anchor_msg = None
            if leading_orphan_images and (
                not _is_sender_compatible(leading_orphan_images[-1], source_message)
                or not _is_time_compatible(source_message, leading_orphan_images[-1], direction="preceding")
            ):
                _flush_leading_orphans()
            if current_target is not None and (
                not _is_sender_compatible(current_target, source_message)
                or not _is_time_compatible(current_target, source_message, direction="following")
            ):
                current_target = None
                previous_target = None
                last_attached_time = None
            continue
        message = dict(source_message)
        message["images"] = list(source_message.get("images", []))
        message["image_errors"] = list(source_message.get("image_errors", []))
        if skip_following_of_duplicate and not message.get("_is_text_candidate", False):
            if (
                duplicate_anchor_msg is not None
                and _is_sender_compatible(duplicate_anchor_msg, message)
                and _is_time_compatible(duplicate_anchor_msg, message, direction="following")
                and not _is_different_listing_boundary(
                    message.get("raw_text", ""),
                    duplicate_anchor_msg.get("raw_text", ""),
                )
            ):
                # Bỏ qua ảnh đi kèm phòng cũ đã quét ở lần trước
                continue
            skip_following_of_duplicate = False
            duplicate_anchor_msg = None
        if message.get("_is_text_candidate", False):
            skip_following_of_duplicate = False
            duplicate_anchor_msg = None
            has_following_own_images = False
            for nxt in messages[msg_idx + 1:]:
                if nxt.get("_is_boundary_only") or nxt.get("_is_duplicate_listing") or nxt.get("_is_text_candidate"):
                    break
                if nxt.get("_is_sticker_separator"):
                    if is_sticker_separator_group:
                        break
                    continue
                if nxt.get("_is_sender_marker"):
                    if not _is_sender_compatible(message, nxt):
                        break
                    continue
                if (nxt.get("images") or nxt.get("image_errors")) and _is_sender_compatible(message, nxt) and _is_time_compatible(message, nxt, direction="following"):
                    has_following_own_images = True
                    break
            if leading_orphan_images and not message.get("images") and not has_following_own_images:
                valid_orphans = [
                    orp for orp in leading_orphan_images
                    if (
                        _has_confirmed_same_sender(message, orp)
                        and _is_time_compatible(message, orp, direction="preceding", max_gap_minutes=3)
                        and not _is_different_listing_boundary(orp.get("raw_text", ""), message.get("raw_text", ""))
                    )
                ]
                if len(valid_orphans) == len(leading_orphan_images):
                    message["images"] = _dedupe_images(
                        [img for orp in valid_orphans for img in orp.get("images", [])] + message["images"],
                        max_images=max_images,
                    )
                    message["image_errors"] = list(dict.fromkeys(
                        [err for orp in valid_orphans for err in orp.get("image_errors", [])] + message["image_errors"]
                    ))
                    leading_orphan_images.clear()
                else:
                    _flush_leading_orphans()
            else:
                _flush_leading_orphans()
            previous_target = current_target
            paired_messages.append(message)
            current_target = paired_messages[-1]
            last_attached_time = current_target.get("_msg_time")
        elif current_target is not None:
            # Nếu Phòng A (current_target) chưa có ảnh, gặp ảnh mở cụm .chat-item mới (_grouped_with_prev=False)
            # mà ngay sau đó (cùng cụm gộp, <= 60s) là bài chữ Phòng B chưa có ảnh riêng -> nhường cho Phòng B
            if (
                len(current_target.get("images", [])) == 0
                and (message.get("images") or message.get("image_errors"))
                and not message.get("_grouped_with_prev")
                and not message.get("grouped_with_prev")
            ):
                yield_to_next_room = False
                for nxt_idx in range(msg_idx + 1, len(messages)):
                    nxt = messages[nxt_idx]
                    if nxt.get("_is_boundary_only") or nxt.get("_is_duplicate_listing") or nxt.get("_is_sticker_separator"):
                        break
                    if nxt.get("_is_text_candidate"):
                        if (
                            (nxt.get("_grouped_with_prev") or nxt.get("grouped_with_prev"))
                            and _is_sender_compatible(message, nxt)
                            and _is_time_compatible(nxt, message, direction="preceding", max_gap_minutes=1)
                            and not nxt.get("images")
                        ):
                            nxt_has_following_own_images = False
                            for after_nxt in messages[nxt_idx + 1:]:
                                if after_nxt.get("_is_boundary_only") or after_nxt.get("_is_duplicate_listing") or after_nxt.get("_is_sticker_separator") or after_nxt.get("_is_text_candidate"):
                                    break
                                if after_nxt.get("_is_sender_marker"):
                                    if not _is_sender_compatible(nxt, after_nxt):
                                        break
                                    continue
                                if not (after_nxt.get("_grouped_with_prev") or after_nxt.get("grouped_with_prev")):
                                    break
                                if after_nxt.get("images") and _is_sender_compatible(nxt, after_nxt) and _is_time_compatible(nxt, after_nxt, direction="following", max_gap_minutes=1):
                                    nxt_has_following_own_images = True
                                    break
                            if not nxt_has_following_own_images:
                                yield_to_next_room = True
                        break
                    if not (nxt.get("_grouped_with_prev") or nxt.get("grouped_with_prev")):
                        break
                if yield_to_next_room:
                    current_target = None
                    previous_target = None
                    last_attached_time = None
                    leading_orphan_images.append(message)
                    continue
            raw_text = message.get("raw_text", "")
            msg_t = message.get("_msg_time")
            inter_bubble_ok = True
            if (
                len(current_target.get("images", [])) > 0
                and not message.get("_grouped_with_prev")
                and isinstance(last_attached_time, datetime)
                and isinstance(msg_t, datetime)
                and (msg_t - last_attached_time).total_seconds() > 300
            ):
                inter_bubble_ok = False
            compatible = (
                inter_bubble_ok
                and not _is_different_listing_boundary(raw_text, current_target.get("raw_text", ""))
                and _is_sender_compatible(current_target, message)
                and _is_time_compatible(current_target, message, direction="following")
            )
            if not compatible:
                # Gặp ranh giới bài viết/người gửi/thời điểm khác -> Đóng target ngay
                current_target = None
                previous_target = None
                last_attached_time = None
                if message.get("images") or message.get("image_errors"):
                    unmatched = _unmatched_image_message(
                        message.get("group_name", ""),
                        [message],
                    )
                    if unmatched:
                        unmatched_messages.append(unmatched)
            else:
                current_target["images"] = _dedupe_images(
                    current_target["images"] + message["images"],
                    max_images=max_images,
                )
                current_target["image_errors"] = list(dict.fromkeys(
                    current_target["image_errors"] + message["image_errors"]
                ))
                if isinstance(msg_t, datetime):
                    last_attached_time = msg_t
        elif message.get("images") or message.get("image_errors"):
            # Ảnh không có target hiện tại -> thử ghép vào bài phòng ngay trước đó
            # (trường hợp ảnh gửi xen kẽ giữa 2 bài đăng, thuộc bài trước)
            if (
                previous_target is not None
                and not _is_different_listing_boundary(
                    message.get("raw_text", ""),
                    previous_target.get("raw_text", ""),
                )
                and _is_sender_compatible(previous_target, message)
                and _is_time_compatible(previous_target, message, direction="following")
            ):
                previous_target["images"] = _dedupe_images(
                    previous_target["images"] + message["images"],
                    max_images=max_images,
                )
                previous_target["image_errors"] = list(dict.fromkeys(
                    previous_target["image_errors"] + message["image_errors"]
                ))
            else:
                if previous_target is None and current_target is None:
                    leading_orphan_images.append(message)
                else:
                    unmatched = _unmatched_image_message(
                        message.get("group_name", ""),
                        [message],
                    )
                    if unmatched:
                        unmatched_messages.append(unmatched)
    _flush_leading_orphans()
    for m in paired_messages:
        if not m.get("images") and not m.get("image_errors"):
            _safe_print(f"[WARN] Text candidate '{m.get('raw_text','').splitlines()[0][:30]}…' có thể thiếu ảnh.")
            _log_image_issue("WARN", "Missing images for text candidate", m.get("raw_text", ""), 0)
    return paired_messages, unmatched_messages


def _is_group_in_set(group_name: str, group_set: set) -> bool:
    norm = _normalize_group_label(group_name)
    for target in group_set:
        norm_target = _normalize_group_label(target)
        if norm == norm_target or norm_target in norm or norm in norm_target:
            return True
    return False


def _canonical_sender_key(msg: Dict[str, Any]) -> str:
    """Trả về khóa định danh duy nhất cho người gửi (ưu tiên sender_uid, sau đó tên hiển thị)."""
    uid = _extract_sender_uid_token(msg)
    if uid:
        return uid
    s = _normalize_message_text(msg.get("sender", ""))
    if s not in {"", "thành viên nhóm", "zalo", "người dùng"}:
        return f"name:{s}"
    return ""


def _propagate_grouped_senders(messages: List[Dict[str, Any]], is_preceding: bool = False) -> None:
    """Trong Zalo Web, các bubble liên tiếp của cùng 1 người gửi được gộp vào cùng cụm (.chat-item không lặp lại tên/avatar).
    Lan truyền tên người gửi và _sender_uid cho các bubble gộp kế tiếp để kiểm tra sender/time chính xác."""
    generic = {"", "thành viên nhóm", "zalo", "người dùng"}
    last_name = ""
    last_uid = ""
    for msg in messages:
        raw_s = str(msg.get("sender") or "").strip()
        norm_s = _normalize_message_text(raw_s)
        cur_uid = str(msg.get("_sender_uid") or msg.get("sender_uid") or "").strip()
        if not cur_uid and norm_s.startswith("uid:"):
            cur_uid = norm_s
        has_explicit_name = norm_s not in generic and not norm_s.startswith("uid:")
        if has_explicit_name:
            # Nếu đổi sang tên người gửi khác (và không có uid trùng), cập nhật cả tên lẫn uid
            if last_name and _normalize_message_text(last_name) != norm_s and not cur_uid:
                last_uid = ""
            last_name = raw_s
            if cur_uid:
                last_uid = cur_uid
        elif cur_uid:
            if last_uid and cur_uid != last_uid:
                last_name = ""
            last_uid = cur_uid
            if last_name and norm_s in generic | {cur_uid.casefold()}:
                msg["sender"] = last_name
        elif msg.get("_grouped_with_prev") or msg.get("grouped_with_prev"):
            # Chỉ kế thừa khi DOM xác nhận bubble này nằm trong cụm tin gộp liền kề (không tự gán bừa cho generic sender độc lập)
            if last_name and norm_s in generic:
                msg["sender"] = last_name
            if last_uid and not msg.get("_sender_uid"):
                msg["_sender_uid"] = last_uid
        else:
            # Bắt đầu cụm tin mới nhưng không đọc được tên/UID -> reset để không kế thừa nhầm người gửi trước
            last_name = ""
            last_uid = ""
        if last_uid and not msg.get("_sender_uid") and cur_uid == last_uid:
            msg["_sender_uid"] = last_uid

    if is_preceding and len(messages) > 1:
        next_name = ""
        next_uid = ""
        next_grouped = False
        for msg in reversed(messages):
            if msg.get("_is_boundary_only") or msg.get("_is_sticker_separator"):
                next_name = ""
                next_uid = ""
                next_grouped = False
                continue
            raw_s = str(msg.get("sender") or "").strip()
            norm_s = _normalize_message_text(raw_s)
            cur_uid = str(msg.get("_sender_uid") or msg.get("sender_uid") or "").strip()
            if not cur_uid and norm_s.startswith("uid:"):
                cur_uid = norm_s
            has_explicit_name = norm_s not in generic and not norm_s.startswith("uid:")
            if next_grouped and not cur_uid and norm_s in generic:
                if next_name:
                    msg["sender"] = next_name
                if next_uid:
                    msg["_sender_uid"] = next_uid
            if has_explicit_name or cur_uid:
                next_name = raw_s if has_explicit_name else ""
                next_uid = cur_uid
            next_grouped = bool(msg.get("_grouped_with_prev") or msg.get("grouped_with_prev"))


def _unify_sender_identities(messages: List[Dict[str, Any]]) -> None:
    """Propagate _sender_uid across adjacent/same-name messages when one lacks _sender_uid."""
    name_to_uids: Dict[str, set] = {}
    for msg in messages:
        uid = str(msg.get("_sender_uid") or "").strip()
        name = str(msg.get("sender_name") or msg.get("author") or msg.get("sender") or "").strip().lower()
        if uid and name:
            name_to_uids.setdefault(name, set()).add(uid)
    for msg in messages:
        if str(msg.get("_sender_uid") or "").strip():
            continue
        name = str(msg.get("sender_name") or msg.get("author") or msg.get("sender") or "").strip().lower()
        uids = name_to_uids.get(name) if name else None
        if uids and len(uids) == 1:
            msg["_sender_uid"] = next(iter(uids))


def _prepare_group_messages(
    group_name: str,
    messages: List[Dict[str, Any]],
) -> tuple:
    is_prec = _is_group_in_set(group_name, _get_effective_preceding_groups())
    _propagate_grouped_senders(messages, is_preceding=is_prec)
    _unify_sender_identities(messages)
    distinct_senders = {
        _canonical_sender_key(m)
        for m in messages
        if _canonical_sender_key(m)
    }
    if len(distinct_senders) < 2:
        if is_prec:
            return _attach_preceding_images(messages)
        return _attach_following_images(messages, group_name=group_name)

    # Tách luồng tin theo từng người gửi (sender_uid) để tin nhắn của sale khác xen ngang không làm đứt cặp ảnh-phòng
    streams: Dict[str, List[Dict[str, Any]]] = {k: [] for k in distinct_senders}
    stream_order = list(distinct_senders)
    annotated = []
    for idx, m in enumerate(messages):
        item = dict(m)
        item["_orig_pos"] = idx
        annotated.append(item)

    last_known_key = ""
    next_known_keys = [""] * len(annotated)
    nk = ""
    for idx in range(len(annotated) - 1, -1, -1):
        sk = _canonical_sender_key(annotated[idx])
        if sk:
            nk = sk
        next_known_keys[idx] = nk

    for idx, item in enumerate(annotated):
        skey = _canonical_sender_key(item)
        if skey:
            last_known_key = skey
            streams[skey].append(item)
        elif item.get("_is_boundary_only") or item.get("_is_duplicate_listing"):
            for k in stream_order:
                streams[k].append(dict(item))
        else:
            is_grouped = bool(item.get("_grouped_with_prev") or item.get("grouped_with_prev"))
            adj_key = (next_known_keys[idx] if is_prec else last_known_key) if is_grouped else ""
            if not adj_key:
                adj_key = "__generic__"
                if adj_key not in streams:
                    streams[adj_key] = []
                    stream_order.append(adj_key)
            streams[adj_key].append(item)

    all_paired = []
    all_unmatched = []
    for k in stream_order:
        s_msgs = streams.get(k, [])
        if not s_msgs:
            continue
        if is_prec:
            paired, unmatched = _attach_preceding_images(s_msgs)
        else:
            paired, unmatched = _attach_following_images(s_msgs, group_name=group_name)
        all_paired.extend(paired)
        all_unmatched.extend(unmatched)

    all_paired.sort(key=lambda m: m.get("_orig_pos", 0))
    for m in all_paired:
        m.pop("_orig_pos", None)
    for m in all_unmatched:
        m.pop("_orig_pos", None)
    return all_paired, all_unmatched


def _has_multiple_listing_addresses(raw_text: str) -> bool:
    raw_clean = str(raw_text or "").replace("\xa0", " ")
    raw_addresses = re.findall(
        r"(?im)^\s*.*?địa\s*chỉ\s*:\s*(.+?)\s*$",
        raw_clean,
    )
    normalized_addrs = []
    for match in raw_addresses:
        # Cắt bỏ phần trường thông tin khác nếu bị dính trên cùng dòng (do quote hoặc copy)
        trimmed = re.split(
            r"(?:⏰|💰|🎍|❣|🛑|⏩|✅|❌|🌹|🌷|_{3,}|\b(?:check\s*in|trống|giá|phòng)\s*:?)",
            match,
            maxsplit=1,
            flags=re.IGNORECASE,
        )[0]
        norm = " ".join(re.sub(r"[-–—,/]+", " ", trimmed).split()).casefold()
        if len(norm) >= 4:
            normalized_addrs.append(norm)
    distinct = []
    for addr in normalized_addrs:
        if any(addr in existing or existing in addr for existing in distinct):
            continue
        distinct.append(addr)
    return len(distinct) > 1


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
    existing_room_image_hashes: Optional[set] = None,
) -> List[Dict[str, Any]]:
    max_images = _get_max_images_per_room()
    norm_group = _normalize_group_label(group_name)
    max_bubble_gap = 8
    for gap_group, gap in PAGE_IMAGE_ADJACENCY_GAPS.items():
        norm_gap = _normalize_group_label(gap_group)
        if norm_gap == norm_group or norm_gap in norm_group or norm_group in norm_gap:
            max_bubble_gap = gap
            break
    is_preceding = _is_group_in_set(group_name, _get_effective_preceding_groups())
    is_following = not is_preceding
    unmatched = []
    room_by_index = {
        message.get("_bubble_index"): message
        for message in room_messages
        if message.get("_bubble_index") is not None
    }
    assigned_image_keys = set(existing_room_image_hashes or set())
    for message in room_messages:
        for existing_img in message.get("images", []):
            key = _image_content_hash(existing_img) or existing_img.get("path") or existing_img.get("source_url")
            if key:
                assigned_image_keys.add(key)
            p_str = existing_img.get("path") or ""
            if p_str:
                assigned_image_keys.add(Path(p_str).stem)

    generic_senders = {"", "thành viên nhóm", "zalo", "người dùng"}
    sorted_records = sorted(bubble_records, key=lambda x: x.get("bubble_index") or 0)
    if is_following:
        last_known_sender = ""
        for rec in sorted_records:
            if rec.get("is_boundary_only") or rec.get("is_sticker_separator") or rec.get("is_duplicate"):
                last_known_sender = ""
                continue
            s_val = (rec.get("sender") or "").strip()
            if _normalize_message_text(s_val) not in generic_senders:
                last_known_sender = s_val
            elif last_known_sender and not rec.get("is_text_candidate") and rec.get("grouped_with_prev"):
                rec["sender"] = last_known_sender
    else:
        # Với nhóm ảnh gửi TRƯỚC bài đăng (is_preceding), kế thừa ngược từ bài đăng phía dưới khi cùng cụm gộp
        next_known_sender = ""
        next_grouped = False
        for rec in reversed(sorted_records):
            if rec.get("is_boundary_only") or rec.get("is_sticker_separator") or rec.get("is_duplicate"):
                next_known_sender = ""
                next_grouped = False
                continue
            s_val = (rec.get("sender") or "").strip()
            if rec.get("is_text_candidate") and _normalize_message_text(s_val) not in generic_senders:
                next_known_sender = s_val
            elif next_known_sender and next_grouped and not rec.get("is_text_candidate") and _normalize_message_text(s_val) in generic_senders:
                rec["sender"] = next_known_sender
            elif _normalize_message_text(s_val) not in generic_senders:
                next_known_sender = s_val
            next_grouped = bool(rec.get("grouped_with_prev"))

    record_by_key = {}
    for rec in bubble_records:
        b_idx = rec.get("bubble_index")
        if b_idx is None:
            continue
        for k in (rec.get("bubble_key"), rec.get("qid"), f"id:{rec.get('qid')}" if rec.get("qid") else "", rec.get("scan_uid")):
            if k:
                record_by_key[k] = b_idx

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
        if record.get("is_duplicate") or record.get("is_boundary_only"):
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
                    rec_meta = {
                        "sender": record.get("sender", ""),
                        "_sender_uid": record.get("sender_uid", ""),
                        "_grouped_with_prev": bool(record.get("grouped_with_prev")),
                        "_msg_time": record.get("msg_time"),
                        "raw_text": record.get("raw_text", ""),
                    }
                    if (
                        not _is_sender_compatible(target_candidate, rec_meta)
                        or not _is_time_compatible(target_candidate, rec_meta, direction="following")
                    ):
                        return None
                    has_boundary = False
                    for b_rec in bubble_records:
                        r_idx = b_rec.get("bubble_index")
                        if r_idx is not None and nearest_index < r_idx <= bubble_index:
                            b_raw = (b_rec.get("raw_text") or "").strip()
                            is_sub_label = bool(
                                b_raw
                                and len(b_raw) <= 65
                                and re.match(
                                    r"^(?:trục|truc|p\.?\s*\d+|phòng\s*\d+|phong\s*\d+|căn\s*\d+|can\s*\d+|tầng\s*\d+|tang\s*\d+|mẫu\s*\d+|mau\s*\d+|video|clip|ảnh)\b",
                                    " ".join(b_raw.replace("\xa0", " ").split()).casefold(),
                                )
                            )
                            has_real_text_gap = (
                                r_idx < bubble_index
                                and not b_rec.get("is_text_candidate")
                                and not is_sub_label
                                and not _is_image_attachment_metadata(b_raw)
                                and bool(_strip_reaction_tokens(b_raw))
                                and len(_normalize_message_text(b_raw)) >= 12
                            )
                            is_hard_boundary_flag = bool(b_rec.get("is_boundary_only"))
                            if is_hard_boundary_flag and not b_rec.get("is_duplicate"):
                                b_meta = {
                                    "raw_text": b_raw,
                                    "sender": b_rec.get("sender", ""),
                                    "_sender_uid": b_rec.get("sender_uid", ""),
                                    "_msg_time": b_rec.get("msg_time"),
                                }
                                is_non_hard_text = not (
                                    is_out_of_stock_message(b_raw)
                                    or is_master_lease_solicitation(b_raw)
                                    or is_group_invite_message(b_raw)
                                    or is_sales_push_notice(b_raw)
                                    or is_onboarding_or_policy_notice(b_raw)
                                )
                                if (
                                    is_non_hard_text
                                    and len(_normalize_message_text(b_raw)) <= 40
                                    and _is_sender_compatible(target_candidate, b_meta)
                                    and _is_time_compatible(target_candidate, b_meta, direction="following", max_gap_minutes=2)
                                ):
                                    is_hard_boundary_flag = False
                            if (
                                (r_idx < bubble_index and b_rec.get("is_text_candidate"))
                                or is_hard_boundary_flag
                                or (b_rec.get("is_sticker_separator") and (len(target_candidate.get("images", [])) > 0 or _is_group_in_set(group_name, STICKER_SEPARATOR_GROUPS)))
                                or b_rec.get("is_duplicate")
                                or has_real_text_gap
                                or not _is_sender_compatible(target_candidate, {"sender": b_rec.get("sender", ""), "_sender_uid": b_rec.get("sender_uid", "")})
                                or not _is_time_compatible(target_candidate, {"sender": b_rec.get("sender", ""), "_sender_uid": b_rec.get("sender_uid", ""), "_grouped_with_prev": bool(b_rec.get("grouped_with_prev")), "_msg_time": b_rec.get("msg_time"), "raw_text": b_rec.get("raw_text", "")}, direction="following")
                                or _is_different_listing_boundary(
                                    b_rec.get("raw_text", ""),
                                    target_candidate.get("raw_text", ""),
                                )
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
                    rec_meta = {
                        "sender": record.get("sender", ""),
                        "_sender_uid": record.get("sender_uid", ""),
                        "_grouped_with_prev": bool(record.get("grouped_with_prev")),
                        "_msg_time": record.get("msg_time"),
                        "raw_text": record.get("raw_text", ""),
                    }
                    if (
                        not _is_sender_compatible(target_candidate, rec_meta)
                        or not _is_time_compatible(target_candidate, rec_meta, direction="preceding")
                    ):
                        return None
                    has_boundary = False
                    for b_rec in bubble_records:
                        r_idx = b_rec.get("bubble_index")
                        if r_idx is not None and bubble_index <= r_idx < nearest_index:
                            if (
                                (r_idx > bubble_index and b_rec.get("is_text_candidate"))
                                or b_rec.get("is_boundary_only")
                                or b_rec.get("is_duplicate")
                                or not _is_sender_compatible(target_candidate, {"sender": b_rec.get("sender", ""), "_sender_uid": b_rec.get("sender_uid", "")})
                                or not _is_time_compatible(target_candidate, {"sender": b_rec.get("sender", ""), "_sender_uid": b_rec.get("sender_uid", ""), "_grouped_with_prev": bool(b_rec.get("grouped_with_prev")), "_msg_time": b_rec.get("msg_time"), "raw_text": b_rec.get("raw_text", "")}, direction="preceding")
                                or _is_different_listing_boundary(
                                    b_rec.get("raw_text", ""),
                                    target_candidate.get("raw_text", ""),
                                )
                            ):
                                has_boundary = True
                                break
                    if not has_boundary:
                        return target_candidate
        return None

    for image in page_images:
        pre_hash = _image_content_hash(image)
        pre_path = image.get("path") or ""
        pre_stem = Path(pre_path).stem if pre_path else ""
        if (
            (pre_hash and pre_hash in assigned_image_keys)
            or (pre_stem and pre_stem in assigned_image_keys)
            or (pre_path and pre_path in assigned_image_keys)
        ):
            continue
        source_text = image.get("source_text", "")
        normalized_source = _normalize_message_text(source_text)
        target = None
        has_bubble_key_field = "source_bubble_key" in image
        source_bubble_key = image.pop("source_bubble_key", None)
        matched_index = None
        if source_bubble_key:
            if source_bubble_key in record_by_key:
                matched_index = record_by_key[source_bubble_key]
            elif f"id:{source_bubble_key}" in record_by_key:
                matched_index = record_by_key[f"id:{source_bubble_key}"]
        if matched_index is not None:
            image["source_bubble_index"] = matched_index
        elif has_bubble_key_field:
            # Ảnh lấy từ DOM nhưng không khớp bubble_key trong bubble_records -> bỏ raw DOM index để tránh gán nhầm phòng
            image.pop("source_bubble_index", None)
        source_bubble_index = image.get("source_bubble_index")
        has_source_bubble_index = isinstance(source_bubble_index, int)
        if has_source_bubble_index:
            target = target_for_bubble_index(source_bubble_index)

        if target is None and not has_source_bubble_index:
            norm_clean_fb = re.sub(
                r"\b\d{1,2}:\d{2}(?::\d{2})?\b|/-[a-z]+|:[()><oODPpdSshH=~-]+|<3|\[hình ảnh\]|\[image\]",
                "",
                normalized_source,
                flags=re.IGNORECASE,
            ).strip()
            matching_records = [
                record
                for record in bubble_records
                if normalized_source
                and norm_clean_fb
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

        if target is not None:
            is_adjacent_photo_bubble = (
                has_source_bubble_index
                and target.get("_bubble_index") is not None
                and source_bubble_index != target.get("_bubble_index")
            )
            is_metadata_source = (
                _is_image_attachment_metadata(source_text)
                or is_sender_metadata_message(source_text)
            ) if source_text else False
            # 1. Kiểm tra ranh giới bài đăng khác
            if source_text and _is_different_listing_boundary(source_text, target.get("raw_text", "")):
                target = None
            elif source_text and not is_adjacent_photo_bubble and not is_metadata_source:
                # 2. Kiểm tra source_text khi ảnh gắn trực tiếp trên chính bubble bài đăng hoặc khớp theo nội dung text:
                # Nếu source_text chỉ là timestamp, reaction hoặc sticker của Zalo (dưới 15 ký tự hữu ích sau khi chuẩn hóa)
                # thì bỏ qua kiểm tra tương đồng; ngược lại yêu cầu tương đồng >= 0.8.
                norm_clean_source = re.sub(
                    r"\b\d{1,2}:\d{2}(?::\d{2})?\b|/-[a-z]+|:[()><oODPpdSshH=~-]+|<3|\[hình ảnh\]|\[image\]",
                    "",
                    normalized_source,
                    flags=re.IGNORECASE,
                ).strip()
                if len(norm_clean_source) >= 15:
                    similarity = _text_similarity(
                        normalized_source,
                        _normalize_message_text(target.get("raw_text", "")),
                    )
                    if similarity < 0.8:
                        _log_image_issue(
                            "MISMATCH",
                            f"Similarity {similarity:.2f} below threshold",
                            source_text,
                            1,
                        )
                        target = None
            elif not source_text and not has_source_bubble_index:
                target = None
        elif source_text and room_messages:
            norm_clean_source = re.sub(
                r"\b\d{1,2}:\d{2}(?::\d{2})?\b|/-[a-z]+|:[()><oODPpdSshH=~-]+|<3|\[hình ảnh\]|\[image\]",
                "",
                normalized_source,
                flags=re.IGNORECASE,
            ).strip()
            if len(norm_clean_source) >= 15:
                _log_image_issue(
                    "MISMATCH",
                    "No matching target found for page image",
                    source_text,
                    1,
                )





        image.pop("source_bubble_index", None)
        if target is None:
            unmatched.append(image)
            continue

        image.pop("source_text", None)
        img_key = _image_content_hash(image) or image.get("path") or image.get("source_url")
        if img_key and img_key in assigned_image_keys:
            continue
        if img_key:
            assigned_image_keys.add(img_key)
        target["images"] = _dedupe_images(
            target.get("images", []) + [image],
            max_images=max_images,
        )

    return unmatched


class MessageHandlerError(RuntimeError):
    """Raised when processing a collected message fails."""


