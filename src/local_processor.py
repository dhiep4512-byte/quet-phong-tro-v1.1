import re
import unicodedata
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple


LISTING_DETAIL_LABELS = {
    "listing_code": "Mã tin",
    "address_number": "Địa chỉ số",
    "alley": "Ngõ",
    "address_detail": "Địa chỉ chữ",
    "fix_price": "Giá chốt (đồng)",
    "commission_percent": "Hoa hồng (%)",
    "lease_months": "Hợp đồng (tháng)",
    "room_type": "Loại phòng",
    "vacant_rooms": "Phòng trống",
    "available_date": "Ngày vào ở",
    "elevator": "Thang máy",
    "electric_fee": "Điện (đồng)",
    "water": "Nước",
    "internet_fee": "Mạng (đồng)",
    "common_service": "Dịch vụ chung",
    "washing_machine_fee": "Phí máy giặt (đồng)",
    "washing_machine_type": "Máy giặt chung/riêng",
    "parking_fee": "Phí gửi xe (đồng)",
    "motorbike_limit": "Giới hạn xe máy",
    "deposit_terms": "Tiền cọc",
    "max_occupants": "Số người tối đa",
    "pets": "Thú cưng",
    "electric_vehicles": "Xe điện",
    "pccc": "PCCC",
    "nearby": "Gần",
    "foreign_guests": "Khách nước ngoài",
}


def format_fee_k(value: Any) -> Any:
    """Chuyển số tiền >= 1000 chia hết cho 100 sang dạng k (vd 4000 -> 4k, 3800 -> 3.8k)."""
    if value in ("", None) or isinstance(value, bool):
        return value if isinstance(value, bool) else ""
    try:
        num = int(Decimal(str(value).strip()))
    except Exception:
        return value
    if num >= 1000 and num % 100 == 0:
        if num % 1000 == 0:
            return f"{num // 1000}k"
        return f"{num / 1000:g}k"
    return num


def format_fee_with_unit(fee: Any, unit: str = "", use_k: bool = False) -> str:
    """Gộp giá phí và đơn vị thành 1 chuỗi hiển thị."""
    if use_k and fee not in ("", None):
        fee = format_fee_k(fee)
    fee_str = "" if fee in ("", None) else str(fee).strip()
    unit_str = str(unit or "").strip()
    if fee_str and unit_str:
        return f"{fee_str}/{unit_str}"
    return fee_str or unit_str


def format_combined_fee_display(value: Any) -> Any:
    """Định dạng phần số ở đầu chuỗi phí/đơn vị sang dạng k (vd 35000/m3 -> 35k/m3)."""
    if value in ("", None):
        return ""
    text = str(value).strip()
    if not text:
        return ""
    fee_part, sep, rest = text.partition("/")
    formatted_fee = format_fee_k(fee_part)
    if sep:
        return f"{formatted_fee}/{rest}" if formatted_fee not in ("", None) else rest
    return formatted_fee


def format_water(water_fee: Any, water_unit: str = "") -> str:
    """Gộp giá nước và đơn vị nước thành 1 chuỗi hiển thị cho cột Nước."""
    return format_fee_with_unit(water_fee, water_unit)


def _normalize(text: str) -> str:
    text = text.casefold().replace("đ", "d")
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(char for char in decomposed if unicodedata.category(char) != "Mn")


def is_group_invite_message(raw_text: str) -> bool:
    """Kiểm tra tin nhắn có chứa link mời tham gia nhóm/cộng đồng Zalo (zalo.me/g/...)."""
    return bool(
        re.search(
            r"(?:https?://)?(?:chat\.)?zalo\.me/(?:g|community)/\S+",
            str(raw_text or ""),
            re.IGNORECASE,
        )
    )


def is_out_of_stock_message(raw_text: str) -> bool:
    """Kiểm tra tin nhắn thông báo hết phòng, báo full phòng, đã cọc, đã cho thuê (không phải bài đăng phòng mới)."""
    if not raw_text:
        return False
    clean = raw_text.replace("\xa0", " ")
    norm = _normalize(clean)

    non_stock_lines = [line.strip() for line in norm.splitlines() if line.strip()]
    is_detailed_listing = (
        len(non_stock_lines) >= 5
        and bool(re.search(r"\b\d+(?:[.,]\d+)?\s*(?:tr|trieu|m)\b", norm))
        and bool(re.search(r"\b(?:dia\s*chi|ngo|ngach|pho|duong|quan|m2)\b", norm))
    )

    # Nếu là bài đăng chi tiết có thông tin giá + địa chỉ và chỉ dùng từ 'full/hết' để mô tả nội thất/dịch vụ
    has_amenity_full_context = bool(
        re.search(
            r"\b(?:noi\s+that|do\s+dac|do\s+dung|trang\s+bi|tien\s+nghi|tien\s+ich|options?|setup)\b[^.!?\n]{0,25}\bfull\b"
            r"|\bfull\s+(?:do|noi\s+that|thiet\s+bi|options?|co\s+ban|nhu\s+hinh|nhu\s+anh|du)\b"
            r"|\b(?:bao|free|mien\s+phi|du|moi|sac|dung|co|lap)\s+(?:\w+\s+){0,3}het\b",
            norm,
        )
    )
    if is_detailed_listing:
        # Với bài đăng chi tiết (>= 5 dòng, có giá + địa chỉ), chỉ coi là hết phòng nếu dòng đầu khẳng định hết/full/đã cọc
        first_line = non_stock_lines[0] if non_stock_lines else ""
        if not re.search(r"\b(?:da\s+het|het\s+phong|da\s+full|bao\s+full|full\s+phong|da\s+coc|da\s+chot)\b", first_line):
            return False

    # 1. Các mẫu báo hết phòng trực tiếp: 'hết phòng', 'hết p', 'đi hết phòng', 'đã hết phòng', 'hết sạch phòng', 'kín phòng'
    if re.search(r"\b(?:da\s+)?(?:di\s+)?het\s+(?:sach\s+)?(?:phong|p\b|can\b|studio\b)", norm):
        return True

    # 2. Báo full: 'đã full', 'full cả tòa', 'báo full', 'full rồi', 'full nhé', 'full phòng', 'full p'
    # Tránh nhầm với mô tả kiến trúc hoặc nội thất: 'ban công thoáng full phòng', 'nội thất full nhé'
    if re.search(r"\b(?:da\s+full|bao\s+full|full\s+het)\b", norm):
        return True
    if re.search(r"\b(?:da\s+)?kin\s+(?:phong|p\b|can\b)\b", norm):
        return True
    if re.search(r"\bfull\s+(?:ca\s+toa|toa)\b", norm):
        return True
    if re.search(r"\bfull\s+(?:roi|r|nhe|mn|a|nha|em|chi|bac|ban)\b", norm):
        if not re.search(r"\b(?:noi\s+that|do|trang\s+bi|tien\s+nghi|tien\s+ich|options?|setup)\b[^.!?\n]{0,20}\bfull\b", norm):
            return True
    if re.search(r"\bfull\s+(?:\d+\s*)?(?:phong|p\b|can\b)", norm):
        if not re.search(r"\b(?:ban\s+cong|cua\s+so|kinh|thoang|view|anh\s+sang|noi\s+that|do|tien\s+nghi)\s+(?:\w+\s+)?full\s+(?:phong|p\b|can\b)", norm):
            return True

    # 3. 'hết rồi', 'đã hết rồi', 'hết em', 'hết ạ', 'hết nhé', 'hết rồi chị ạ'
    if re.search(r"\b(?:da\s+)?het\s+(?:roi|em|a|nhe|chi|bac|ban|nha)\b", norm):
        if not re.search(r"\b(?:bao|free|mien\s+phi|du|moi|sac|dung|co|lap)\s+(?:\w+\s+){0,3}het\b", norm):
            return True

    # 4. 'đã cọc', 'đã chốt', 'đã thuê', 'cọc rồi', 'chốt rồi', 'thuê rồi'
    if re.search(r"\b(?:da\s+(?:coc|chot|thue|cho\s+thue)|(?:coc|chot|thue)\s+(?:roi|xong|het))\b", norm):
        # Tránh nhầm với điều khoản thanh toán: 'cọc 1 tháng', 'đóng 1 cọc 1'
        if not re.search(r"\bcoc\s+\d+\b|\b\d+\s*coc\b", norm):
            return True

    # 5. '❌ hết ... ❌' hoặc '❌ full'
    if re.search(r"❌\s*(?:het|full)\b", norm):
        return True

    # 6. Dòng ngắn kết thúc bằng 'hết' hoặc 'full' (ví dụ: '67 thái thịnh full', '132 hoa bằng full p', 'ngõ 46 phạm ngọc thạch - full', '60 phú đô hết', 'miêu nha hết')
    for line in non_stock_lines:
        # Báo hết ở cuối dòng: '60 phú đô hết', 'miêu nha hết'
        if re.search(r"\bhet\s*[!.\s❌]*$", line):
            # Không phải 'hết tháng', 'hết năm', 'hết hạn', 'hết ngày', 'bao hết', 'free hết', 'đồ mới hết'
            if (
                not re.search(r"\bhet\s+(?:thang|nam|han|ngay|t\d|\d)", line)
                and not re.search(r"\b(?:bao|free|mien\s+phi|du|moi|sac|dung|co|lap)\s+het\b", line)
                and not is_detailed_listing
            ):
                if len(line.split()) <= 7:
                    return True
        # Báo full ở cuối dòng: '67 thái thịnh full', '132 hoa bằng full p', 'ngõ 46 phạm ngọc thạch - full', 'a373 full'
        if re.search(r"[-–:]?\s*\bfull(?:\s+(?:p|phong|can))?\s*[!.\s❌]*$", line):
            # Không phải tiện nghi/nội thất: 'nội thất: full', 'nội thất full', 'đồ: full', 'trang bị full'
            if re.search(r"\b(?:noi\s+that|trang\s+bi|tien\s+nghi|tien\s+ich|do\s+dac|do\s+dung|options?|setup)\b[^.!?\n]{0,20}\bfull\b", line):
                continue
            if re.search(r"\bdo\s*[:=-]?\s*full\b", line):
                continue
            if re.search(r"\b(?:tra|dong|thanh\s+toan)\s+full\b", line):
                continue
            if is_detailed_listing and not re.search(r"^[^-–\n]{1,40}\s*[-–:]\s*full\b", line):
                continue
            if not re.search(r"\bfull\s+(?:do|noi\s+that|thiet\s+bi|options?|co\s+ban|nhu\s+hinh|nhu\s+anh|du)\b", line):
                if not re.search(r"\b(?:thoang|rong|kinh|cua\s+so|view|anh\s+sang)\s+(?:\w+\s+)?full", line):
                    if len(line.split()) <= 7:
                        return True

    return False


