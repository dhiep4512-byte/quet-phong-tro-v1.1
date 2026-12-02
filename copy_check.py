import shutil
import os

artifact_dir = r'C:\Users\Admin\.gemini\antigravity\brain\bf1734bf-bdb1-4b1b-8b74-834fc7b4d4d7'
src_dir = r'data/zalo_images'

imgs_to_check = [
    '2906f0d3eeca3532ba404e494bb9837befc1a651e4aa494b8e7891582e833ddc.jpg',
    'ba3edee3209b591de54741523434649ad8639eaeb97aa147b3cc7ad567d100ca.jpg',
    '747758307bde85ab4116c82cd6c007571cf5ff694bd1708b60d374fd4d0500aa.jpg',
    '47b116fe89c0b0deddfc55eaf99643f87201a69fbb993d66acb964cae8682022.jpg',
    '4d93547a52421d79f774758d7f4e235b1bfc9166ef2af477dd4f583be7237ecf.jpg',
    '0e23590c30bd6bcefab1a304de56c7deb73506387e9e6402ce9d132aabb8131f.jpg',
    'df6550fe51e480fb39d5152981b9b3fa5a23d642e6190a0db7ddda294daec41a.jpg',
    '87cdcc4977c20bb36c22dd5014db488efa8174e7510b3e0e77b5dbd9b53b1dfb.jpg',
    '7c15bd741775929cbce8f43823520c47b225586d5f55ab276244ebc4dea0cfc1.jpg'
]

for idx, name in enumerate(imgs_to_check):
    src = os.path.join(src_dir, name)
    dst = os.path.join(artifact_dir, f"check_{idx:02d}_{name}")
    shutil.copy2(src, dst)
    print(f"Copied check_{idx:02d}_{name}")
