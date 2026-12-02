import os
from pathlib import Path
import datetime

img_dir = Path("data/zalo_images")
files = []
for p in img_dir.iterdir():
    if p.is_file():
        mt = p.stat().st_mtime
        if 1795079000 <= mt <= 1795082000:
            files.append((mt, p.name, p.stat().st_size))

files.sort()
print(f"Total files in window: {len(files)}")
for mt, name, sz in files:
    dt = datetime.datetime.fromtimestamp(mt, tz=datetime.timezone.utc)
    print(f"{dt.strftime('%H:%M:%S.%f')} | {name} | size={sz}")