def is_sales_push_notice(raw_text: str) -> bool:
    """Kiểm tra tin nhắn hô hào, đôn đốc chốt khách, đẩy mạnh bán hàng (không phải tin đăng phòng có giá)."""
    if not raw_text:
        return False
    clean = raw_text.replace("\xa0", " ")
    norm = _normalize(clean)
    has_push_keywords = bool(
        re.search(
            r"\b(?:day\s+manh|day\s+hang|day\s+so|tuong\s+tac\s+manh|chot\s+manh|"
            r"ace\s+sale\s+giup|anh\s+em\s+sale\s+giup|sale\s+giup\s+em|day\s+giup\s+em|"
            r"chay\s+giup\s+em|tuong\s+tac\s+giup\s+em)\b",
            norm,
        )
        or (re.search(r"@all\b", norm) and not re.search(r"\b(?:dia\s+chi|ngach|ngo|duong|pho|quan)\b", norm))
    )
    if has_push_keywords:
        if not re.search(r"\bgia\s*[:=-]?\s*\d+(?:[.,]\d+)?\s*(?:tr|trieu|k)\b", norm):
            return True
    return False


def is_onboarding_or_policy_notice(raw_text: str) -> bool:
    """Nhận diện tin ghim hướng dẫn CTV mới, nội quy nhóm, form dẫn khách, quy định hoa hồng."""
    if not raw_text:
        return False
    clean = raw_text.replace("\xa0", " ")
    norm = _normalize(clean)
    has_guide_kw = bool(
        re.search(
            r"(?:ctv\s+phai\s+doc|ctv\s+moi\s+chua\s+biet\s+lam|cac\s+luu\s+y\s+can\s+thiet\s+khi\s+sale|"
            r"form\s+dan\s+khach|quy\s+dinh\s+nhom|noi\s+quy\s+nhom|chinh\s+sach\s+thuong\s+\d+|"
            r"muc\s+.*\s+ben\s+3mhome)",
            norm,
        )
    )
    if has_guide_kw:
        has_real_addr = bool(re.search(r"\b(?:dia\s+chi|ngach|ngo)\s*[:\-]?\s*\d", norm))
        if not has_real_addr:
            return True
    return False


def is_master_lease_solicitation(raw_text: str) -> bool:
    """Kiểm tra tin nhắn tìm thầu tòa nhà, hỏi thầu cả tòa, thuê lại nguyên tòa (không phải tin cho thuê phòng)."""
    if not raw_text:
        return False
    norm = _normalize(raw_text)
    # 1. 'chuyên đi thầu', 'đi thầu', 'nhận thầu', 'tìm thầu', 'nhận thầu lại'
    if re.search(r"\b(?:chuyen\s+(?:di\s+)?thau|di\s+thau|nhan\s+thau|tim\s+thau|nhan\s+thau\s+lai)\b", norm):
        return True
    # 2. 'cho thầu cả tòa', 'thầu những tòa', 'thầu ccmn', 'thầu cả tòa'
    if re.search(r"\b(?:cho\s+thau|thau)\s+(?:ca\s+toa|nhung\s+toa|toa\s+ccmn|ccmn|nguyen\s+toa)\b", norm):
        return True
    # 3. 'thầu ... mỗi tòa / chốt được ... mỗi tòa'
    if re.search(r"\bthau\s+.*?\b(?:moi\s+toa|moi\s+can|chot\s+duoc)\b", norm):
        return True
    # 4. 'thuê lại cả tòa', 'thuê nguyên tòa'
    if re.search(r"\b(?:thue\s+lai|thue\s+nguyen)\s+(?:ca\s+toa|toa\s+nha|nguyen\s+toa)\b", norm):
        return True
    return False


def is_ignorable_message(raw_text: str) -> bool:
    """Return True if the raw Zalo bubble should be ignored for room creation.
    Handles group invites, out‑of‑stock notices, sales pushes, master‑lease solicitations,
    media‑badge only messages, and pure reaction/emoji bubbles (e.g. "00:45 /-heart 11 /-strong …").
    """
    if not raw_text or not str(raw_text).strip():
        return True
    if is_group_invite_message(raw_text):
        return True
    if is_out_of_stock_message(raw_text):
        return True
    if is_sales_push_notice(raw_text):
        return True
    if is_master_lease_solicitation(raw_text):
        return True
    if is_onboarding_or_policy_notice(raw_text):
        return True

    # Normalise whitespace & non‑breaking spaces
    raw_text = raw_text.replace("\xa0", " ")
    normalized = _normalize(raw_text)
    # Remove explicit "đã thu hồi" notices (kể cả khi đầu dòng có tên người gửi như 'Phan Anh Vũ Tin nhắn đã được thu hồi')
    recalled_notice = re.compile(r"\b(?:(?:tin nhan)(?: nay)?\s+)?da\s+(?:(?:duoc|bi)\s+)?thu hoi\b")
    remaining = recalled_notice.sub(" ", normalized)
    if remaining != normalized:
        rem_clean = re.sub(r"\b\d{1,2}:\d{2}(?::\d{2})?\b", " ", remaining)
        rem_words = [w for w in rem_clean.split() if any(c.isalnum() for c in w) and w != "a"]
        if not rem_words:
            return True
        if len(rem_words) <= 5 and not any(any(c.isdigit() for c in w) for w in rem_words):
            return True

    # ------------------------------------------------------------
    # Early detection of pure reaction / emoji / sender-only bubbles
    # ------------------------------------------------------------
    reaction_token_pat = re.compile(
        r"/-[A-Za-z]+|:[()><oODPpdSshH=~-]+|<3|(?<!\w):[-=]?[A-Za-z]+|:[()]+",
        re.IGNORECASE,
    )
    cleaned = re.sub(r"\b\d{1,2}:\d{2}(?::\d{2})?\b", " ", raw_text)
    cleaned = reaction_token_pat.sub(" ", cleaned)
    # Loại bỏ số đếm lượt reaction đứng riêng trên 1 dòng (ví dụ '1', '2', '11')
    cleaned = re.sub(r"^\s*\d+\s*$", " ", cleaned, flags=re.MULTILINE)
    # Loại bỏ nhãn media/chất lượng ảnh
    cleaned = re.sub(
        r"\b(?:hd|original|video|ảnh|hình ảnh|photo|image|ảnh gốc)\b",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )
    # Loại bỏ marker 'a' ở đầu của Zalo Web
    cleaned_lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
    if cleaned_lines and cleaned_lines[0].casefold() == "a":
        cleaned_lines.pop(0)

    # Nếu sau khi loại bỏ reaction/số đếm/giờ không còn nội dung chữ nào -> bỏ qua ngay
    if not cleaned_lines or not any(any(c.isalnum() for c in line) for line in cleaned_lines):
        return True

    # Nếu chỉ còn đúng 1 dòng là tên người gửi (<= 5 từ, viết hoa) không chứa thông tin phòng
    if len(cleaned_lines) == 1 and len(cleaned_lines[0].split()) <= 5:
        norm_line = _normalize(cleaned_lines[0])
        keywords = ("phong", "tro", "gia", "dia chi", "ngo", "ngach", "studio", "ccmn", "can ho", "trieu")
        has_room_kw = any(k in norm_line for k in keywords) or bool(
            re.search(r"\b(?:p\d+|[1-9]tr|\d+k)\b", norm_line)
        )
        if not has_room_kw and cleaned_lines[0].istitle():
            return True

    # ------------------------------------------------------------
    # Existing generic checks (sender marker, media badge, etc.)
    # ------------------------------------------------------------
    lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
    has_sender_marker = bool(lines and lines[0].casefold() == "a")
    has_reaction_markers = bool(reaction_token_pat.search(raw_text))
    remaining = re.sub(r"\b\d{1,2}:\d{2}(?::\d{2})?\b", " ", raw_text)
    remaining = reaction_token_pat.sub(" ", remaining)
    remaining_lines = [
        line.strip()
        for line in remaining.splitlines()
        if any(c.isalnum() for c in line)
    ]
    if has_sender_marker and remaining_lines and remaining_lines[0].casefold() == "a":
        remaining_lines.pop(0)
    if has_sender_marker and has_reaction_markers and all(
        line.istitle() and len(line.split()) <= 5 for line in remaining_lines
    ):
        return True
    media_badge_pattern = re.compile(
        r"\b(?:hd|original|video|ảnh|hình ảnh|photo|image|ảnh gốc)\b",
        re.IGNORECASE,
    )
    remaining_without_media = media_badge_pattern.sub(" ", remaining)
    return not any(char.isalnum() for char in remaining_without_media)


def is_sender_metadata_message(raw_text: str) -> bool:
    lines = [
        line.strip()
        for line in raw_text.replace("\xa0", " ").splitlines()
        if line.strip()
    ]
    has_sender_marker = bool(lines and lines[0].casefold() == "a")
    if has_sender_marker:
        lines.pop(0)
    timestamp_pattern = re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\b")
    has_timestamp = bool(timestamp_pattern.search(raw_text))
    lines = [
        timestamp_pattern.sub("", line).strip()
        for line in lines
    ]
    lines = [
        line for line in lines
        if line and any(char.isalnum() for char in line)
    ]
    if not lines:
        return has_sender_marker or has_timestamp
    if any(char.isdigit() for line in lines for char in line):
        return False

    normalized = _normalize(" ".join(lines))
    if re.search(
        r"\b(phong|tro|cho thue|studio|ccmn|can ho|ma|gia|trieu|dien tich|"
        r"dia chi|ngach|ngo|quan)\b",
        normalized,
    ):
        return False
    words = " ".join(lines).split()
    return len(words) <= 5 and all(line.istitle() for line in lines)


