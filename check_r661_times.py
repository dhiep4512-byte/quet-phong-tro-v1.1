import os
from pathlib import Path
import datetime

img_dir = Path("data/zalo_images")
r661_hashes = [
    "4ae41782",
    "20e7c4c8",
    "084b0ef5",
    "e55e3c70",
    "1d7c2960",
    "aecffb56"
]

for p in img_dir.iterdir():
    for h in r661_hashes:
        if p.name.startswith(h):
            dt = datetime.datetime.fromtimestamp(p.stat().st_mtime, tz=datetime.timezone.utc)
            print(f"{p.name[:16]}: {dt.strftime('%H:%M:%S.%f')} | size={p.stat().st_size}")
