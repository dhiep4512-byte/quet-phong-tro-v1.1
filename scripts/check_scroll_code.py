with open(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\src\zalo_collector.py', 'r', encoding='utf-8') as f:
    text = f.read()

import re
# check all occurrences of keyboard.press or scroll
for i, line in enumerate(text.splitlines()):
    if "keyboard" in line or "scroll" in line or "wheel" in line:
        print(f"Line {i+1}: {line}")