def parse_zalo_message_time(
    text: str,
    reference_dt: Optional[datetime] = None,
) -> Optional[datetime]:
    """
    Trích xuất mốc thời gian gửi của tin nhắn Zalo từ nội dung văn bản.
    Hỗ trợ các định dạng phổ biến của Zalo Web:
    - Giờ: '10:25', '09:14'
    - Hôm nay/hôm qua: 'Hôm nay 10:25', 'Hôm qua 23:14'
    - Ngày cụ thể: '15/11/2026 14:20', '15/11 14:20'
    """
    if not text:
        return None
    from src.database import VIETNAM_TIMEZONE
    if reference_dt is None:
        reference_dt = datetime.now(VIETNAM_TIMEZONE)
    elif reference_dt.tzinfo is None:
        reference_dt = reference_dt.replace(tzinfo=VIETNAM_TIMEZONE)

    cleaned = text.replace("\xa0", " ").strip()
    lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
    if not lines:
        return None

    # Xét các dòng đầu (nơi Zalo thường hiển thị avatar, tên, giờ gửi)
    header_text = "\n".join(lines[:5])

    # 1. Định dạng có ngày đầy đủ: 15/11/2026 14:20 hoặc 15/11 14:20
    match_full_date = re.search(
        r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\s+(\d{1,2}):(\d{2})\b",
        header_text,
    )
    if match_full_date:
        d, m, y, h, minute = match_full_date.groups()
        day = int(d)
        month = int(m)
        year = int(y) if y else reference_dt.year
        if year < 100:
            year += 2000
        try:
            return reference_dt.replace(
                year=year, month=month, day=day,
                hour=int(h), minute=int(minute), second=0, microsecond=0
            )
        except ValueError:
            pass

    # 1b. Định dạng giờ trước, ngày sau: 14:20 15/11/2026 hoặc 14:20 15/11
    match_time_first = re.search(
        r"\b(\d{1,2}):(\d{2})\s+(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b",
        header_text,
    )
    if match_time_first:
        h, minute, d, m, y = match_time_first.groups()
        day = int(d)
        month = int(m)
        year = int(y) if y else reference_dt.year
        if year < 100:
            year += 2000
        try:
            return reference_dt.replace(
                year=year, month=month, day=day,
                hour=int(h), minute=int(minute), second=0, microsecond=0
            )
        except ValueError:
            pass

    # 2. Định dạng 'Hôm qua HH:mm'
    match_yesterday = re.search(
        r"h[ôo]m\s+qua\s*[,:]?\s*(\d{1,2}):(\d{2})",
        header_text,
        re.IGNORECASE,
    )
    if match_yesterday:
        h, minute = match_yesterday.groups()
        yesterday = reference_dt - timedelta(days=1)
        try:
            return yesterday.replace(
                hour=int(h), minute=int(minute), second=0, microsecond=0
            )
        except ValueError:
            pass

    # 3. Định dạng 'Hôm nay HH:mm'
    match_today = re.search(
        r"h[ôo]m\s+nay\s*[,:]?\s*(\d{1,2}):(\d{2})",
        header_text,
        re.IGNORECASE,
    )
    if match_today:
        h, minute = match_today.groups()
        try:
            return reference_dt.replace(
                hour=int(h), minute=int(minute), second=0, microsecond=0
            )
        except ValueError:
            pass

    # 4. Định dạng chỉ có giờ: \bHH:mm\b ở các dòng đầu hoặc 2 dòng cuối (footer của bubble Zalo)
    candidate_lines = list(lines[:4])
    if len(lines) > 4:
        candidate_lines.extend(lines[-2:])
    for line in candidate_lines:
        line_clean = line.strip()
        if re.search(r"https?://|\.vn|\.com|triệu|tr/tháng|m2|m²", line_clean, re.IGNORECASE):
            continue
        # Bỏ qua dòng thời lượng video như '00:21', 'HD | 00:21', hoặc dòng biểu cảm emote
        if re.search(r"^(?:hd\s*\|?\s*)?00:\d{2}$", line_clean, re.IGNORECASE):
            continue
        if re.search(r"/-[A-Za-z]+|:[()><=-]+", line_clean):
            continue
        # Bỏ qua giờ nằm trong nội dung mô tả phòng (đóng cổng, giờ giấc, khung giờ, tỷ lệ...)
        if re.search(
            r"\b(?:cổng|cong|đóng|dong|mở|mo|giờ\s+giấc|gio\s+giac|giờ|gio|khung\s+giờ|từ|tu|đến|den|trước|truoc|sau|liên\s+hệ|lh|zalo|sáng|sang|tối|toi|đêm|dem|tỉ\s+lệ|tỷ\s+lệ)\b",
            line_clean,
            re.IGNORECASE,
        ) or re.search(r"\d{1,2}:\d{2}\s*[-–~]\s*\d{1,2}:\d{2}", line_clean):
            continue
        # Chỉ nhận dòng timestamp đứng độc lập hoặc dòng ngắn tiêu đề/footer Zalo (<= 45 ký tự)
        if len(line_clean) > 45 and not re.fullmatch(r".*?\b\d{1,2}:\d{2}\s*$", line_clean):
            continue
        match_time = re.search(r"(?:^|\s)(\d{1,2}):(\d{2})(?:\s|$)", line_clean)
        if match_time:
            h, minute = int(match_time.group(1)), int(match_time.group(2))
            if 0 <= h <= 23 and 0 <= minute <= 59:
                msg_time = reference_dt.replace(
                    hour=h, minute=minute, second=0, microsecond=0
                )
                if msg_time > reference_dt + timedelta(minutes=5):
                    msg_time -= timedelta(days=1)
                return msg_time

    return None


def has_area_value(area: str) -> bool:
    return bool(
        area
        and _normalize(area).strip()
        not in {"chua ro", "chua cap nhat", "khong ro", "n/a"}
    )


def omit_area_lines(fb_caption: str, threads_caption: str) -> Tuple[str, str]:
    fb_lines = [
        line for line in fb_caption.splitlines()
        if not line.startswith("📐 Diện tích:")
    ]
    threads_lines = []
    for line in threads_caption.splitlines():
        if line.startswith("📐 ") and " | 💰 " in line:
            _, price = line.split(" | 💰 ", 1)
            threads_lines.append(f"💰 {price}")
        elif not line.startswith("📐"):
            threads_lines.append(line)
    return "\n".join(fb_lines), "\n".join(threads_lines)


def sync_contact_lines(
    fb_caption: str,
    threads_caption: str,
    contact_phone: str,
) -> Tuple[str, str]:
    phone = (contact_phone or "").strip()
    if not phone:
        return fb_caption, threads_caption

    fb_lines = [
        f"📞 Liên hệ: {phone}" if line.startswith("📞 Liên hệ:") else line
        for line in fb_caption.splitlines()
    ]
    threads_lines = [
        f"📩 {phone}" if line.startswith("📩 ") else line
        for line in threads_caption.splitlines()
    ]
    return "\n".join(fb_lines), "\n".join(threads_lines)


def _format_price(amount: Decimal) -> str:
    if amount >= Decimal("1000000"):
        value = amount / Decimal("1000000")
        formatted = format(value.normalize(), "f")
        if "." in formatted:
            formatted = formatted.rstrip("0").rstrip(".")
        return f"{formatted} triệu/tháng"

    rounded = int(amount)
    return f"{rounded:,}".replace(",", ".") + " đ/tháng"


def _parse_number(value: str) -> Decimal:
    value = value.strip().replace(" ", "").strip(".,")
    if not value:
        return Decimal("0")
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", value):
        return Decimal(re.sub(r"[.,]", "", value))
    if "," in value and "." in value:
        return Decimal(re.sub(r"[.,]", "", value))
    normalized = value.replace(",", ".")
    if normalized.count(".") > 1 or not re.fullmatch(r"\d+(?:\.\d+)?", normalized):
        return Decimal("0")
    return Decimal(normalized)


def _extract_price(raw_text: str) -> str:
    # 1. Tìm giá trực tiếp ngay sau các từ khóa chỉ giá (ví dụ: giá duplex 6.200.000 đ, giá 3tr5, giá 4.5tr, giá 6M)
    keyword_price = re.search(
        r"(?:giá|gia|price|thuê|thue)\s*(?:phòng|tháng|duplex|studio|ccmn)?\s*[:\-]?\s*"
        r"(?P<full>\d{1,3}(?:[.,]\d{3})+(?!\d)|\d+(?:[.,]\d+)?\s*(?:triệu|trieu|tr|k)(?:\s*\d{1,3})?\b)"
        r"(?:\s*(?:đ|d|vnd|vnđ|/tháng|/thang))?",
        raw_text,
        re.IGNORECASE,
    )
    if keyword_price:
        val_str = keyword_price.group("full").strip()
        unit_m = re.match(
            r"(?P<num>\d+(?:[.,]\d+)?)\s*(?P<unit>triệu|trieu|tr|k)(?:\s*(?P<suf>\d{1,3}))?",
            val_str,
            re.IGNORECASE,
        )
        if unit_m:
            num = _parse_number(unit_m.group("num"))
            u = unit_m.group("unit").casefold()
            suf = unit_m.group("suf")
            if suf and u in {"triệu", "trieu", "tr"}:
                num += Decimal(suf) / Decimal(10 ** len(suf))
            multiplier = Decimal("1000000") if u in {"triệu", "trieu", "tr"} else Decimal("1000")
            amt = num * multiplier
            if amt >= Decimal("500000"):
                return _format_price(amt)
        elif re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", val_str):
            amt = _parse_number(val_str)
            if amt >= Decimal("500000"):
                return _format_price(amt)

    # 1b. Trường hợp viết tắt 'giá 6M', 'giá 5.5m' (chỉ nhận sau từ khóa giá/price rõ ràng)
    keyword_m_price = re.search(
        r"\b(?:giá|gia|price)\s*(?:phòng|tháng|chốt|chot)?\s*[:\-]?\s*"
        r"(?P<num>\d+(?:[.,]\d+)?)\s*m\b(?!(?:\s*2|\s*²|et|ét|/|2\b))",
        raw_text,
        re.IGNORECASE,
    )
    if keyword_m_price:
        amt = _parse_number(keyword_m_price.group("num")) * Decimal("1000000")
        if Decimal("500000") <= amt <= Decimal("100000000"):
            return _format_price(amt)

    unit_pattern = re.compile(
        r"(?<!\d)(\d+(?:[.,]\d+)?)\s*"
        r"(trieu|tr|nghin|ngan|k)(?:\s*(\d{1,3}))?\b"
    )
    amount_pattern = re.compile(
        r"(?<!\d)(\d{1,3}(?:[.,]\d{3})+)(?!\d)"
        r"(?:\s*(?:đ|d|vnd|vnđ))?",
        re.IGNORECASE,
    )
    lines = raw_text.splitlines()
    in_price_section = False
    price_section_lines = []
    for line in lines:
        norm = _normalize(line)
        if re.match(r"^\W*(?:gia|price)\b\s*:?\s*$", norm):
            in_price_section = True
            price_section_lines.append(line)
            continue
        if in_price_section:
            if not line.strip():
                continue
            if re.match(
                r"^\W*(?:noi that|dich vu|luu y|thanh toan|coc|hop dong|thang may|vi tri|dia chi|tien ich|mo ta)\b",
                norm,
            ) or re.match(r"^[✧🛑🏠📍✨🛵📅✅🚩📌🏆⭐]", line.strip()):
                in_price_section = False
            else:
                price_section_lines.append(line)

    price_lines = [
        line
        for line in lines
        if line in price_section_lines
        or re.search(r"\b(gia|price|cho thue|thue)\b", _normalize(line))
    ]
    other_lines = [line for line in lines if line not in price_lines]

    found_prices: List[str] = []

    def _add_price(amt: Decimal) -> None:
        if amt >= Decimal("500000"):
            formatted = _format_price(amt)
            if formatted not in found_prices:
                found_prices.append(formatted)

    for line in price_lines + other_lines:
        normalized_line = _normalize(line)
        if line not in price_lines and re.search(
            r"(?<!xe )\bdien\b(?!\s*(?:tich|may|thoai|lanh))|\b(nuoc|gui xe|wifi|internet|dich vu)\b|(?<!mien\s)\bphi\b",
            normalized_line,
        ):
            continue
        # Ưu tiên số tiền dạng đầy đủ (ví dụ 6.200.000 đ) trước trên dòng chứa giá
        match_amount = amount_pattern.search(line)
        if match_amount:
            _add_price(_parse_number(match_amount.group(1)))
            if line not in price_lines and found_prices:
                return ", ".join(found_prices)
            continue

        for match in unit_pattern.finditer(normalized_line):
            # Bỏ qua nếu là tiền điện, nước, dịch vụ lẻ
            prefix_pos = max(0, match.start() - 15)
            before_text = normalized_line[prefix_pos:match.start()]
            if re.search(r"\b(dien|nuoc|phi|dich vu|wifi|internet|xe)\s*:?$", before_text):
                continue
            amount = _parse_number(match.group(1))
            unit = match.group(2)
            suffix = match.group(3)
            if suffix and unit in {"trieu", "tr"}:
                amount += Decimal(suffix) / Decimal(10 ** len(suffix))
            multiplier = (
                Decimal("1000000")
                if unit in {"trieu", "tr"}
                else Decimal("1000")
            )
            _add_price(amount * multiplier)
        if line not in price_lines and found_prices:
            return ", ".join(found_prices)

    if found_prices:
        return ", ".join(found_prices)

    for line in lines:
        normalized_line = _normalize(line)
        if not re.search(r"\b(gia|price|cho thue|thue)\b", normalized_line):
            continue
        match = amount_pattern.search(line)
        if match:
            amt = _parse_number(match.group(1))
            if amt >= Decimal("500000"):
                return _format_price(amt)
    return ""


