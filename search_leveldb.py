import os
import glob
import re

db_dir = r'data/zalo_session/Default/IndexedDB/https_chat.zalo.me_0.indexeddb.leveldb'
files = glob.glob(os.path.join(db_dir, '*.log')) + glob.glob(os.path.join(db_dir, '*.ldb'))

print(f"Total LevelDB files: {len(files)}")

matches = []
for f in files:
    try:
        with open(f, 'rb') as fp:
            content = fp.read()
            if b'806 Kim Giang' in content or b'806 kim giang' in content or b'Phan \xc4\x90\xc3\xacnh Gi\xc3\xb3t' in content:
                print(f"Found match in {os.path.basename(f)}, size={len(content)}")
                # Search for strings around 806 Kim Giang
                pos = 0
                while True:
                    idx = content.find(b'806 Kim Giang', pos)
                    if idx == -1:
                        idx = content.find(b'806 kim giang', pos)
                    if idx == -1:
                        break
                    start = max(0, idx - 1000)
                    end = min(len(content), idx + 2000)
                    chunk = content[start:end]
                    # Print printable strings or URLs
                    urls = re.findall(rb'https?://[^\s"\'<>]+', chunk)
                    blob_urls = re.findall(rb'blob:https://chat\.zalo\.me/[a-zA-Z0-9\-]+', chunk)
                    photo_ids = re.findall(rb'[a-f0-9]{64}', chunk)
                    print(f"--- Occurrence at {idx} in {os.path.basename(f)} ---")
                    print("URLs found:", urls)
                    print("Blob URLs:", blob_urls)
                    print("64-char hashes:", photo_ids)
                    pos = idx + len('806 Kim Giang')
    except Exception as e:
        print(f"Err in {f}: {e}")
