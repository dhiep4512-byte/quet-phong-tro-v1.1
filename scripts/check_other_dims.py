import os
from PIL import Image

for fname in [
    'b2650b715952722545f0d0e16122f4be692db3fc44005b46fb863655e4473c5e.jpg',
    'e5e1381a9a871bb8f23dab752921884941ca1b2bce65c6215aa508fe135216fc.jpg',
    '76cdccc71c9faf27c3577c423c4a88654884f556ae231b65197599eeacd73004.jpg',
]:
    p = os.path.join(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\data\zalo_images', fname)
    if os.path.exists(p):
        im = Image.open(p)
        print(fname[:20], im.size, im.format)
    else:
        print(fname[:20], "Not found")