def _extract_area(raw_text: str) -> str:
    normalized = _normalize(raw_text).replace("²", "2")
    matches = re.finditer(
        r"(?<!\d)(\d+(?:[.,]\d+)?)\s*(?:m\s*2|met vuong)\b",
        normalized,
    )
    areas = []
    for match in matches:
        value = match.group(1).replace(",", ".")
        if value.endswith(".0"):
            value = value[:-2]
        areas.append(f"{value}m2")
    if not areas:
        return ""
    return ", ".join(dict.fromkeys(areas))


def _extract_phone(raw_text: str) -> str:
    phone_pattern = re.compile(
        r"(?<!\d)(?:(?:\+?84|0)[\s().-]?)?[35789](?:[\s().-]?\d){8}(?!\d)"
    )
    for match in phone_pattern.finditer(raw_text):
        digits = re.sub(r"\D", "", match.group(0))
        if digits.startswith("84") and len(digits) == 11:
            digits = "0" + digits[2:]
        elif len(digits) == 9:
            digits = "0" + digits
        if len(digits) == 10 and digits[1] in "35789":
            return digits
    return ""


def _extract_address(raw_text: str) -> str:
    # 1. Ưu tiên tiền tố tường minh 'địa chỉ', 'đ/c', 'đc', 'address'
    # Tránh khớp nhầm từ viết tắt 'dc' (= 'được') đứng giữa câu như 'ở dc ngay )'
    for line in raw_text.splitlines():
        match = (
            re.search(
                r"(?:^|[\s📌📍🏠🏡🏢⛳🏩👉•\-*])(?:địa\s*chỉ|dia\s*chi|đ/c|d/c|đc|dc|address)\s*[:\-]\s*(.+)",
                line,
                re.IGNORECASE,
            )
            or re.search(
                r"(?:^|[\s📌📍🏠🏡🏢⛳🏩👉•\-*])(?:địa\s*chỉ|dia\s*chi|đ/c|d/c|address)\s+(.+)",
                line,
                re.IGNORECASE,
            )
            or re.search(
                r"^\s*(?:[^\w\s]+\s*)*(?:đc|dc)\s+(.+)",
                line,
                re.IGNORECASE,
            )
        )
        if match:
            address = match.group(1).strip(" \t,;.-")
            # Cắt bỏ các icon/emoji phân tách (👉, 📌, 🏆, ⭐, ...)
            address = re.split(
                r"\s*(?:👉|📌|🏆|⭐|⚡|🏠|🏡|🔥|💥|🌟|⏰|💰|🎍|❣|✅|📍|🛑|📐|✨|🧨|📅|🚩)",
                address,
                maxsplit=1,
            )[0]
            # Cắt bỏ các tiêu đề mục tiếp theo (giá, trống, nội thất, dịch vụ,...)
            address = re.split(
                r"\s+(?:(?:giá(?:\s+thuê)?|trống|phòng\s+trống|diện\s+tích|dt|thang\s+máy|nội\s+thất|dịch\s+vụ|hợp\s+đồng|hđ|lưu\s+ý|cọc)\s*[:\-]|\bgiá\s+(?:duplex|studio|ccmn|\d))",
                address,
                maxsplit=1,
                flags=re.IGNORECASE,
            )[0]
            address = address.strip(" \t,;.-")
            if address and not re.fullmatch(r"(?:ngay|luôn|được|dc|ạ|nhé)[)\s]*", address, re.IGNORECASE):
                return address

    # 2. Tìm mẫu địa chỉ nhà cụ thể (số nhà, ngõ, ngách, hẻm) nằm ở bất kỳ đâu trong dòng
    for line in raw_text.splitlines():
        for m in re.finditer(
            r"\b(?:số\s+(?:nhà\s+)?\d+[^\n,;!•*]*|ngõ\s+\d+[^\n,;!•*]*|ngách\s+\d+[^\n,;!•*]*|hẻm\s+\d+[^\n,;!•*]*)"
            r"(?:\s*,\s*(?:ngõ|ngách|hẻm|đường|phố|phường|quận|huyện|thành\s+phố|tp\.?|kđt)\b[^\n,;!•*]*)*",
            line,
            re.IGNORECASE,
        ):
            clean_addr = m.group(0).strip(" \t,;.-")
            clean_addr = re.split(
                r"\s*(?:👉|📌|🏆|⭐|⚡|🏠|🏡|🔥|💥|🌟|⏰|💰|🎍|❣|✅|📍|🛑|📐|✨|🧨|📅|🚩)",
                clean_addr,
                maxsplit=1,
            )[0]
            clean_addr = re.split(
                r"\s+(?:(?:giá(?:\s+thuê)?|trống|phòng\s+trống|diện\s+tích|dt|thang\s+máy|nội\s+thất|dịch\s+vụ|hợp\s+đồng|hđ|lưu\s+ý|cọc)\s*[:\-]|\bgiá\s+(?:duplex|studio|ccmn|\d))",
                clean_addr,
                maxsplit=1,
                flags=re.IGNORECASE,
            )[0]
            # Nếu chỉ dính đúng 'Số 40' đứng trước dấu phẩy mà phía sau không phải ngõ/ngách/đường -> bỏ qua để finditer kiểm tra phần sau
            clean_addr = clean_addr.split(";")[0].strip(" \t,;.-")
            if len(clean_addr) >= 8:
                return clean_addr

    # 3. Fallback: Tiền tố 'vị trí' (thường dùng khi tin không ghi rõ số nhà)
    for line in raw_text.splitlines():
        if re.search(r"ưu\s*điểm\s*vị\s*trí|uu\s*diem\s*vi\s*tri", line, re.IGNORECASE):
            continue
        match = re.search(rf"(?:vị\s*trí|vi\s*tri)\s*[:\-]\s*(.+)", line, re.IGNORECASE)
        if match:
            address = match.group(1).strip(" \t,;.-")
            address = re.split(
                r"\s*(?:👉|📌|🏆|⭐|⚡|🏠|🏡|🔥|💥|🌟|⏰|💰|🎍|❣|✅|📍|🛑|📐|✨|🧨|📅|🚩)",
                address,
                maxsplit=1,
            )[0]
            address = re.split(
                r"\s+(?:(?:giá(?:\s+thuê)?|trống|phòng\s+trống|diện\s+tích|dt|thang\s+máy|nội\s+thất|dịch\s+vụ|hợp\s+đồng|hđ|lưu\s+ý|cọc)\s*[:\-]|\bgiá\s+(?:duplex|studio|ccmn|\d))",
                address,
                maxsplit=1,
                flags=re.IGNORECASE,
            )[0]
            address = address.strip(" \t,;.-")
            if address and not re.search(
                r"\b(?:cực\s*đẹp|siêu\s*đẹp|ưu\s*tiên|ô\s*tô\s*(?:đua|đỗ)|nhiều\s*bãi\s*xe)\b",
                address,
                re.IGNORECASE,
            ):
                return address

    # 4. Fallback: Dòng bắt đầu bằng icon địa điểm (🏠, 🏡, 📍, 🏢, ⛳, 🏩) kèm số nhà / đường / quận
    for line in raw_text.splitlines():
        m_loc = re.match(r"^\s*(?:🏠|🏡|📍|🏢|⛳|🏩)\s*(.+)$", line)
        if m_loc:
            candidate = m_loc.group(1).strip(" \t,;.-")
            if re.search(r"\b(?:giá|trống|dt|diện\s*tích|điện|nước|nội\s*thất|cọc|lh|liên\s*hệ)\b", candidate, re.IGNORECASE):
                continue
            if len(candidate) >= 6 and (
                re.search(r"\d+", candidate)
                or _extract_district(candidate)
                or re.search(r"\b(?:ngõ|ngách|phố|đường|hẻm|chung\s*cư|ccmn|khu|làng|xã|phường)\b", candidate, re.IGNORECASE)
            ):
                return candidate

    # 5. Fallback: Cụm 'tại <số nhà> <tên đường/khu vực>' (vd: 'CHDV Tại 67 Đình Thôn - Mỹ Đình')
    for line in raw_text.splitlines():
        m_at = re.search(r"\btại\s+((?:số\s+)?\d+[a-z]?(?:/\d+)*\s+[^\n;!•*]+)", line, re.IGNORECASE)
        if m_at:
            candidate = re.split(
                r"\s*(?:👉|📌|🏆|⭐|⚡|🏠|🏡|🔥|💥|🌟|⏰|💰|🎍|❣|✅|📍|🛑|📐|✨|🧨|📅|🚩)",
                m_at.group(1).strip(" \t,;.-"),
                maxsplit=1,
            )[0]
            candidate = re.split(
                r"\s+(?:(?:giá(?:\s+thuê)?|trống|phòng\s+trống|diện\s+tích|dt|thang\s+máy|nội\s+thất|dịch\s+vụ|hợp\s+đồng|hđ|lưu\s+ý|cọc)\s*[:\-])",
                candidate,
                maxsplit=1,
                flags=re.IGNORECASE,
            )[0].strip(" \t,;.-")
            if len(candidate) >= 8 and not re.search(r"\b(?:khu\s+vực|tầng|phòng)\b", candidate[:12], re.IGNORECASE):
                return candidate

    # 6. Fallback: Địa chỉ dạng gạch chéo ở đầu dòng (vd: '👉 1/70/1395 giải phóng.' hoặc '141/1194 Láng')
    for line in raw_text.splitlines():
        m_slash = re.match(
            r"^\s*(?:👉|🏠|🏡|📍|🏢|⛳|🏩|•|\-|\*)?\s*(\d+[a-z]?(?:/\s*\d+[a-z]?){1,4}\s+[^\n,;!•*]{3,})$",
            line,
            re.IGNORECASE,
        )
        if m_slash:
            cand = re.split(
                r"\s*(?:👉|📌|🏆|⭐|⚡|🏠|🏡|🔥|💥|🌟|⏰|💰|🎍|❣|✅|📍|🛑|📐|✨|🧨|📅|🚩)",
                m_slash.group(1).strip(" \t,;.-"),
                maxsplit=1,
            )[0].strip(" \t,;.-")
            slash_count = cand.split()[0].count("/") if cand else 0
            if len(cand) >= 8 and (
                slash_count >= 2
                or not re.search(r"^\d{1,2}/\d{1,2}\s+(?:trống|vào|ở|check|hết|khai)", cand, re.IGNORECASE)
            ):
                return cand

    return ""


