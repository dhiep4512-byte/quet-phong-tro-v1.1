with open(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\app.py', 'r', encoding='utf-8') as f:
    lines = f.readlines()

for i, l in enumerate(lines):
    if "Đặt lại mốc quét" in l or "Quét lại cả tin cũ" in l:
        for j in range(max(0, i-10), min(len(lines), i+25)):
            print(f"{j+1}: {lines[j]}", end="")
        break
