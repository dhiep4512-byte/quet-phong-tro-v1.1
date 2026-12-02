import json

target = r"C:\Users\Admin\.gemini\antigravity\brain\fc1a5043-0a17-41e2-b05c-3d32ea446b58\.system_generated\logs\transcript_full.jsonl"
with open(target, "r", encoding="utf-8") as f:
    for idx, line in enumerate(f):
        if idx in [578, 582, 586, 598, 600]:
            obj = json.loads(line)
            print(f"Step {idx}:")
            for tc in obj.get("tool_calls", []):
                args = tc.get("arguments", {})
                print("  Tool:", tc.get("name"))
                print("  Path:", args.get("Path"))
                print("  Target:", repr(args.get("Target")))
                print("  Replacement:", repr(args.get("Replacement")[:100] if args.get("Replacement") else ""))