def _strip_listing_codes_for_district(normalized: str) -> str:
    """Loại bỏ mã giỏ hàng (vd: 'ma q19', 'ma q24', 'q17 30%') để không nhận nhầm thành Quận."""
    cleaned = re.sub(r"\bma\s*[:\-]?\s*[a-z]*\d+[a-z0-9/_-]*\b", " ", normalized)
    cleaned_lines = []
    for line in cleaned.splitlines():
        if re.search(r"\b(?:q|m|h|st)\d+\b", line) and re.search(r"(?:\bhh\b|\d+\s*%|\bhd\s*\d)", line):
            line = re.sub(r"\bq\d+\b", " ", line)
        cleaned_lines.append(line)
    return "\n".join(cleaned_lines)


def _extract_district(raw_text: str) -> str:
    normalized = _normalize(raw_text)
    districts = [
        ("cau giay", "Cầu Giấy"),
        ("dong da", "Đống Đa"),
        ("ba dinh", "Ba Đình"),
        ("hoan kiem", "Hoàn Kiếm"),
        ("hai ba trung", "Hai Bà Trưng"),
        ("thanh xuan", "Thanh Xuân"),
        ("hoang mai", "Hoàng Mai"),
        ("long bien", "Long Biên"),
        ("nam tu liem", "Nam Từ Liêm"),
        ("bac tu liem", "Bắc Từ Liêm"),
        ("ha dong", "Hà Đông"),
        ("tay ho", "Tây Hồ"),
        ("thanh tri", "Thanh Trì"),
        ("gia lam", "Gia Lâm"),
        ("dong anh", "Đông Anh"),
        ("hoai duc", "Hoài Đức"),
        ("binh thanh", "Bình Thạnh"),
        ("go vap", "Gò Vấp"),
        ("phu nhuan", "Phú Nhuận"),
        ("tan binh", "Tân Bình"),
        ("tan phu", "Tân Phú"),
        ("binh tan", "Bình Tân"),
        ("thu duc", "Thủ Đức"),
        ("hoc mon", "Hóc Môn"),
        ("nha be", "Nhà Bè"),
        ("binh chanh", "Bình Chánh"),
        ("cu chi", "Củ Chi"),
        ("can gio", "Cần Giờ"),
    ]
    # Ưu tiên dòng cấu trúc 'Phường - Xã / Quận - Huyện: ... / <Quận>' nếu có
    structured_match = re.search(
        r"phuong\s*-\s*xa\s*/\s*quan\s*-\s*huyen\s*:\s*[^/\n]+/\s*([^\n,;]+)",
        normalized,
    )
    if structured_match:
        tail = structured_match.group(1).strip()
        for normalized_name, display_name in districts:
            if re.search(rf"\b{re.escape(normalized_name)}\b", tail):
                return display_name

    # Ưu tiên quận có tên (Hà Nội / TP.HCM) trước quận đánh số
    for normalized_name, display_name in districts:
        if re.search(rf"\b{re.escape(normalized_name)}\b", normalized):
            return display_name

    # Chỉ nhận Quận 1..12 nếu không phải mã giỏ hàng (Mã Q19, Mã Q24...)
    cleaned_for_num = _strip_listing_codes_for_district(normalized)
    numeric = re.search(
        r"\b(?:quan\s*\.?\s*([1-9]|1[0-2])|q\s*\.?\s*([1-9]|1[0-2]))\b",
        cleaned_for_num,
    )
    if numeric:
        district_num = numeric.group(1) or numeric.group(2)
        return f"Quận {int(district_num)}"
    return ""


def _extract_city(raw_text: str) -> str:
    normalized = _normalize(raw_text)
    cities = [
        (("ha noi", "hanoi"), "Hà Nội"),
        (("da nang", "danang"), "Đà Nẵng"),
        (("can tho", "cantho"), "Cần Thơ"),
        (("hai phong", "haiphong"), "Hải Phòng"),
        (("binh duong",), "Bình Dương"),
        (("dong nai",), "Đồng Nai"),
        (("ba ria", "vung tau"), "Bà Rịa - Vũng Tàu"),
        (("ho chi minh", "tp hcm", "tphcm", "sai gon"), "TP. Hồ Chí Minh"),
    ]
    for variants, display_name in cities:
        if any(re.search(rf"\b{re.escape(variant)}\b", normalized) for variant in variants):
            return display_name
    hanoi_districts = (
        "cau giay", "dong da", "ba dinh", "hoan kiem", "hai ba trung",
        "thanh xuan", "hoang mai", "long bien", "nam tu liem", "bac tu liem",
        "ha dong", "tay ho", "xuan dinh", "xuan phuong", "dinh cong",
    )
    if any(re.search(rf"\b{re.escape(name)}\b", normalized) for name in hanoi_districts):
        return "Hà Nội"
    cleaned_for_num = _strip_listing_codes_for_district(normalized)
    if re.search(r"\b(?:quan\s*\.?\s*(?:[1-9]|1[0-2])|q\s*\.?\s*(?:[1-9]|1[0-2]))\b", cleaned_for_num):
        return "TP. Hồ Chí Minh"
    return ""


def _extract_amenities(raw_text: str) -> List[str]:
    normalized = _normalize(raw_text)
    amenities = []
    patterns = [
        (r"may lanh|dieu hoa", "Máy lạnh"),
        (r"tu lanh", "Tủ lạnh"),
        (r"gac lung|co gac|\bgac\b", "Gác lửng"),
        (r"ban cong", "Ban công"),
        (r"thang may", "Thang máy"),
        (r"may giat chung", "Máy giặt chung"),
        (r"may giat", "Máy giặt"),
        (r"khong chung chu", "Không chung chủ"),
        (r"gio tu do|tu do gio giac", "Giờ giấc tự do"),
        (r"bep rieng|ke bep", "Kệ bếp"),
        (r"wifi|internet", "Wi-Fi"),
        (r"giuong nem", "Giường nệm"),
        (r"noi that", "Nội thất"),
        (r"camera", "Camera an ninh"),
        (r"bao ve", "Bảo vệ"),
        (r"cua so", "Cửa sổ"),
        (r"nha ve sinh rieng|wc rieng", "WC riêng"),
        (r"cho de xe|bai xe", "Chỗ để xe"),
    ]
    for pattern, label in patterns:
        if re.search(pattern, normalized) and label not in amenities:
            amenities.append(label)
    return amenities


def _extract_deposit(raw_text: str) -> str:
    for line in raw_text.splitlines():
        shorthand = re.search(
            r"\b(\d+)\s*cọc\s*(\d+)\b",
            line,
            re.IGNORECASE,
        )
        if shorthand:
            return f"{shorthand.group(1)} cọc {shorthand.group(2)}"
        matches = list(re.finditer(
            r"(?:cọc|dat coc|deposit)\s*[:\-]?\s*"
            r"(\d+(?:[.,]\d+)?\s*(?:tháng|thang|tr|triệu|trieu|đ|d)?|"
            r"thỏa thuận|thoa thuan)",
            line,
            re.IGNORECASE,
        ))
        if matches:
            deposit = matches[-1].group(1).strip(" .")
            return deposit.strip(" .")
    return ""


def _extract_extra_fees(raw_text: str) -> str:
    fee_terms = (
        r"(?<!xe )\bdien\b(?!\s*tich)",
        r"\bnuoc\b",
        r"\bgui xe\b",
        r"\bwifi\b",
        r"\binternet\b",
        r"\bdich vu\b",
        r"\bdvc\b",
    )
    fee_parts = []
    for line in raw_text.splitlines():
        for part in re.split(r"[,;|*•❣🧨✅💸✨🚩🛑📌]", line):
            normalized = _normalize(part)
            has_fee_label = any(re.search(term, normalized) for term in fee_terms)
            has_fee_amount = bool(
                re.search(r"\d[\d.,]*\s*(?:k|đ|d|dong|kw|kwh|m3)\b", normalized)
                or re.search(r"\b(free|mien phi|bao phi)\b", normalized)
            )
            if has_fee_label and has_fee_amount:
                if part.strip() and part.strip() not in fee_parts:
                    fee_parts.append(part.strip(" ."))
    return ", ".join(fee_parts)


def _format_caption_price(price: str) -> str:
    match = re.fullmatch(
        r"\s*(\d+(?:[.,]\d+)?)\s*triệu(?:\s*/\s*tháng)?\s*",
        price,
        re.IGNORECASE,
    )
    if not match:
        return price
    amount = Decimal(match.group(1).replace(",", ".")) * Decimal("1000000")
    return f"{int(amount):,}".replace(",", ".") + "đ/tháng"


def _accepts_electric_vehicles(raw_text: str) -> bool:
    normalized = _normalize(raw_text)
    if re.search(r"\bkhong\b.{0,20}\b(nhan|cho phep|co cho)\b.{0,30}\bxe dien\b", normalized):
        return False
    if re.search(r"\bkhong xe dien\b", normalized):
        return False
    return bool(
        re.search(r"\b(?:nhan|chap nhan)\s+xe dien\b", normalized)
        or re.search(r"\bcho phep\b.{0,20}\bxe dien\b", normalized)
        or re.search(r"\bco cho sac xe dien\b", normalized)
    )


