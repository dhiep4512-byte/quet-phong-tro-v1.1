with open(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\tests\test_zalo_images.py', 'r', encoding='utf-8') as f:
    lines = f.readlines()

for i in range(315, 345):
    print(f"{i+1}: {lines[i]}", end="")
