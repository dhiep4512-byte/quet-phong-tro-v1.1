from pathlib import Path
import datetime

img_dir = Path("data/zalo_images")
f = img_dir / "83d906b8ca6391e3cf0f0c2ada55df3ccf7aa6015ff6f3079febec487f14ca7e.jpg"
stat = f.stat()
print(f"83d906b8: size={stat.st_size}, mtime={stat.st_mtime}")
dt = datetime.datetime.fromtimestamp(stat.st_mtime, tz=datetime.timezone.utc)
print("UTC time:", dt)

nearby = []
for p in img_dir.iterdir():
    if p.is_file() and abs(p.stat().st_mtime - stat.st_mtime) <= 120:
        nearby.append((p.stat().st_mtime, p.name, p.stat().st_size))

nearby.sort()
print(f"\nFiles within 120s of 83d906b8 ({len(nearby)} files):")
for mt, name, sz in nearby:
    dt_i = datetime.datetime.fromtimestamp(mt, tz=datetime.timezone.utc)
    print(f"{dt_i.strftime('%H:%M:%S.%f')} | {name} | size={sz}")
