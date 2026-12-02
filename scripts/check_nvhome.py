import sqlite3, json
conn = sqlite3.connect(r'c:\Users\Admin\Documents\quét phòng trọ v1.1\data\phongtro.db')
conn.row_factory = sqlite3.Row
c = conn.cursor()

# Lấy các tin từ nhóm NVH
c.execute("""SELECT id, raw_text, images_json FROM raw_messages
WHERE group_name LIKE '%NV HOME%'
ORDER BY id DESC LIMIT 20""")
rows = c.fetchall()
for r in rows:
    imgs = json.loads(r['images_json'] or '[]')
    text_preview = str(r['raw_text'])[:80].replace('\n', ' ')
    print(f"id={r['id']} imgs={len(imgs)} text={text_preview}")
