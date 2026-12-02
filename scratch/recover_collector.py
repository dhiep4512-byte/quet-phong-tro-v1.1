import json

target_file = r"C:\Users\Admin\.gemini\antigravity\brain\fc1a5043-0a17-41e2-b05c-3d32ea446b58\.system_generated\logs\transcript_full.jsonl"
with open(target_file, "r", encoding="utf-8") as f:
    for idx, line in enumerate(f):
        if "zalo_collector.py" in line and "class Zalo" in line:
            obj = json.loads(line)
            tool_calls = obj.get("tool_calls", [])
            for tc in tool_calls:
                name = tc.get("name")
                content = tc.get("arguments", {}).get("Content")
                if content and "class Zalo" in content:
                    print(f"Found Content in step {idx}, tool {name}, len={len(content)}")
                    with open(r"C:\Users\Admin\Documents\quét phòng trọ v1.1\scratch\recovered_zalo_collector.py", "w", encoding="utf-8") as out:
                        out.write(content)
                    print("Saved recovered_zalo_collector.py")
                # Also check if it was in read_file output
            if obj.get("type") == "OBSERVATION" or "output" in str(obj):
                content = str(obj.get("content", ""))
                if "class Zalo" in content and "def collect" in content:
                    print(f"Found in observation content len={len(content)}")
