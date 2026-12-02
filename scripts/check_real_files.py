import os
from pathlib import Path

base = Path(r'c:\Users\Admin\Documents\quét phòng trọ v1.1')
p = base / 'data' / 'zalo_images' / '4e541796c57fd8e709c9fa05b95c7ae99976903d9a47b5d90084eeb06ea534b3.jpg'
print("Exists:", p.exists())
# list files in data/zalo_images created recently
img_dir = base / 'data' / 'zalo_images'
files = list(img_dir.glob('*.jpg'))
print("Total jpg files in zalo_images:", len(files))
