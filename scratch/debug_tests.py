import sys
sys.path.insert(0, r"c:\Users\Admin\Documents\quét phòng trọ v1.1")
from src.zalo_collector import _normalize_message_text, _is_image_attachment_metadata, is_ignorable_message, parse_zalo_message_time
from src.database import VIETNAM_TIMEZONE
import re
from datetime import datetime, timedelta

# ===== Test 1: FakeBubble text candidate check =====
text = "Tin cho thuê phòng có nội dung đủ dài để quét"
is_text_candidate = (
    len(text) >= 15
    and not is_ignorable_message(text)
    and not _is_image_attachment_metadata(text)
)
print(f"=== is_text_candidate initial: {is_text_candidate} ===")
norm = _normalize_message_text(text)
print(f"norm: {norm!r}")
has_price = bool(re.search(r"\b(?:\d+(?:[.,]\d+)?\s*(?:triệu|trieu|tr|k)|giá\s*[:\-]?\s*\d)\b", norm))
has_addr  = bool(re.search(r"\b(?:địa chỉ|dia chi|ngõ|ngo|ngách|ngach|phố|pho|đường|duong|quận|quan|huyện|huyen|số\s*\d|hẻm|hem|tòa|toa)\b", norm))
has_room  = bool(re.search(r"\b(?:phòng trọ|phong tro|phòng|phong|studio|1n1k|2n1k|1pn|2pn|gác xép|gac xep|ccmn|căn hộ|can ho|duplex|p\d+|cho thuê|cho thue)\b", norm))
has_code  = bool(re.search(r"\b(?:mã\s*[:\-]?\s*[a-z0-9]+|hh\s*[:\-]?\s*\d+|🌹)\b", norm))
tin_check = "tin cho thuê phòng" in norm
print(f"has_price={has_price}, has_addr={has_addr}, has_room={has_room}, has_code={has_code}")
print(f"tin_check={tin_check}")
passes = (
    (has_price and has_addr)
    or (has_addr and (has_room or has_code))
    or (has_code and (has_price or has_room))
    or (has_room and ("thuê" in norm or "thue" in norm))
    or tin_check
)
print(f"final passes={passes} => would is_text_candidate be reset to False: {not passes}")
print()

# ===== Test 2: since_timestamp filter =====
print("=== since_timestamp filter test ===")
old_text = "a\nNguyễn Văn A\n09:15 18/11/2026\nPhòng trọ cũ giá 3 triệu/tháng tại Cầu Giấy"
new_text = "a\nNguyễn Văn B\n10:15 18/11/2026\nPhòng trọ mới giá 4 triệu/tháng tại Đống Đa"
since_time = datetime(2026, 11, 18, 10, 0, tzinfo=VIETNAM_TIMEZONE)

for label, t in [("OLD", old_text), ("NEW", new_text)]:
    msg_time = parse_zalo_message_time(t)
    print(f"[{label}] msg_time: {msg_time}")
    if msg_time and msg_time.tzinfo is None:
        from src.database import VIETNAM_TIMEZONE as VTZ
        msg_time = msg_time.replace(tzinfo=VTZ)
        print(f"[{label}] msg_time after tz: {msg_time}")
    is_older = (
        msg_time is not None
        and msg_time < since_time - timedelta(minutes=1)
    )
    print(f"[{label}] is_older_than_last_scan: {is_older}")
print()

# Check initial has_newer_message logic
print("=== has_newer_message check ===")
bubbles_text = [old_text, new_text]
for b_txt in reversed(bubbles_text[-6:]):
    b_time = parse_zalo_message_time(b_txt)
    print(f"b_txt snippet: {b_txt[:40]!r} => b_time: {b_time}")
    if b_time is not None:
        if b_time >= since_time - timedelta(minutes=1):
            print(f"  => has_newer_message = True, BREAK")
            break
        else:
            print(f"  => too old")
    else:
        print(f"  => no time found")
