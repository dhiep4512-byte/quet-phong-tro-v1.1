import sys
sys.path.insert(0, r'c:\Users\Admin\Documents\quét phòng trọ v1.1')
from src.zalo_collector import _attach_following_images

# Suppose group_messages had:
# 1. Image message with 8 images and text '00:26\n/-strong...' (is_text_candidate = False)
# 2. Text message 466 (is_text_candidate = True)
# 3. Text message 467 (is_text_candidate = True)

msg_img = {
    "group_name": "NGUỒN PHÒNG NV HOME",
    "raw_text": "00:26\n/-strong\n/-heart\n:>\n:o\n:-((\n:-h",
    "images": [{"path": "1.jpg"}, {"path": "2.jpg"}],
    "image_errors": [],
    "_is_text_candidate": False
}
msg_466 = {
    "group_name": "NGUỒN PHÒNG NV HOME",
    "raw_text": "Text 466 Tổ 13 Yên Nghĩa",
    "images": [],
    "image_errors": [],
    "_is_text_candidate": True
}
msg_467 = {
    "group_name": "NGUỒN PHÒNG NV HOME",
    "raw_text": "Text 467 U01-L42 Đô Nghĩa",
    "images": [],
    "image_errors": [],
    "_is_text_candidate": True
}

# Case 1: Image bubble came FIRST, before text 466 and 467
p1, u1 = _attach_following_images([msg_img, msg_466, msg_467])
print("Case 1 (Image first):")
print("  Paired 466 imgs:", len(p1[0]['images']), "Paired 467 imgs:", len(p1[1]['images']))
print("  Unmatched count:", len(u1))

# Case 2: Text 466, then Text 467, then Image
p2, u2 = _attach_following_images([msg_466, msg_467, msg_img])
print("\nCase 2 (Image last):")
print("  Paired 466 imgs:", len(p2[0]['images']), "Paired 467 imgs:", len(p2[1]['images']))
print("  Unmatched count:", len(u2))
