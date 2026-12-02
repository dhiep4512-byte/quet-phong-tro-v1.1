with open(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\src\zalo_collector.py', 'r', encoding='utf-8') as f:
    text = f.read()

import re
lines = text.splitlines()
for i, l in enumerate(lines):
    if "Ảnh từ vùng chat có nhiều tin" in l or "ambiguous_container_messages" in l:
        print(f"Line {i+1}: {l}")
