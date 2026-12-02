import os
import glob
import numpy as np
from PIL import Image

def count_mint_green(img_path):
    try:
        with Image.open(img_path) as im:
            im = im.convert('RGB').resize((128, 128))
            arr = np.array(im, dtype=np.int16)
            r, g, b = arr[:,:,0], arr[:,:,1], arr[:,:,2]
            # Mint green: green is dominant, r and b are moderately high (pastel)
            mask = (g > 150) & (g > r + 8) & (g > b + 15) & (r > 120) & (b > 100)
            return float(np.mean(mask))
    except Exception:
        return 0.0

folder = r'data/zalo_images'
all_files = glob.glob(os.path.join(folder, '*.*'))

res = []
for f in all_files:
    if f.endswith('.gif'): continue
    mg = count_mint_green(f)
    if mg > 0.005:
        res.append((f, mg))

res.sort(key=lambda x: x[1], reverse=True)
print(f"Total images with mint green: {len(res)}")
for f, mg in res[:25]:
    print(f"{os.path.basename(f)} | mint={mg:.4f} | mtime={os.path.getmtime(f):.0f}")
