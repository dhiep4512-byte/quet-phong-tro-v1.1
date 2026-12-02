import unittest
# Let's check test_zalo_collector.py
with open(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\tests\test_zalo_collector.py', 'r', encoding='utf-8') as f:
    text = f.read()

print("File size:", len(text))
for line in text.splitlines():
    if "def test_" in line:
        print("  ", line.strip())
