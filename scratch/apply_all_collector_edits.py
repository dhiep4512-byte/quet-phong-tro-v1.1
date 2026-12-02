import json

# Start with reconstructed_zalo_collector.py
with open(r"C:\Users\Admin\Documents\quét phòng trọ v1.1\scratch\reconstructed_zalo_collector.py", "r", encoding="utf-8") as f:
    code = f.read()

target = r"C:\Users\Admin\.gemini\antigravity\brain\fc1a5043-0a17-41e2-b05c-3d32ea446b58\.system_generated\logs\transcript_full.jsonl"
edits = []
with open(target, "r", encoding="utf-8") as f:
    for idx, line in enumerate(f):
        if "zalo_collector.py" in line:
            obj = json.loads(line)
            for tc in obj.get("tool_calls", []):
                args = tc.get("args") or tc.get("arguments") or {}
                p = args.get("Path", "")
                if "zalo_collector.py" in p and tc.get("name") == "edit_file":
                    edits.append((idx, args.get("Target"), args.get("Replacement")))

print(f"Applying {len(edits)} edits sequentially...")
success_count = 0
for idx, target_str, repl_str in edits:
    if target_str in code:
        count = code.count(target_str)
        code = code.replace(target_str, repl_str)
        print(f"Edit {idx}: Success (occurrences: {count})")
        success_count += 1
    else:
        print(f"Edit {idx}: FAILED TO MATCH TARGET!")
        print("Target snippet:", repr(target_str[:80]))

print(f"Total applied: {success_count}/{len(edits)}")

with open(r"C:\Users\Admin\Documents\quét phòng trọ v1.1\scratch\final_restored_zalo_collector.py", "w", encoding="utf-8") as out:
    out.write(code)

print("Saved scratch/final_restored_zalo_collector.py")
