with open(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\src\zalo_collector.py', 'r', encoding='utf-8') as f:
    lines = f.readlines()

for i, l in enumerate(lines):
    if "message_locator = page.locator" in l:
        print(f"Line {i+1}: {l}")
        for j in range(i, i+6):
            print(f"  {j+1}: {lines[j]}", end="")
