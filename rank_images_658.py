import os
from pathlib import Path
from PIL import Image
import numpy as np

img_dir = Path("data/zalo_images")

ref1_path = img_dir / "d697f8f5124da171ce37614eaaee8eaa018e8b923f1df84d1dd071c5958f954c.jpg"
ref2_path = img_dir / "a7d1e6419c6bb0ea13527b1087c373b0e14ab24bb8e20f7997cae6f22b368d31.jpg"

def get_hsv_hist(img_path):
    try:
        with Image.open(img_path) as im:
            im = im.convert("HSV").resize((64, 64))
            arr = np.array(im)
            h = arr[:, :, 0]
            s = arr[:, :, 1]
            v = arr[:, :, 2]
            # 8 bins for H, 4 for S, 4 for V -> 128 bins
            hist, _ = np.histogramdd((h.flatten(), s.flatten(), v.flatten()), bins=(8, 4, 4), range=((0, 256), (0, 256), (0, 256)))
            hist = hist / (hist.sum() + 1e-7)
            return hist.flatten()
    except Exception:
        return None

def cosine_sim(a, b):
    return np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-7)

hist_ref1 = get_hsv_hist(ref1_path)
hist_ref2 = get_hsv_hist(ref2_path)

results = []
all_files = list(img_dir.glob("*.jpg")) + list(img_dir.glob("*.png"))
print(f"Analyzing {len(all_files)} images...")

for p in all_files:
    if p.name in [ref1_path.name, ref2_path.name]:
        continue
    h = get_hsv_hist(p)
    if h is None:
        continue
    sim1 = cosine_sim(hist_ref1, h)
    sim2 = cosine_sim(hist_ref2, h)
    score = max(sim1, sim2)
    results.append((score, sim1, sim2, p.name))

results.sort(key=lambda x: x[0], reverse=True)

print("\nTop 30 most similar images:")
for score, s1, s2, name in results[:30]:
    print(f"score={score:.4f} (s1={s1:.4f}, s2={s2:.4f}): {name}")
