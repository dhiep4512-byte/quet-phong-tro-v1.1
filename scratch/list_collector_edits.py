import json

target = r"C:\Users\Admin\.gemini\antigravity\brain\fc1a5043-0a17-41e2-b05c-3d32ea446b58\.system_generated\logs\transcript_full.jsonl"
edits = []
with open(target, "r", encoding="utf-8") as f:
    for idx, line in enumerate(f):
        if "zalo_collector.py" in line:
            obj = json.loads(line)
            for tc in obj.get("tool_calls", []):
                args = tc.get("args") or tc.get("arguments") or {}
                p = args.get("Path", "")
                if "zalo_collector.py" in p:
                    print(f"Step {idx}: tool={tc.get('name')}")
                    if tc.get("name") == "edit_file":
                        edits.append((idx, args.get("Target"), args.get("Replacement")))
                    elif tc.get("name") == "write_file":
                        print("  write_file content len:", len(args.get("Content", "")))

print(f"Total edits to zalo_collector: {len(edits)}")
for idx, target_str, repl_str in edits:
    print(f"Edit {idx}: Target len={len(target_str)}, Repl len={len(repl_str)}")
