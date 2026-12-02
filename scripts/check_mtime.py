import os, time
from pathlib import Path

img_dir = Path(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\data\zalo_images')
files = list(img_dir.glob('*.jpg'))
# Check mtime of files
recent_files = []
for f in files:
    mtime = f.stat().st_mtime
    # 15:50 to 15:55 local time (around 1731833400 timestamp)
    recent_files.append((mtime, f.name, f.stat().st_size))

recent_files.sort(reverse=True)
print(f"Total files: {len(recent_files)}")
print("Top 20 most recently created/modified image files:")
for mtime, name, sz in recent_files[:20]:
    t_str = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(mtime))
    print(f"  {t_str} | {name} | {sz} bytes")
