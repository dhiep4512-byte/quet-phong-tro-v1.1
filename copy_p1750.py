import shutil
import os

artifact_dir = r'C:\Users\Admin\.gemini\antigravity\brain\bf1734bf-bdb1-4b1b-8b74-834fc7b4d4d7'
src_dir = r'data/zalo_images'

imgs_to_copy = [
    ('p1750_0', '5aafdaad9025bd75b68849e5842e71a7885e9c6632cbb254fa68adfa8cf88c26.jpg'),
    ('p1750_1', '2c2c9ce515d4faef27682628d3b17cd4c309657d424c8988c0cb53f7f6947b41.jpg'),
    ('p1750_2', '05bd462584938d934d6cb0cd8f06a75be028fa51d4996f643b8292bbd5687f1f.jpg'),
    ('p1750_3', '7ffd8f6a97eb2499121ba8ff5aaff2886ba61f873ea086355bd7832fcbd8edab.jpg'),
    ('p1748_0', '9cb73ef9f76c4e7fddea52b15457803a3a01133ce9f2997ac02dea53602395b6.jpg'),
    ('p1746_0', '9b6f9a9f5bac3b8c8f4f2a9adeb5df8ef26950d47a144ff6c4d54d8f76968917.jpg'),
    ('p1746_1', '1d2d1b4124febde668fa6b835a0d6e5b0870ddc01ed0390cf36884af217d505a.jpg'),
    ('p1746_2', '36ac24f73b9bea770b0e1528d7b95df41f703163e8832cfb6f8dc76adfb11476.jpg'),
    ('p1756_0', '36af7ff62b73fe863f7a5a17f4bf3c3383b2817b1cc0c02df6cfaacf9fa569ab.jpg'),
    ('p1761_0', '8cc0c813adb66ce6c5dac0b54d942f8992f16b7cc692f567126ab5a45ffbf74d.jpg'),
    ('p1764_0', '451aebe8bf0447657e992147310d00a0154e8264d970e13db50515d916b5ebed.jpg')
]

for tag, fn in imgs_to_copy:
    src = os.path.join(src_dir, fn)
    dst = os.path.join(artifact_dir, f"{tag}_{fn}")
    if os.path.exists(src):
        shutil.copy2(src, dst)
        print(f"Copied {tag}_{fn}")
    else:
        print(f"NOT FOUND: {src}")
