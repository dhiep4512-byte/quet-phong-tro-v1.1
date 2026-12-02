import sys
sys.path.insert(0, r'c:\Users\Admin\Documents\quét phòng trọ v1.1')
from config import load_config

cfg = load_config()
target_groups = cfg.get("zalo_target_groups", [])
print("Config target groups:")
for g in target_groups:
    print(" -", repr(g))
