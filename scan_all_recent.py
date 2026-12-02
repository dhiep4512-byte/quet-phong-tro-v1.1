import os
import glob
from PIL import Image

folder = r'data/zalo_images'
files = glob.glob(os.path.join(folder, '*.*'))

# Let's filter files that have similar creation/modification time OR check all files
print(f"Total files in zalo_images: {len(files)}")

# Sort all files by mtime
all_mtimes = []
for f in files:
    all_mtimes.append((os.path.getmtime(f), os.path.getsize(f), f))

all_mtimes.sort(key=lambda x: x[0], reverse=True)

# Look at the 150 most recent files (from Nov 19)
print("--- 100 most recent files ---")
for mt, sz, f in all_mtimes[:100]:
    bn = os.path.basename(f)
    print(f"{bn} | {mt:.0f} | {sz}B")
