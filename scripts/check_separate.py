with open(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\src\zalo_collector.py', 'r', encoding='utf-8') as f:
    text = f.read()

for i, line in enumerate(text.splitlines()):
    if "_separate_ambiguous_listing_images" in line:
        print(f"Line {i+1}: {line}")
