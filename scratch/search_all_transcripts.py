import json, pathlib

for path in pathlib.Path(r"C:\Users\Admin\.gemini\antigravity\brain").glob("*/.system_generated/logs/transcript_full.jsonl"):
    with open(path, "r", encoding="utf-8") as f:
        for line_no, line in enumerate(f):
            if "class Zalo" in line or "class ZaloCollector" in line:
                print(f"Found in {path.parent.parent.name} line {line_no}")
                obj = json.loads(line)
                # print keys
                print("Keys:", obj.keys())
                text = line
                # let's see how much text
                print("Line length:", len(line))
