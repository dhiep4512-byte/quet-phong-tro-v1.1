import sqlite3

conn = sqlite3.connect('data/phongtro.db')

# Xóa Room 612 (bảng giá - không phải tin cho thuê cụ thể)
conn.execute('DELETE FROM rooms WHERE id = 612')
conn.commit()

# Verify
count = conn.execute('SELECT COUNT(*) FROM rooms WHERE id = 612').fetchone()[0]
print(f'Room 612 deleted: {count == 0}')

# Kiểm tra Room 613 sau khi merge
import json
r613 = conn.execute('SELECT title, address, district, price, listing_details_json FROM rooms WHERE id = 613').fetchone()
conn.row_factory = sqlite3.Row
r613 = conn.execute('SELECT title, address, district, price, listing_details_json FROM rooms WHERE id = 613').fetchone()
details = json.loads(r613['listing_details_json'])
print(f'\n=== Room 613 sau khi fix ===')
print(f'Title: {r613["title"]}')
print(f'Address: {r613["address"]}')
print(f'District: {r613["district"]}')
print(f'Price: {r613["price"]}')
print(f'Dien: {details.get("electric_fee")}')
print(f'Nuoc: {details.get("water_fee")} ({details.get("water_unit")})')
print(f'Wifi: {details.get("internet_fee")}')
print(f'May giat: {details.get("washing_machine_fee")} ({details.get("washing_machine_type")})')
print(f'DV chung: {details.get("common_service_fee")} ({details.get("common_service_unit")})')
print(f'Coc: {details.get("deposit_terms")}')
print(f'Xe dien: {details.get("electric_vehicles")}')
print(f'Thang may: {details.get("elevator")}')

conn.close()
