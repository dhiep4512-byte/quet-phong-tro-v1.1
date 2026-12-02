import os, time
from pathlib import Path

img_dir = Path(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\data\zalo_images')
files = list(img_dir.glob('*.jpg'))
found = []
for f in files:
    mtime = f.stat().st_mtime
    t_str = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(mtime))
    if "15:51:" in t_str or "15:52:" in t_str:
        found.append((t_str, f.name, f.stat().st_size))

found.sort()
print(f"Files downloaded between 15:51 and 15:53: {len(found)}")
for t_str, name, sz in found:
    print(f"  {t_str} | {name} | {sz} bytes")
