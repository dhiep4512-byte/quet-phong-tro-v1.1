import shutil
from pathlib import Path

art_dir = Path(r"C:\Users\Admin\.gemini\antigravity\brain\bf1734bf-bdb1-4b1b-8b74-834fc7b4d4d7")
img_dir = Path("data/zalo_images")

for name in [
    "6b5447c51a02dddcf8680c582c1f595334140ad847391a9ff409cddc1160554d.jpg",
    "3d8e2f13063e2babe96318f5260af59bd0a7524253cacbf03d42d56368a64811.jpg",
    "98e7ed04d1023de952dcf6ac2e23da6ec3603d7b258772f78638800df1bbf427.jpg"
]:
    src = img_dir / name
    if src.exists():
        dst = art_dir / f"r660_{name}"
        shutil.copy2(src, dst)
        print(f"Copied {name}")
