import shutil
from pathlib import Path

art_dir = Path(r"C:\Users\Admin\.gemini\antigravity\brain\bf1734bf-bdb1-4b1b-8b74-834fc7b4d4d7")

for p in art_dir.glob("batch201_*.jpg"):
    print(p.name)
