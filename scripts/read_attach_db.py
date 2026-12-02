with open(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\src\database.py', 'r', encoding='utf-8') as f:
    lines = f.readlines()

for i, l in enumerate(lines):
    if "def attach_images_to_room_for_message" in l:
        for j in range(i, min(len(lines), i+50)):
            print(f"{j+1}: {lines[j]}", end="")
        break
