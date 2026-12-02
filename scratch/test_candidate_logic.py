import sqlite3
import re
import sys
sys.path.insert(0, r'C:\Users\Admin\Documents\quét phòng trọ v1.1')
from src.zalo_collector import _normalize_message_text, _is_image_attachment_metadata
from src.local_processor import is_ignorable_message

db = sqlite3.connect(r'C:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db')
db.row_factory = sqlite3.Row

def is_valid_listing_text(text: str) -> bool:
    if len(text) < 15 or is_ignorable_message(text) or _is_image_attachment_metadata(text):
        return False
    norm = _normalize_message_text(text)
    has_price = bool(re.search(r"\b(?:\d+(?:[.,]\d+)?\s*(?:triệu|trieu|tr|k)|giá\s*[:\-]?\s*\d)\b", norm))
    has_addr = bool(re.search(r"\b(?:địa chỉ|dia chi|ngõ|ngo|ngách|ngach|phố|pho|đường|duong|quận|quan|huyện|huyen|số\s*\d|hẻm|hem|tòa|toa)\b", norm))
    has_room = bool(re.search(r"\b(?:phòng trọ|phong tro|phòng|phong|studio|1n1k|2n1k|1pn|2pn|gác xép|gac xep|ccmn|căn hộ|can ho|duplex|p\d+)\b", norm))
    has_code = bool(re.search(r"\b(?:mã\s*[:\-]?\s*[a-z0-9]+|hh\s*[:\-]?\s*\d+|🌹)\b", norm))

    return ((has_price and (has_addr or has_room)) or 
            (has_addr and (has_room or has_code)) or 
            (has_code and (has_price or has_room)))

# Test against all raw messages
rms = db.execute("SELECT id, raw_text, is_ignorable FROM raw_messages").fetchall()
passed = 0
filtered = 0
for r in rms:
    t = r['raw_text'] or ''
    valid = is_valid_listing_text(t)
    if valid:
        passed += 1
    else:
        filtered += 1

print(f"Total raw messages: {len(rms)}")
print(f"Passed as valid listing text: {passed}")
print(f"Filtered out (not listing): {filtered}")

# Test specifically for raw_message 756
rm756 = db.execute("SELECT raw_text FROM raw_messages WHERE id = 756").fetchone()
print(f"\nRM 756 is_valid_listing_text: {is_valid_listing_text(rm756['raw_text'])}")

# Check some legitimate rooms
sample_good = db.execute("SELECT id, raw_text FROM raw_messages WHERE id IN (750, 751, 752, 753, 755, 757, 758, 774)").fetchall()
print("\nChecking legitimate rooms:")
for sg in sample_good:
    v = is_valid_listing_text(sg['raw_text'])
    print(f"  RM {sg['id']}: valid={v}")

db.close()
