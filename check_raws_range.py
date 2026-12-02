import sqlite3

conn = sqlite3.connect('data/phongtro.db')
c = conn.cursor()

c.execute('SELECT id, sender, created_at, length(raw_text), raw_text FROM raw_messages WHERE id BETWEEN 650 AND 665')
for r in c.fetchall():
    print(f"=== Raw {r[0]} | {r[1]} | {r[2]} ===")
    lines = [line.strip() for line in r[4].splitlines() if line.strip()]
    for l in lines[:5]:
        print("  ", l)
