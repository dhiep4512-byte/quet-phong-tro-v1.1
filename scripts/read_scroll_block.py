with open(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\src\zalo_collector.py', 'r', encoding='utf-8') as f:
    lines = f.readlines()

for i in range(1030, 1075):
    print(f"{i+1}: {lines[i]}", end="")
