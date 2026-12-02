import os
from pathlib import Path
import datetime

img_dir = Path("data/zalo_images")
files = []
for p in img_dir.iterdir():
    if p.is_file():
        mt = p.stat().st_mtime
        dt = datetime.datetime.fromtimestamp(mt, tz=datetime.timezone.utc)
        if dt.hour == 8 and 0 <= dt.minute <= 20:
            files.append((mt, p.name, p.stat().st_size))

files.sort()
print(f"Files around 08:00 - 08:20 UTC ({len(files)} files):")
for mt, name, sz in files:
    dt = datetime.datetime.fromtimestamp(mt, tz=datetime.timezone.utc)
    print(f"{dt.strftime('%H:%M:%S.%f')} | {name} | size={sz}")
