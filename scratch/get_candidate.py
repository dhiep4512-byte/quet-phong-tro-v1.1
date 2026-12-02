import json, pathlib

for path in pathlib.Path(r"C:\Users\Admin\.gemini\antigravity\brain").glob("*/.system_generated/logs/transcript_full.jsonl"):
    with open(path, "r", encoding="utf-8") as f:
        for line_no, line in enumerate(f):
            if "class Zalo" in line and len(line) > 30000:
                print(f"Candidate: {path} line {line_no} len={len(line)}")
                obj = json.loads(line)
                content = obj.get("content", "")
                if "class Zalo" in content:
                    print("Found in content!")
                    with open(r"C:\Users\Admin\Documents\quét phòng trọ v1.1\scratch\cand_collector.py", "w", encoding="utf-8") as out:
                        out.write(content)
                    print("Wrote cand_collector.py")
