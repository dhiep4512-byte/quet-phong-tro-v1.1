import shutil
from pathlib import Path

art_dir = Path(r"C:\Users\Admin\.gemini\antigravity\brain\bf1734bf-bdb1-4b1b-8b74-834fc7b4d4d7")
img_dir = Path("data/zalo_images")

for name in [
    "8def808f87cfcdbf11f9f5afa41e388f7bfea568f766620716c60aa0aeade062.jpg",
    "83d906b8ca6391e3cf0f0c2ada55df3ccf7aa6015ff6f3079febec487f14ca7e.jpg"
]:
    src = img_dir / name
    if src.exists():
        dst = art_dir / f"check_{name}"
        shutil.copy2(src, dst)
        print(f"Copied {name} -> {dst}")
    else:
        print(f"Not found: {name}")
