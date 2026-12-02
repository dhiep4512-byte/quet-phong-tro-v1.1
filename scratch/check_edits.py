import json

target = r"C:\Users\Admin\.gemini\antigravity\brain\fc1a5043-0a17-41e2-b05c-3d32ea446b58\.system_generated\logs\transcript_full.jsonl"
with open(target, "r", encoding="utf-8") as f:
    for idx, line in enumerate(f):
        if idx in [60, 62, 64, 68, 152, 158, 162, 415, 425, 578, 582, 586, 795]:
            obj = json.loads(line)
            tcs = obj.get("tool_calls", [])
            for tc in tcs:
                args = tc.get("arguments", {})
                p = args.get("Path", "")
                if "zalo_collector" in str(p):
                    print(f"Step {idx}: Target={repr(args.get('Target'))} -> Replacement={repr(args.get('Replacement'))}")
