import json, pathlib

for path in pathlib.Path(r"C:\Users\Admin\.gemini\antigravity\brain").glob("*/.system_generated/logs/transcript_full.jsonl"):
    with open(path, "r", encoding="utf-8") as f:
        for idx, line in enumerate(f):
            if "Showing lines" in line and ("zalo_collector" in line or "1655" in line):
                print(f"{path.parent.parent.name} line {idx} len={len(line)}")
