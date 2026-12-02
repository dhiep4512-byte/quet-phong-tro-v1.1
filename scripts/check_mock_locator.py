with open(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\tests\test_collector_retry.py', 'r', encoding='utf-8') as f:
    text = f.read()

for i, line in enumerate(text.splitlines()):
    if "message-view" in line:
        print(f"Line {i+1}: {line}")
