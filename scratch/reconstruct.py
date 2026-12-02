import json, re

target = r"C:\Users\Admin\.gemini\antigravity\brain\fc1a5043-0a17-41e2-b05c-3d32ea446b58\.system_generated\logs\transcript_full.jsonl"

file_lines = {}

def process_chunk(content):
    lines = content.splitlines()
    for l in lines:
        m = re.match(r"^(\d+):\s?(.*)$", l)
        if m:
            lineno = int(m.group(1))
            code = m.group(2)
            file_lines[lineno] = code

with open(target, "r", encoding="utf-8") as f:
    for idx, line in enumerate(f):
        if idx in [7, 25, 27, 29]:
            obj = json.loads(line)
            content = obj.get("content", "")
            process_chunk(content)

print(f"Collected {len(file_lines)} lines out of 1655")
min_line = min(file_lines.keys())
max_line = max(file_lines.keys())
print(f"Range: {min_line} to {max_line}")

# Check missing
missing = [i for i in range(1, max_line + 1) if i not in file_lines]
print(f"Missing lines: {len(missing)} -> {missing[:10]}")

if len(missing) == 0:
    sorted_lines = [file_lines[i] for i in range(1, max_line + 1)]
    reconstructed = "\n".join(sorted_lines) + "\n"
    with open(r"C:\Users\Admin\Documents\quét phòng trọ v1.1\scratch\reconstructed_zalo_collector.py", "w", encoding="utf-8") as out:
        out.write(reconstructed)
    print("Successfully wrote scratch/reconstructed_zalo_collector.py!")
