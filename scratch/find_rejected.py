import glob
import re

for pattern in [r'C:\Users\Admin\Documents\quét phòng trọ v1.1\*.py', r'C:\Users\Admin\Documents\quét phòng trọ v1.1\src\*.py']:
    for f in glob.glob(pattern):
        with open(f, 'r', encoding='utf-8') as fp:
            for lno, line in enumerate(fp, 1):
                if 'rejected' in line:
                    print(f"{f}:{lno}: {line.strip()}")
