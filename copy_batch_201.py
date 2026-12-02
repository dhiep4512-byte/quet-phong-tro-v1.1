import shutil
from pathlib import Path

art_dir = Path(r"C:\Users\Admin\.gemini\antigravity\brain\bf1734bf-bdb1-4b1b-8b74-834fc7b4d4d7")
img_dir = Path("data/zalo_images")

batch_201 = [
    "e97086a7d107a2697a046f8e4848bd1a0a10394f109a325c7d490b622910fb27.jpg",
    "15761c3e249c316e164f9fe4892f83b2914cb5ef5da2204fb29db2dae0a0b8a9.jpg",
    "1fac07201c8d267c309d184227913f633b63ec58d5513962bd4abef2fc5cfc1a.jpg",
    "58619360fdc72aa3c009c703105f0387cfb73785aba3fdeccdea3146ab88eac2.jpg",
    "83d906b8ca6391e3cf0f0c2ada55df3ccf7aa6015ff6f3079febec487f14ca7e.jpg",
    "35df1365d3068ace0ed94990da5e40a90ad48c79036c8703cbb38f79ac89d169.jpg",
    "99a8c4cb2ce06702d4efcdf83bb7bfbbd77946cb1e6a00ffecc6a2b96eeb6998.jpg",
    "4a300ee87f5d891de53f56deb347e6102baf160bf3c94030210b77035ec7541a.jpg",
    "c9db62ec5758fd2df2da067d35b073bf9d0fba4d91cc0885a0772301de9f275c.jpg",
    "f2ecb203d99f9e4dcee16c23e5dfa2b3923b1dcceb7f4e22b7875393ef98a05a.jpg",
    "1d2d1b4124febde668fa6b835a0d6e5b0870ddc01ed0390cf36884af217d505a.jpg",
    "36ac24f73b9bea770b0e1528d7b95df41f703163e8832cfb6f8dc76adfb11476.jpg"
]

for name in batch_201:
    src = img_dir / name
    if src.exists():
        dst = art_dir / f"batch201_{name}"
        shutil.copy2(src, dst)
        print(f"Copied {name}")
    else:
        print(f"Not found: {name}")
