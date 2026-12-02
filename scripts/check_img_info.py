import sqlite3, json, os
from PIL import Image

p = r'c:\Users\Admin\Documents\quét phòng trọ v1.1\data\zalo_images\4e541796c57fd8e709c9fa05b95c7ae99976903d9a47b5d90084eeb06ea534b3.jpg'
if os.path.exists(p):
    im = Image.open(p)
    print("Dimensions:", im.size, im.format)
else:
    print("Not found")
