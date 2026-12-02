import sqlite3

conn = sqlite3.connect('data/phongtro.db')
c = conn.cursor()

c.execute('SELECT id, sender, created_at, images_json, raw_text FROM raw_messages WHERE raw_text LIKE "%806%" OR raw_text LIKE "%0984852002%" OR raw_text LIKE "%Thu Hà%" OR sender LIKE "%Thu Hà%"')
rows = c.fetchall()
print(f"Matching raw_messages: {len(rows)}")
for r in rows:
    print(f"ID: {r[0]} | sender: {r[1]} | created_at: {r[2]} | images: {r[3]}")
    print(f"Snippet:\n{r[4][:300]}\n{'-'*40}")
