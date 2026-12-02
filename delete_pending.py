import json, os
from pathlib import Path
from src.database import get_connection

def delete_pending_images():
    conn = get_connection()
    try:
        cur = conn.cursor()
        rows = cur.execute('SELECT id, images_json FROM pending_room_images').fetchall()
        for row in rows:
            imgs = json.loads(row['images_json'] or '[]')
            for img in imgs:
                if isinstance(img, dict) and img.get('path'):
                    img_path = Path(__file__).resolve().parent.parent / img['path']
                    if img_path.is_file():
                        try:
                            img_path.unlink()
                        except Exception:
                            pass
        cur.execute('DELETE FROM pending_room_images')
        conn.commit()
        print('✅ Đã xóa hết ảnh Zalo chờ xác nhận và các bản ghi liên quan.')
    finally:
        conn.close()

if __name__ == '__main__':
    delete_pending_images()
