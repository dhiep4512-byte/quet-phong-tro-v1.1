with open(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\tests\test_zalo_images.py', 'r', encoding='utf-8') as f:
    text = f.read()

for line in text.splitlines():
    if "def test_" in line:
        print("  ", line.strip())
