import sqlite3, json

conn = sqlite3.connect('data/phongtro.db')
conn.row_factory = sqlite3.Row

# Lấy listing_details của cả hai
r612 = conn.execute('SELECT listing_details_json FROM rooms WHERE id = 612').fetchone()
r613 = conn.execute('SELECT listing_details_json, title FROM rooms WHERE id = 613').fetchone()

details_612 = json.loads(r612['listing_details_json'])
details_613 = json.loads(r613['listing_details_json'])

print('Truoc khi merge - Room 613:')
print(json.dumps(details_613, ensure_ascii=False, indent=2))

# Merge: lấy các trường phí từ bảng giá (612) vào phòng (613)
# Chỉ cập nhật nếu Room 613 chưa có (= 0 hoặc rỗng)
fee_fields = [
    'elevator',
    'electric_fee', 'water_fee', 'water_unit',
    'internet_fee',
    'common_service_fee', 'common_service_unit',
    'washing_machine_fee', 'washing_machine_type',
    'deposit_terms',
    'electric_vehicles',
    'max_occupants',
    'parking_fee',
]

for field in fee_fields:
    val_612 = details_612.get(field)
    val_613 = details_613.get(field)
    # Cập nhật nếu 613 thiếu và 612 có
    if val_612 and not val_613:
        details_613[field] = val_612
        print(f'  Merged {field}: {val_612}')
    elif val_612 and val_612 != 0 and val_613 == 0:
        details_613[field] = val_612
        print(f'  Merged {field}: {val_612}')

# Từ raw_text của bảng giá: washing_machine_fee = 70k/người, common_service_fee = 100k/người
# AI đọc sai (=0), fix thủ công từ text gốc
if details_613.get('washing_machine_fee', 0) == 0:
    details_613['washing_machine_fee'] = 70000
    print('  Merged washing_machine_fee: 70000 (tu raw_text)')
if details_613.get('common_service_fee', 0) == 0:
    details_613['common_service_fee'] = 100000
    details_613['common_service_unit'] = '1ng'
    print('  Merged common_service_fee: 100000 (tu raw_text)')

# Địa chỉ: 191 Phạm Văn Đồng (ngách 28 ngõ 191)
# Lấy từ original_text Room 613
r613_full = conn.execute('SELECT original_text, address FROM rooms WHERE id = 613').fetchone()
print(f'\nAddress hien tai: "{r613_full["address"]}"')
print(f'Original text (200c): {r613_full["original_text"][:200]}')

print('\nSau khi merge - Room 613:')
print(json.dumps(details_613, ensure_ascii=False, indent=2))

# Update DB
new_details_json = json.dumps(details_613, ensure_ascii=False)
conn.execute('UPDATE rooms SET listing_details_json = ? WHERE id = 613', (new_details_json,))

# Cũng cập nhật address nếu trống
current_addr = r613_full['address']
if not current_addr or current_addr.strip() == '':
    new_addr = 'ngách 28 ngõ 191 Phạm Văn Đồng'
    conn.execute('UPDATE rooms SET address = ?, district = ?, city = ?, title = ? WHERE id = 613',
                 (new_addr, 'Bắc Từ Liêm', 'Hà Nội',
                  'PHÒNG 191PVD - Phòng 405/403, ngách 28 ngõ 191 Phạm Văn Đồng - 4 triệu/tháng'))
    print(f'\nUpdated address -> {new_addr}')

conn.commit()
print('\nDone! Room 613 updated with fee info from Room 612 (bang gia)')
conn.close()