def _accepts_foreigners(raw_text: str) -> bool:
    normalized = _normalize(raw_text)
    if re.search(
        r"\b(?:khong|ko)\s*(?:cho|nhan|cho phep)[^\n,.;]{0,25}?(?:(?:khach|nguoi)\s*)?(?:nuoc|nc)\s*ngoai\b",
        normalized,
    ):
        return False
    return bool(
        re.search(
            r"\b(nhan khach (?:nuoc|nc) ngoai|cho (?:thue )?(?:khach|nguoi) (?:nuoc|nc) ngoai|"
            r"nguoi (?:nuoc|nc) ngoai o duoc)\b",
            normalized,
        )
    )


def _extract_title(raw_text: str, district: str, price: str, address: str = "") -> str:
    ignored_prefixes = (
        "dia chi", "gia", "dien tich", "dt", "lien he", "sdt",
        "coc", "dien", "nuoc", "vi tri", "ma", "tin nhan", "loai phong",
    )
    for line in raw_text.splitlines():
        title = re.sub(r"^[^\w]+", "", line.strip())
        if not title:
            continue
        normalized_title = _normalize(title)
        if normalized_title.startswith(ignored_prefixes):
            continue
        if len(title) <= 120 and not re.search(
            r"\b(dia chi|gia|dich vu|trong|lien he)\b",
            normalized_title,
        ) and re.search(r"\b(phong tro|studio|ccmn|can ho|cho thue)\b", normalized_title):
            candidate = title[:120]
            # Loại bỏ chi tiết số nhà, ngách, ngõ khỏi tiêu đề bài đăng để tránh lộ địa chỉ trên caption FB/Threads
            if address:
                candidate = re.sub(re.escape(address), "", candidate, flags=re.IGNORECASE)
            candidate = re.sub(
                r"\b(?:số\s+\d+|ngách\s+\d+|ngõ\s+\d+|hẻm\s+\d+)[^\n,|💥🔥*]*",
                "",
                candidate,
                flags=re.IGNORECASE,
            )
            candidate = re.sub(r"^[^\w]+|[^\w]+$", "", candidate).strip(" -–,|")
            candidate = re.sub(r"\s+", " ", candidate)
            if candidate and len(candidate) >= 5:
                return candidate
    location = district or "khu vực chưa rõ"
    amount = price or "giá liên hệ"
    return f"Phòng trọ cho thuê tại {location} - {amount}"


def _amount_to_vnd(value: str) -> int:
    normalized = _normalize(value).replace(" ", "")
    match = re.fullmatch(
        r"(\d+(?:[.,]\d+)?)(trieu|tr|m|nghin|ngan|k)(\d{1,3})?",
        normalized,
    )
    if match:
        amount = _parse_number(match.group(1))
        unit = match.group(2)
        suffix = match.group(3)
        if suffix and unit in {"trieu", "tr", "m", "k"}:
            amount += Decimal(suffix) / Decimal(10 ** len(suffix))
        multiplier = (
            Decimal("1000000")
            if unit in {"trieu", "tr", "m"}
            else Decimal("1000")
        )
        return int(amount * multiplier)

    plain_number = re.fullmatch(r"[\d.,]+(?:đ|d|vnd)?", normalized)
    if not plain_number:
        return 0
    numeric = re.sub(r"(?:đ|d|vnd)$", "", normalized)
    return int(_parse_number(numeric))


def _extract_amount_after(label: str, raw_text: str) -> int:
    match = re.search(
        rf"\b{label}\b\s*[:\-]?\s*"
        r"([\d.,]+\s*(?:(?:tr|triệu|trieu|m|nghìn|nghin|ngàn|ngan|k)"
        r"\s*\d{0,3}|đ|d|vnd)?)",
        raw_text,
        re.IGNORECASE,
    )
    return _amount_to_vnd(match.group(1)) if match else 0


def _extract_fee(label: str, raw_text: str) -> Tuple[int, str]:
    match = re.search(
        rf"(?<!\w)(?:{label})\s*:?\s*"
        r"([\d.,]+\s*(?:k\s*\d{0,3}|đ|d)?)\s*/\s*(?:1\s*)?([^\s,;()\n]+)",
        raw_text,
        re.IGNORECASE,
    )
    if not match:
        return 0, ""
    return _amount_to_vnd(match.group(1)), match.group(2).strip(".")


def _extract_fee_amount(label: str, raw_text: str) -> int:
    """Trích xuất mức phí có đơn vị tiền (k, đ, d) khi bài đăng không ghi '/đơn vị'."""
    match = re.search(
        rf"(?<!\w)(?:{label})\s*:?\s*"
        r"([\d.,]+\s*(?:k\s*\d{0,3}|đ|d))(?=\s|$|[,.;()\-/])",
        raw_text,
        re.IGNORECASE,
    )
    return _amount_to_vnd(match.group(1)) if match else 0


def _fee_unit(unit: str) -> str:
    norm_unit = _normalize(unit).strip(".")
    if norm_unit in {"n", "ng", "1n", "1ng", "nguoi"} or norm_unit.startswith("ng"):
        return "người"
    if norm_unit in {"so", "khoi", "m3"}:
        return "số/khối"
    if norm_unit in {"phong", "p"}:
        return "phòng"
    return unit


def _split_address(address: str) -> Tuple[str, str, str]:
    address = re.sub(r"\s+", " ", address).strip(" ,.;")
    address_words = {"số", "nhà", "ngõ", "ngách", "ngo", "sn", "hẻm", "kiệt", "lô"}
    end = 0
    for match in re.finditer(r"\S+", address):
        token = match.group(0).strip(",.;").casefold()
        if token in address_words or re.search(r"\d", token):
            end = match.end()
        else:
            break
    number_part = address[:end].strip(" ,.;")
    detail_part = address[end:].strip(" ,.;-–")
    detail_part = re.sub(r"\([^)]*\)", " ", detail_part)
    normalized_detail = _normalize(detail_part)
    noise_markers = (
        r"\bmien\s+phi\b",
        r"\bco\s+nhan\s+xe\s+dien\b",
        r"\bnhan\s+xe\s+dien\b",
    )
    noise_matches = [
        match.start()
        for marker in noise_markers
        if (match := re.search(marker, normalized_detail))
    ]
    if noise_matches:
        detail_part = detail_part[:min(noise_matches)]
    detail_part = detail_part.replace("/", " ")
    detail_part = re.sub(
        r"\b(?:phòng|nhà|số|ngách|ngõ|ngo)\b",
        " ",
        detail_part,
        flags=re.IGNORECASE,
    )
    detail_part = " ".join(
        token for token in detail_part.split() if not re.search(r"\d", token)
    ).strip(" ,.;:-–()[]")
    alley_match = re.search(r"\b(?:ngõ|ngo)\s*([^\s,/]+)", number_part, re.IGNORECASE)
    return number_part, alley_match.group(1) if alley_match else "", detail_part


def extract_alley(address: str) -> str:
    return _split_address(address)[1]


def extract_address_detail(address: str) -> str:
    return _split_address(address)[2]


