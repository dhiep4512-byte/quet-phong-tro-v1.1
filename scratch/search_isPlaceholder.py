import json, pathlib

for path in pathlib.Path(r"C:\Users\Admin\.gemini\antigravity\brain").glob("*/.system_generated/logs/transcript_full.jsonl"):
    with open(path, "r", encoding="utf-8") as f:
        for idx, line in enumerate(f):
            if "isPlaceholder" in line or "1600" in line and "1080" in line:
                print(f"Found in {path.parent.parent.name} line {idx}")
                obj = json.loads(line)
                # check if there's code or tool_calls
                for tc in obj.get("tool_calls", []):
                    args = tc.get("arguments", {})
                    if "isPlaceholder" in str(args):
                        print("  Tool call:", tc.get("name"), args.get("Path"))
                        with open(r"C:\Users\Admin\Documents\quét phòng trọ v1.1\scratch\found_isPlaceholder.json", "w", encoding="utf-8") as out:
                            json.dump(tc, out, indent=2)
                        print("  Dumped to found_isPlaceholder.json")
