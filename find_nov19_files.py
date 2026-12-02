import os
import glob
import datetime

folder = r'data/zalo_images'
files = glob.glob(os.path.join(folder, '*.*'))

# 1795046400 is approx 2026-11-19 00:00:00 UTC
# Let's check exact mtimes
nov19_files = []
for f in files:
    mt = os.path.getmtime(f)
    dt = datetime.datetime.fromtimestamp(mt)
    if dt.year == 2026 and dt.month == 11 and dt.day == 19:
        nov19_files.append((mt, dt, os.path.getsize(f), f))

nov19_files.sort(key=lambda x: x[0])
print(f"Total files on Nov 19: {len(nov19_files)}")
for mt, dt, sz, f in nov19_files:
    print(f"{dt.strftime('%H:%M:%S')} | {sz}B | {os.path.basename(f)}")
