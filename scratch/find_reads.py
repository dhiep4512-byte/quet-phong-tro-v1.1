import json, pathlib

target = r"C:\Users\Admin\.gemini\antigravity\brain\fc1a5043-0a17-41e2-b05c-3d32ea446b58\.system_generated\logs\transcript_full.jsonl"
with open(target, "r", encoding="utf-8") as f:
    for idx, line in enumerate(f):
        if "zalo_collector.py" in line:
            obj = json.loads(line)
            # check tool calls
            for tc in obj.get("tool_calls", []):
                args = tc.get("arguments", {})
                if "zalo_collector.py" in str(args.get("Path")):
                    print(f"Step {idx}: tool={tc.get('name')} args={list(args.keys())}")
                    if "StartLine" in args:
                        print(f"   read_file StartLine={args.get('StartLine')} EndLine={args.get('EndLine')}")
                    if tc.get("name") == "write_file":
                        print(f"   write_file len={len(args.get('Content', ''))}")