def _extract_available_date(raw_text: str) -> str:
    match = (
        re.search(r"ngày vào\s*:?\s*(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?", raw_text, re.IGNORECASE)
        or re.search(r"(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\s*trống", raw_text, re.IGNORECASE)
        or re.search(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b", raw_text)
    )
    if match:
        day, month = int(match.group(1)), int(match.group(2))
        year_text = match.group(3)
        today = date.today()
        try:
            if year_text:
                year = int(year_text)
                return date(year + 2000 if year < 100 else year, month, day).isoformat()
            candidate = date(today.year, month, day)
            if candidate < today - timedelta(days=60):
                candidate = date(today.year + 1, month, day)
            return candidate.isoformat()
        except ValueError:
            return ""
    normalized = _normalize(raw_text)
    if re.search(r"\b(?:vao\s+(?:o|duoc)\s+luon|o\s+luon)\b", normalized):
        return "luôn"
    if re.search(r"\btrong\s+cuoi\s+thang\b|\bcuoi\s+thang\s+vao\s+o\b", normalized):
        return "cuối tháng"
    if re.search(r"\bdang\s+trong\b", normalized):
        return "trống"
    return ""


def extract_vacant_rooms(raw_text: str) -> str:
    vacancy_pattern = re.compile(
        r"\b(?:phòng\s+trống|trống\s+phòng|số\s+phòng|trống)\s*:?\s*([^\n]*)",
        re.IGNORECASE,
    )
    for match in vacancy_pattern.finditer(raw_text):
        value = re.split(r"[🎍❣🛑📍💰✨🏠🛵📅✅🚩📌🏆⭐👉]", match.group(1), maxsplit=1)[0]
        value = re.split(
            r"\b(?:phòng|nội thất|dịch vụ|lưu ý)\s*:|\bgiới hạn\s+\d+",
            value,
            maxsplit=1,
            flags=re.IGNORECASE,
        )[0]
        room_codes = re.findall(r"(?<!\w)p?\d{3}(?!\w)", value, re.IGNORECASE)
        if room_codes:
            return ", ".join(dict.fromkeys(code.upper() for code in room_codes))
        count = re.match(r"\s*(?:đang\s+trống|còn|trống)?\s*\(?\s*(\d+)\s*(?:phòng|p)\b", value, re.IGNORECASE)
        if count:
            return f"{count.group(1)}p"

    # Tìm danh sách số phòng dạng: 👉604, 504 hoặc 604, 504 giá ...
    room_list_match = re.search(
        r"(?:^|[\n👉•\-\*])\s*(?:p?\d{3}\s*(?:,\s*p?\d{3})+)\b",
        raw_text,
        re.MULTILINE | re.IGNORECASE,
    )
    if room_list_match:
        codes = re.findall(r"(?<!\w)p?\d{3}(?!\w)", room_list_match.group(0), re.IGNORECASE)
        if codes:
            return ", ".join(dict.fromkeys(code.upper() for code in codes))

    # Fallback: tìm các mã phòng dạng P201, P203 trong tin
    p_codes = re.findall(r"(?<!\w)p\d{3}(?!\w)", raw_text, re.IGNORECASE)
    if p_codes:
        return ", ".join(dict.fromkeys(code.upper() for code in p_codes))

    vacant_codes = re.findall(
        r"^\s*(?:👉\s*)?(p?\d{3})\b",
        raw_text,
        re.MULTILINE | re.IGNORECASE,
    )
    return ", ".join(dict.fromkeys(code.upper() for code in vacant_codes))


def _extract_electric_vehicle_rule(raw_text: str) -> str:
    positive_lines = []
    charging_fee_lines = []
    has_negative_rule = False
    for line in raw_text.splitlines():
        normalized_line = _normalize(line)
        if "xe dien" not in normalized_line:
            continue
        if re.search(
            r"\b(?:khong|ko|k)\s+(?:nhan\b.{0,30}|cho phep\b.{0,20}|"
            r"duoc\b.{0,20})?xe dien\b",
            normalized_line,
        ):
            has_negative_rule = True
            continue
        if "sac xe dien" in normalized_line:
            charging_fee_lines.append(normalized_line)
        accepts_vehicle = bool(
            re.search(
                r"\b(?:nhan|chap nhan|cho phep)\b.{0,30}\bxe dien\b",
                normalized_line,
            )
            or re.search(r"\bxe dien\s*[:：]", normalized_line)
            or re.search(
                r"\bxe dien\b.{0,15}\b(?:mien phi|free)\b", normalized_line
            )
            or re.search(
                r"\bxe dien\s+\d+(?:[.,]\d+)?\s*(?:k|nghin|ngan|d|dong)\b",
                normalized_line,
            )
            or re.search(
                r"\b(?:co|cho)\s+(?:cho\s+)?de\s+xe dien\b",
                normalized_line,
            )
        )
        if accepts_vehicle:
            positive_lines.append(normalized_line)

    if has_negative_rule and not positive_lines:
        return "Không"
    if has_negative_rule or not positive_lines:
        return ""

    fee_pattern = re.compile(
        r"(?<!\d)(\d+(?:[.,]\d+)*(?:\s*(?:k|nghin|ngan|d|dong))?"
        r"\s*/\s*(?:\d+\s*)?(?:xe|thang|th|nguoi|ng|phong)"
        r"(?:\s*/\s*(?:xe|thang|th|nguoi|ng|phong))?)"
    )
    for line in positive_lines + charging_fee_lines:
        fee = fee_pattern.search(line)
        if fee:
            rate = re.sub(r"\s+", "", fee.group(1))
            rate = re.sub(
                r"/1(?=(?:xe|thang|th|nguoi|ng|phong))", "/", rate
            )
            for source, replacement in (
                ("thang", "tháng"),
                ("th", "tháng"),
                ("nguoi", "người"),
                ("ng", "người"),
                ("phong", "phòng"),
                ("dong", "đồng"),
                ("nghin", "nghìn"),
                ("ngan", "ngàn"),
            ):
                rate = re.sub(rf"\b{source}\b", replacement, rate)
            return f"Có ({rate})"
        if re.search(
            r"\b(?:mien phi|free)\s+(?:cho\s+)?xe dien\b|"
            r"\bxe dien\s*[:：]?\s*(?:duoc\s+)?(?:mien phi|free)\b",
            line,
        ):
            return "Có (miễn phí)"

    return "Có"


_LISTING_CODE_PREFIX_STOPWORDS = {
    "hh", "hd", "th", "tr", "km", "pn", "pk", "wc", "ng", "dv", "mg", "dt", "sp", "pccc", "ctv",
}


def _extract_listing_code(normalized: str) -> str:
    code = re.search(
        r"\bma\s*:?\s*([a-z]+\d+(?:[_/-][a-z0-9/_-]+)*)",
        normalized,
        re.IGNORECASE,
    )
    if code:
        return code.group(1).upper()

    # Fallback: mã tin đứng độc lập ở phần đầu tin (vd: "Hh50% dẫn +5%.   NVH452",
    # "🌹50%12th ctv dẫn + 5%     NVH327") mà không có chữ "mã" đứng trước.
    header_lines = [line.strip() for line in normalized.splitlines() if line.strip()][:4]
    for line in header_lines:
        for match in re.finditer(
            r"\b([a-z]{2,5})(\d{2,}(?:[_/-][a-z0-9/_-]+)*)\b(?!\s*%)",
            line,
            re.IGNORECASE,
        ):
            prefix = match.group(1).lower()
            if prefix in _LISTING_CODE_PREFIX_STOPWORDS:
                continue
            before = line[: match.start()].rstrip()
            if re.search(r"\b(?:so|ngo|ngach|hem|tang|phong|nha|toa|lo|khu)\s*$", before):
                continue
            return f"{match.group(1)}{match.group(2)}".upper()

    return ""


def _extract_listing_details(raw_text: str, address: str) -> Dict[str, Any]:
    normalized = _normalize(raw_text)
    address_number, alley, address_detail = _split_address(address)
    listing_code = _extract_listing_code(normalized)
    commission = re.search(r"(\d+)\s*%", raw_text)
    lease = re.search(
        r"(\d{1,2})\s*(?:tháng|thang|th(?![a-zà-ỹ])|t\b)",
        raw_text,
        re.IGNORECASE,
    )
    nk_match = re.search(
        r"\b(?P<n>\d+)\s*(?:n|ngu|pn)\s*(?P<k>\d+)\s*(?:k|khach|pk)\b",
        normalized,
    )
    if nk_match:
        room_type_value = f"{nk_match.group('n')}N{nk_match.group('k')}K"
    else:
        room_type = re.search(r"\b(studio|ccmn|duplex)\b", normalized)
        if room_type:
            room_type_value = room_type.group(1).upper()
        else:
            room_type = re.search(
                r"(?:loại phòng|mô tả)\s*:?\s*([^\n,;]+)",
                raw_text,
                re.IGNORECASE,
            )
            room_type_value = room_type.group(1).strip() if room_type else ""

    vacant_rooms = extract_vacant_rooms(raw_text)
    extracted_price = _extract_price(raw_text)
    if extracted_price and ", " in extracted_price:
        distinct_prices = [p.strip() for p in extracted_price.split(",") if p.strip()]
        existing_rooms = [r.strip() for r in vacant_rooms.split(",") if r.strip()] if vacant_rooms else []
        if len(distinct_prices) >= 2 and len(existing_rooms) < len(distinct_prices):
            vacant_rooms = str(len(distinct_prices))

    fix_price = _extract_amount_after("fix", raw_text)
    if not fix_price:
        multi_prices = []
        for line in raw_text.splitlines():
            if re.match(r"^\s*[―\-•\*\+]\s*", line):
                m_tr = re.search(r"(\d+)\s*tr\s*(\d+)?", line, re.IGNORECASE)
                if m_tr:
                    whole = int(m_tr.group(1))
                    frac = m_tr.group(2)
                    if frac:
                        val = int(Decimal(f"{whole}.{frac}") * 1000000)
                    else:
                        val = whole * 1000000
                    multi_prices.append(val)
        distinct_prices = sorted(set(multi_prices))
        if len(distinct_prices) < 2:
            all_tr_prices = []
            for m_tr in re.finditer(r"\b(\d+)\s*tr\s*(\d+)?\b", raw_text, re.IGNORECASE):
                whole = int(m_tr.group(1))
                frac = m_tr.group(2)
                if frac:
                    val = int(Decimal(f"{whole}.{frac}") * 1000000)
                else:
                    val = whole * 1000000
                all_tr_prices.append(val)
            distinct_prices = sorted(set(all_tr_prices))
        if len(distinct_prices) >= 2:
            fix_price = f"{distinct_prices[0]} - {distinct_prices[-1]}"
        else:
            extracted_price = _extract_price(raw_text)
            if extracted_price:
                match_million = re.search(r"(\d+(?:\.\d+)?)\s*triệu", extracted_price)
                if match_million:
                    fix_price = int(Decimal(match_million.group(1)) * 1000000)
                else:
                    num_only = re.sub(r"[^\d]", "", extracted_price)
                    if num_only:
                        fix_price = int(num_only)

    electric_fee, _ = _extract_fee(r"điện(?!\s*chung)", raw_text)
    if not electric_fee:
        m_elec = re.search(
            r"(?<!\w)(?<!xe\s)điện(?!\s*(?:chung|thoại|máy|tử|lạnh))\s*:?\s*"
            r"([\d.,]+\s*(?:k\s*\d{0,3}|đ|d))(?=\s|$|[,.;()\-/])",
            raw_text,
            re.IGNORECASE,
        )
        if m_elec:
            electric_fee = _amount_to_vnd(m_elec.group(1))
    water_fee, water_unit = _extract_fee("nước", raw_text)
    if not water_fee:
        water_fee = _extract_fee_amount("nước", raw_text)
    normalized_water_unit = _fee_unit(water_unit) if water_unit else ""
    internet_label = r"(?:mạng|net|wifi|internet)"
    internet_fee, _ = _extract_fee(internet_label, raw_text)
    if not internet_fee:
        internet_fee = _extract_fee_amount(internet_label, raw_text)
    common_label = (
        r"(?:dịch vụ chung|d[iị]ch vu chung|dv chung|dvc|pdv|phí dv|"
        r"phí dịch vụ(?:\s*,\s*vệ sinh(?:\s*,\s*điện chung)?)?|"
        r"dịch vụ|dich vu|dvu|dv|mg\s*&\s*vs(?:\s*&\s*dvc)?)"
    )
    common_fee, common_unit = _extract_fee(common_label, raw_text)
    if not common_fee:
        common_fee = _extract_fee_amount(common_label, raw_text)
    normalized_common_unit = _fee_unit(common_unit) if common_unit else ""
    washing_fee, _ = _extract_fee(
        r"(?:(?:phí\s*)?máy giặt(?:\s*[,/&]\s*máy sấy|\s*sấy)?|giặt\s*sấy)(?:\s*(?:chung|riêng))?",
        raw_text,
    )
    parking = re.search(
        r"\bxe(?:\s*thứ\s*\d+)?\s*:?\s*([\d.,]+\s*(?:k|đ|d))\s*/\s*(?:xe|tháng)",
        raw_text,
        re.IGNORECASE,
    )
    parking_free = re.search(
        r"\b(?:de\s*xe|gui\s*xe)\s*(?:mien\s*phi|free)\b|\b(?:mien\s*phi|free)\s*(?:de\s*xe|gui\s*xe)\b",
        normalized,
    )
    motorbike_limit = re.search(
        r"\b(\d+\s*xe\s*(?:máy|mấy))\b|(?:giới hạn|tối đa)[^\n.;]{0,25}?\b(\d+\s*xe(?:\s*(?:máy|mấy))?)\b",
        raw_text,
        re.IGNORECASE,
    )
    washing_types = list(dict.fromkeys(
        match.casefold()
        for match in re.findall(r"máy giặt(?:\s*sấy)?\s*(chung|riêng)", raw_text, re.IGNORECASE)
    ))
    deposit = re.search(r"\b(\d(?:[.,]\d)?)\s*cọc\s*(\d(?:[.,]\d)?)", raw_text, re.IGNORECASE)
    if deposit:
        deposit_terms = f"{deposit.group(1)} cọc {deposit.group(2)}"
    else:
        deposit_terms = _extract_deposit(raw_text)
    max_people = re.search(r"(?:tối đa|giới hạn)\s*(\d+)\s*người", raw_text, re.IGNORECASE)
    pet_negative = re.search(
        r"\b(?:khong|ko)\s+(?:nhan|cho|duoc|nuoi)[^\n,.;]{0,25}?"
        r"(?:pet|thu cung|dong vat|cho|meo)|(?:pet|thu cung|dong vat|cho|meo)\s*:\s*(?:khong|ko|cam|no)\b|"
        r"\bcam\s+(?:nuoi\s+)?(?:cho|meo|pet|thu cung|dong vat)\b",
        normalized,
    )
    pet_positive = re.search(
        r"(?:nhan|nuoi)\s+(?:pet|thu cung|dong vat|cho|meo)|"
        r"\bco\s+(?:pet|thu cung|meo)\b|"
        r"\bco\s+ch[oó]\b|"
        r"(?:pet|thu cung|cho|meo)\s*(?:nho|oke|ok|duoc)",
        normalized,
    )
    # Tránh nhận nhầm "có chỗ" (có chỗ để xe / có chỗ phơi) thành "có chó"
    if pet_positive and not re.search(r"pet|thu cung|dong vat|meo|ch[oó]", raw_text, re.IGNORECASE):
        pet_positive = None
    electric_vehicle = _extract_electric_vehicle_rule(raw_text)
    pccc = "pccc" if re.search(r"\bpccc\b", normalized) else ""
    foreign_negative = re.search(
        r"\b(?:khong|ko)\s*(?:cho|nhan|cho phep)[^\n,.;]{0,25}?(?:(?:khach|nguoi)\s*)?(?:nuoc|nc)\s*ngoai",
        normalized,
    )
    foreign_positive = _accepts_foreigners(raw_text)
    nearby = ""
    _nearby_stop_re = re.compile(
        r"^(?:khong|ko|nhan|dia chi|gia|dien|nuoc|mang|wifi|net|"
        r"dich vu|dvc|pdv|dv|phong|trong|lien he|lh|ma|xe|thang may|"
        r"noi that|giuong|tu |ban |sofa|dieu hoa|nong lanh|may giat|may say|"
        r"loai phong|dien tich|dt\b|tang\b|luu y|thanh toan|coc\b|"
        r"hop dong|hd\b|nguoi o|toi da|khach nuoc ngoai|pet\b|thu cung|"
        r"pccc|khoa van tay|gio giac|chung chu|bai xe|bai o to|cho de xe|"
        r"uu diem|tien ich|mo ta|ghi chu|chi tiet|thong tin|strong\b)"
    )
    lines = raw_text.splitlines()
    for index, line in enumerate(lines):
        if re.match(r"^\W*gần\b", line, re.IGNORECASE):
            items = []
            tail = re.sub(r"^\W*gần\b[^:：]*[:：]?", "", line, flags=re.IGNORECASE).strip()
            if tail:
                clean_tail = re.sub(r"^\W+", "", tail).strip()
                if clean_tail and not _nearby_stop_re.match(_normalize(clean_tail)):
                    items.append(tail)
            next_index = index + 1
            while next_index < len(lines):
                continuation = lines[next_index].strip()
                if not continuation:
                    next_index += 1
                    continue
                clean_cont = re.sub(r"^\W+", "", continuation).strip()
                normalized_continuation = _normalize(clean_cont)
                if (
                    not clean_cont
                    or _nearby_stop_re.match(normalized_continuation)
                    or re.search(
                        r"\b(?:thanh toan|luu y|noi that|dich vu|hop dong|dvc\b|wifi\s*\d|dien\s*\d|nuoc\s*\d)\b",
                        normalized_continuation,
                    )
                ):
                    break
                items.append(clean_cont)
                if len(items) >= 8 or sum(len(x) for x in items) >= 250:
                    break
                next_index += 1
            nearby = "; ".join(items)
            break

    if not nearby:
        for line in lines:
            clean_line = re.sub(r"^\W+", "", line).strip()
            norm_line = _normalize(clean_line)
            if re.search(
                r"\bcach\b[^\n]*\b\d+\s*(?:m|km)\b|\bngo\s+o\s*to\b|"
                r"\bvi\s+tri\s+ngay\b|\bdoi\s+dien\s+(?:dh|dai\s+hoc|hv|hoc\s+vien|truong|bv|benh\s+vien)\b",
                norm_line,
            ):
                nearby = clean_line
                break

    return {
        "listing_code": listing_code,
        "address_number": address_number,
        "alley": alley,
        "address_detail": address_detail,
        "fix_price": fix_price,
        "commission_percent": int(commission.group(1)) if commission else "",
        "lease_months": int(lease.group(1)) if lease else "",
        "room_type": room_type_value,
        "vacant_rooms": vacant_rooms,
        "available_date": _extract_available_date(raw_text),
        "elevator": (
            "Có"
            if re.search(r"thang may|cau thang\s*:\s*may", normalized)
            else ("Không" if re.search(r"thang bo|cau thang\s*:?\s*bo", normalized) else "")
        ),
        "electric_fee": electric_fee,
        "water": format_water(water_fee, normalized_water_unit),
        "water_fee": water_fee,
        "water_unit": normalized_water_unit,
        "internet_fee": internet_fee,
        "common_service": format_fee_with_unit(common_fee, normalized_common_unit),
        "common_service_fee": common_fee,
        "common_service_unit": normalized_common_unit,
        "washing_machine_fee": washing_fee,
        "washing_machine_type": "/".join(washing_types),
        "parking_fee": _amount_to_vnd(parking.group(1)) if parking else (0 if parking_free else ""),
        "motorbike_limit": re.sub(r"\s+", " ", (motorbike_limit.group(1) or motorbike_limit.group(2)).strip()) if motorbike_limit else "",
        "deposit_terms": deposit_terms,
        "max_occupants": (
            int(max_people.group(1))
            if max_people
            else ("Không giới hạn" if re.search(r"(?:không|ko) giới hạn người", normalized) else "")
        ),
        "pets": "Không" if pet_negative else ("Có" if pet_positive else ""),
        "electric_vehicles": electric_vehicle,
        "pccc": pccc,
        "nearby": nearby,
        "foreign_guests": "Không nhận" if foreign_negative else ("Có" if foreign_positive else ""),
    }


class LocalProcessor:
    def extract_room_info(self, raw_text: str) -> Dict[str, Any]:
        district = _extract_district(raw_text)
        price = _extract_price(raw_text)
        address = _extract_address(raw_text)
        listing_details = _extract_listing_details(raw_text, address)
        return {
            "is_rental_listing": True,
            "title": _extract_title(raw_text, district, price, address),
            "price": price,
            "area": _extract_area(raw_text),
            "address": address,
            "district": district,
            "city": _extract_city(raw_text),
            "amenities": _extract_amenities(raw_text),
            "deposit": listing_details.get("deposit_terms") or _extract_deposit(raw_text),
            "contact_phone": _extract_phone(raw_text),
            "extra_fees": _extract_extra_fees(raw_text),
            "accepts_electric_vehicles": _accepts_electric_vehicles(raw_text),
            "accepts_foreigners": _accepts_foreigners(raw_text),
            "listing_details": listing_details,
            "original_text": raw_text,
        }

    def generate_social_posts(
        self,
        room_data: dict,
        custom_phone: str = None,
    ) -> Tuple[str, str]:
        title = room_data.get("title") or "Phòng trọ cho thuê"
        price = room_data.get("price") or "Liên hệ"
        area = room_data.get("area") or ""
        if not has_area_value(area):
            area = ""
        district = room_data.get("district") or ""
        city = room_data.get("city") or ""
        address = room_data.get("address") or ""
        listing_details = room_data.get("listing_details") or {}
        alley = str(listing_details.get("alley") or "").strip()
        address_detail = str(listing_details.get("address_detail") or "").strip()
        if alley or address_detail:
            address_parts = []
            if alley:
                address_parts.append(
                    alley if _normalize(alley).startswith("ngo") else f"Ngõ {alley}"
                )
            if address_detail:
                address_parts.append(address_detail)
            address = ", ".join(address_parts)
        amenities = room_data.get("amenities") or []
        amenities = [
            "Full nội thất" if _normalize(item).strip() == "noi that" else item
            for item in amenities
        ]
        deposit = room_data.get("deposit") or ""
        phone = custom_phone.strip() if custom_phone else room_data.get("contact_phone", "")
        contact = phone or "Inbox để nhận thông tin liên hệ"
        location_parts = []
        normalized_location = ""
        for part in (address, district, city):
            normalized_part = _normalize(part) if part else ""
            if normalized_part and normalized_part not in normalized_location:
                location_parts.append(part)
                normalized_location = _normalize(", ".join(location_parts))
        location = ", ".join(location_parts)
        display_price = _format_caption_price(price)
        headline = title.upper()
        normalized_headline = _normalize(headline).replace("²", "2")
        normalized_area = _normalize(area).replace("²", "2")
        if area and normalized_area not in normalized_headline:
            headline += f" | {area}"
        normalized_headline = re.sub(r"[.,]", "", _normalize(headline))
        normalized_price = re.sub(r"[.,]", "", _normalize(price))
        if price != "Liên hệ" and normalized_price not in normalized_headline:
            headline += f" | CHỈ {price.replace('.', ',')}"

        fb_lines = [
            f"🏠 {headline}",
            "",
            f"📍 Địa chỉ: {location or 'Liên hệ để biết thêm'}",
        ]
        if area:
            fb_lines.append(f"📐 Diện tích: {area}")
        fb_lines.append(f"💰 Giá thuê: {display_price}")
        if amenities:
            fb_lines.extend(["", "✨ Trang bị sẵn: Full nội thất"])
        if deposit:
            fb_lines.extend(["", f"🔐 Tiền cọc: {deposit}"])
        if room_data.get("accepts_electric_vehicles"):
            fb_lines.extend(["", "🛵 Nhận xe điện"])
        if room_data.get("accepts_foreigners"):
            fb_lines.extend(["", "🌏 Nhận khách nước ngoài"])
        fb_lines.extend([
            "",
            f"📞 Liên hệ: {contact}",
            "",
            "Inbox để xem phòng và trao đổi thêm nhé",
        ])
        fb_caption = "\n".join(fb_lines)

        threads_lines = [
            f"🏠 {headline}",
            f"📍 {location or 'Inbox để biết địa chỉ'}",
        ]
        threads_lines.append(
            f"📐 {area} | 💰 {display_price}"
            if area
            else f"💰 {display_price}"
        )
        if amenities:
            threads_lines.append("✨ Full nội thất")
        threads_lines.extend([
            f"📩 {contact}",
        ])
        threads_caption = "\n".join(threads_lines)
        if len(threads_caption) > 450:
            threads_caption = threads_caption[:447].rstrip() + "..."
        return fb_caption, threads_caption
