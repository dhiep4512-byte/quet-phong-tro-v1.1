import shutil
import os

artifact_dir = r'C:\Users\Admin\.gemini\antigravity\brain\bf1734bf-bdb1-4b1b-8b74-834fc7b4d4d7'
src_dir = r'data/zalo_images'

imgs = [
    'e8216d19ae10b5ec95b7f2012a4128788c3c5dfd8c1c42d73a00a42223bad07a.jpg',
    '247886839fd434f8ca27a9cc96b4d8d9d266b11fc2a41081da909ff9b8065cc7.jpg',
    '33c1b5a4b35e946c3d2840dd4827829c5eca45187d45120e609a1f19a8e405ca.jpg'
]

for idx, fn in enumerate(imgs):
    src = os.path.join(src_dir, fn)
    dst = os.path.join(artifact_dir, f"check_91011_{idx}_{fn}")
    shutil.copy2(src, dst)
    print(f"Copied check_91011_{idx}_{fn}")
