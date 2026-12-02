import os
import glob
import numpy as np
from PIL import Image

ref1_path = r'data/zalo_images/d697f8f5124da171ce37614eaaee8eaa018e8b923f1df84d1dd071c5958f954c.jpg'
ref2_path = r'data/zalo_images/a7d1e6419c6bb0ea13527b1087c373b0e14ab24bb8e20f7997cae6f22b368d31.jpg'

def get_color_hist(img_path):
    try:
        with Image.open(img_path) as im:
            im = im.convert('RGB').resize((100, 100))
            arr = np.array(im)
            # 8x8x8 3D histogram
            hist, _ = np.histogramdd(arr.reshape(-1, 3), bins=(8, 8, 8), range=[(0, 256), (0, 256), (0, 256)])
            hist = hist / (hist.sum() + 1e-7)
            return hist
    except Exception:
        return None

# Also check for specific light green pixel ratio
# Light green wall in ref2: R in [160, 215], G in [195, 235], B in [140, 195], and G > R + 10, G > B + 20
def count_mint_green(img_path):
    try:
        with Image.open(img_path) as im:
            im = im.convert('RGB').resize((128, 128))
            arr = np.array(im, dtype=np.int16)
            r, g, b = arr[:,:,0], arr[:,:,1], arr[:,:,2]
            mask = (g > 150) & (g > r + 10) & (g > b + 20) & (r > 120) & (b > 100)
            return np.mean(mask)
    except Exception:
        return 0.0

# Also check dark blue (sofa & ladder)
# R < 60, G < 80, B > 90, B > R + 40, B > G + 20
def count_dark_blue(img_path):
    try:
        with Image.open(img_path) as im:
            im = im.convert('RGB').resize((128, 128))
            arr = np.array(im, dtype=np.int16)
            r, g, b = arr[:,:,0], arr[:,:,1], arr[:,:,2]
            mask = (b > 80) & (b > r + 30) & (b > g + 15) & (r < 90)
            return np.mean(mask)
    except Exception:
        return 0.0

print("Ref1 dark blue ratio:", count_dark_blue(ref1_path))
print("Ref2 mint green ratio:", count_mint_green(ref2_path))

folder = r'data/zalo_images'
all_files = glob.glob(os.path.join(folder, '*.*'))

matches = []
for f in all_files:
    if f.endswith('.gif'): continue
    mg = count_mint_green(f)
    db = count_dark_blue(f)
    if mg > 0.015 or db > 0.015:
        matches.append((f, mg, db))

matches.sort(key=lambda x: max(x[1], x[2]), reverse=True)
print(f"Total matching images by color: {len(matches)}")
for f, mg, db in matches[:30]:
    print(f"{os.path.basename(f)} | mint={mg:.3f} | blue={db:.3f} | mtime={os.path.getmtime(f):.0f}")
