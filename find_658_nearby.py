import os
from pathlib import Path

img_dir = Path("data/zalo_images")
f1 = img_dir / "d697f8f5124da171ce37614eaaee8eaa018e8b923f1df84d1dd071c5958f954c.jpg"
f2 = img_dir / "a7d1e6419c6bb0ea13527b1087c373b0e14ab24bb8e20f7997cae6f22b368d31.jpg"
fgif = img_dir / "6789f9f4b94be98db739b774b8e0ae2c01bca7dc83e2ecfd71c348f85c6bc845.gif"

for f in (f1, f2, fgif):
    if f.exists():
        stat = f.stat()
        print(f"{f.name}: size={stat.st_size}, mtime={stat.st_mtime}, ctime={stat.st_ctime}")

# List all files with mtime within 60 seconds of f1
t1 = f1.stat().st_mtime
nearby = []
for p in img_dir.iterdir():
    if p.is_file() and abs(p.stat().st_mtime - t1) <= 120:
        nearby.append((p.stat().st_mtime, p.name, p.stat().st_size))

nearby.sort()
print(f"\nFiles within 120s of f1 ({len(nearby)} files):")
for mt, name, sz in nearby:
    print(f"  mtime={mt}: {name} (size={sz})")
