with open(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\app.py', 'r', encoding='utf-8') as f:
    lines = f.readlines()

for i in range(220, 275):
    print(f"{i+1}: {lines[i]}", end="")
