import sqlite3

conn = sqlite3.connect('data/phongtro.db')
c = conn.cursor()

c.execute("SELECT id, group_name, sender, raw_text, images_json, created_at FROM raw_messages WHERE sender LIKE '%Thu Hà%' OR sender LIKE '%Hà%' OR raw_text LIKE '%Thu Hà%' OR raw_text LIKE '%806%'")
rows = c.fetchall()
print(f"Total raw_messages: {len(rows)}")
for r in rows:
    import json
    imgs = json.loads(r[4]) if r[4] else []
    print(f"Raw ID {r[0]}: time={r[5]} | sender={r[2]} | imgs={len(imgs)} | text={(r[3] or '')[:60].replace(chr(10), ' ')}")
