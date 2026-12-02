with open(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\tests\test_zalo_images.py', 'r', encoding='utf-8') as f:
    text = f.read()

import re
pattern = r"def test_attaches_following_photo_messages_to_room_details[\s\S]*?def test_"
m = re.search(pattern, text)
if m:
    print(m.group(0)[:1500])
