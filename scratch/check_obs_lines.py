import json

target = r"C:\Users\Admin\.gemini\antigravity\brain\fc1a5043-0a17-41e2-b05c-3d32ea446b58\.system_generated\logs\transcript_full.jsonl"
with open(target, "r", encoding="utf-8") as f:
    for idx, line in enumerate(f):
        if idx in [3, 7, 25, 27, 29, 46]:
            obj = json.loads(line)
            content = obj.get("content", "")
            first_line = content.splitlines()[0] if content else ""
            print(f"Line {idx}: first_line={first_line[:80]}, len={len(content)}")
