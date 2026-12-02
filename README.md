# 🏡 HỆ THỐNG TỰ ĐỘNG HÓA PHÒNG TRỌ (ZALO ➔ SHEETS ➔ FACEBOOK & THREADS)

Phần mềm tự động hóa toàn diện quy trình tìm kiếm, xử lý và tiếp thị phòng trọ:
1. **Thu thập tin nhắn từ các nhóm Zalo**: Tự động đọc tin nhắn trong các hội nhóm chỉ định bằng Playwright Zalo Web.
2. **Bóc tách cục bộ**: Dùng regex và quy tắc tiếng Việt ngay trên máy để lấy Tiêu đề, Giá, Diện tích, Địa chỉ, Quận/Huyện, Tiện ích, SĐT liên hệ; không cần API hay gửi tin nhắn ra ngoài.
3. **Đẩy dữ liệu về Google Sheets**: Tự động lưu bảng tính trực tuyến qua Apps Script Webhook hoặc Google Cloud Service Account.
4. **Tạo nội dung theo mẫu cục bộ**: Sinh caption có thông tin phòng cho **Facebook Fanpage** và phiên bản ngắn gọn cho **Threads** mà không gọi AI.
5. **Đăng bài tự động lên Facebook & Threads**: Tích hợp Meta Graph API & Threads API chính thức, hỗ trợ cả chế độ Phê duyệt (Approval Studio) hoặc Tự động hoàn toàn (Auto-pilot).

---

## 📁 Cấu Trúc Thư Mục

```text
phongtro-auto-poster/
├── app.py                     # Giao diện Web Dashboard trực quan (Streamlit)
├── config.py                  # Quản lý đọc/ghi cài đặt (config.json)
├── requirements.txt           # Danh sách thư viện Python
├── run.bat                    # File khởi động nhanh bằng 1 click trên Windows
├── data/                      # Lưu trữ cục bộ
│   ├── config.json            # File cấu hình tích hợp & tùy chọn
│   ├── phongtro.db            # Cơ sở dữ liệu SQLite (chống trùng tin, lưu lịch sử)
│   └── zalo_session/          # Lưu session Zalo Web (quét QR 1 lần dùng mãi mãi)
└── src/
    ├── local_processor.py     # Bóc tách tin và tạo caption cục bộ
    ├── google_sheets.py       # Module đồng bộ dữ liệu vào Google Sheets
    ├── social_publisher.py    # Module đăng bài lên Facebook Fanpage & Threads
    ├── zalo_collector.py      # Module quét tin nhóm Zalo bằng Playwright
    ├── database.py            # Quản lý lưu trữ SQLite & chống trùng lặp
    ├── workflow.py            # Điều phối toàn bộ luồng xử lý
    └── scheduler.py           # Script chạy nền định kỳ tự động theo phút
```

---

## 🚀 Hướng Dẫn Cài Đặt & Sử Dụng

### Bước 1: Khởi động phần mềm

Cách 1: Nhấp đúp chuột vào file **`run.bat`** (trên Windows).  
Cách 2: Mở PowerShell / Command Prompt tại thư mục dự án và chạy:
```powershell
pip install -r requirements.txt
playwright install chromium
streamlit run app.py
```
Giao diện Web sẽ tự động mở trên trình duyệt tại địa chỉ `http://localhost:8501`.

---

### Bước 2: Cấu hình hệ thống (Tab "Cài Đặt Hệ Thống")

#### 1. Bóc tách và viết bài cục bộ
- Không cần Gemini API key, kết nối mạng cho AI hoặc cài thêm thư viện.
- Parser nhận diện các cách ghi phổ biến như `3tr5`, `4.500.000`, `25m2`, loại phòng `Studio`, `CCMN`, `1N1K`, số điện thoại Việt Nam, địa chỉ, tiện ích và tiền cọc.
- Dữ liệu không khớp quy tắc sẽ để trống hoặc dùng tiêu đề dự phòng; hãy kiểm tra lại trong Studio trước khi đăng.

#### 2. Kết nối Google Sheets (Qua Apps Script Webhook)
1. Tạo một bảng Google Sheets mới trên Google Drive của bạn.
2. Vào menu **Tiện ích mở rộng (Extensions)** ➔ **Apps Script**.
3. Xóa hết mã cũ và dán đoạn mã sau vào:
```javascript
function doPost(e) {
  try {
    var data = JSON.parse(e.postData.contents);
    var expectedToken = "REPLACE_WITH_A_LONG_RANDOM_TOKEN";
    if (!expectedToken || expectedToken === "REPLACE_WITH_A_LONG_RANDOM_TOKEN" ||
        data.webhook_token !== expectedToken) {
      return ContentService.createTextOutput(JSON.stringify({"status": "error", "message": "Unauthorized"}))
        .setMimeType(ContentService.MimeType.JSON);
    }

    var sheet = SpreadsheetApp.getActiveSpreadsheet().getActiveSheet();
    var headers = [
      "ma", "dia_chi_so", "ngo", "dia_chi_chu", "gia_thue", "gia_fix",
      "hoa_hong_%", "hd_thang", "loai_phong", "dien_tich_m2", "phong_trong",
      "ngay_vao", "thang_may", "dien_vnd_so", "nuoc_vnd", "nuoc_don_vi",
      "mang_vnd", "dv_chung_vnd", "dv_chung_don_vi", "may_giat_vnd",
      "may_giat_loai", "phi_gui_xe_vnd", "coc", "toi_da_nguoi", "pet",
      "xe_dien", "gan", "khach_nuoc_ngoai"
    ];
    if (sheet.getLastRow() === 0) {
      sheet.appendRow(headers);
    } else {
      var existingHeaders = sheet.getRange(1, 1, 1, headers.length).getValues()[0];
      if (existingHeaders.join("|") !== headers.join("|")) {
        return ContentService.createTextOutput(JSON.stringify({
          "status": "error",
          "message": "Google Sheet headers do not match the required 28-column schema."
        })).setMimeType(ContentService.MimeType.JSON);
      }
    }
    sheet.getRange(1, 1, 1, headers.length).setFontWeight("bold").setBackground("#e6f2ff");
    if (!Array.isArray(data.sheet_values) || data.sheet_values.length !== headers.length) {
      return ContentService.createTextOutput(JSON.stringify({
        "status": "error",
        "message": "Expected exactly 28 sheet values."
      })).setMimeType(ContentService.MimeType.JSON);
    }
    sheet.appendRow(data.sheet_values);
    return ContentService.createTextOutput(JSON.stringify({"status": "success"})).setMimeType(ContentService.MimeType.JSON);
  } catch(err) {
    return ContentService.createTextOutput(JSON.stringify({"status": "error", "message": err.toString()})).setMimeType(ContentService.MimeType.JSON);
  }
}
```
4. Thay `REPLACE_WITH_A_LONG_RANDOM_TOKEN` bằng một chuỗi ngẫu nhiên dài. Trong phần Cài đặt của ứng dụng, nhập đúng chuỗi đó vào ô **Mã bí mật Webhook**.
5. Bấm **Triển khai (Deploy)** ➔ **Tùy chọn triển khai mới (New deployment)** ➔ Chọn loại **Ứng dụng web (Web app)**:
   - Giữ nguyên quyền truy cập nếu bạn không muốn mở endpoint ra công khai.
   - Nếu chọn **Bất kỳ ai (Anyone)**, endpoint có thể được gọi công khai trên Internet; token bảo vệ thao tác ghi nhưng không thay thế việc cân nhắc quyền truy cập.
6. Nhấn **Triển khai**, cấp quyền và sao chép **URL ứng dụng web** dán vào ô **Google Apps Script Webhook URL** trong cài đặt phần mềm. Mỗi lần sửa Apps Script, hãy triển khai phiên bản mới.
   - Sheet trống sẽ tự tạo đúng 28 tiêu đề. Nếu sheet đã có tiêu đề khác, script sẽ báo lỗi thay vì ghi lệch dữ liệu; cần lưu hoặc di chuyển dữ liệu cũ trước khi đổi hàng tiêu đề.

#### 3. Kết nối Đăng bài Facebook & Threads
- **Facebook**: Tạo ứng dụng trên [Meta for Developers](https://developers.facebook.com/), thêm quyền `pages_manage_posts`, `pages_read_engagement` để lấy `Page ID` và `Page Access Token`.
- **Threads**: Tạo ứng dụng Threads trong Meta for Developers với quyền `threads_basic`, `threads_content_publish` để lấy `Threads User ID` và `Threads Access Token`.
- *Mẹo*: Nếu bạn chưa có Token Facebook/Threads ngay bây giờ, phần mềm có nút **Sao chép nội dung (Copy)** trực tiếp để bạn đăng thủ công chỉ trong 5 giây!

#### 4. Danh sách nhóm Zalo
- Nhập danh sách tên các nhóm Zalo bạn đã tham gia mà bạn muốn quét tin (mỗi nhóm 1 dòng).
- Nhập số điện thoại của bạn vào ô **SĐT Liên Hệ Thay Thế** nếu bạn là môi giới và muốn bài viết hiển thị SĐT của mình thay vì SĐT của chủ phòng.

---

### Bước 3: Đăng nhập Zalo Web (Chỉ 1 lần duy nhất)
- Tại Tab **"Bàn Điều Khiển & Nhập Tin"**, bấm nút:
  👉 **"🔑 1. Mở Zalo Web Quét Mã QR"**
- Trình duyệt Chrome sẽ hiện lên màn hình đăng nhập `chat.zalo.me`.
- Bạn mở ứng dụng Zalo trên điện thoại, quét mã QR để đăng nhập.
- Sau khi đăng nhập thành công, ứng dụng tự đóng trình duyệt và lưu phiên. Các lần quét tiếp theo sẽ hoàn toàn tự động mà không cần quét lại mã QR.
- Nếu báo profile đang được sử dụng, hãy đóng cửa sổ Zalo Web và chờ Chrome/Edge thoát hẳn rồi thử lại; không xóa thư mục `data/zalo_session`.

---

## 🎯 Quy Trình Vận Hành Hàng Ngày

### Chế độ 1: Quét tự động & Duyệt bài (Khuyên dùng)
1. Bấm **"🔄 Bắt Đầu Quét Các Nhóm Zalo Ngay"**.
2. Phần mềm sẽ duyệt qua các nhóm Zalo, lọc tin nhắn, loại bỏ tin spam/tìm phòng.
3. Mỗi tin được lưu vào SQLite và xử lý ngay khi đọc được, không cần đợi quét xong toàn bộ nhóm. Nếu quét bị gián đoạn, các tin đã đọc trước đó vẫn được giữ lại; tin đã bóc tách sẽ tiếp tục được đồng bộ lên **Google Sheets** theo cấu hình. Các tin trong nhóm đã cấu hình được coi là tin cho thuê và không bị loại dựa trên cờ phân loại của AI.
4. Trong lần quét thủ công, ảnh được tải về `data/zalo_images/` nhưng chỉ gắn vào phòng sau khi quét xong và xác nhận tin nhắn khớp duy nhất với một phòng. Ảnh không ghép chắc chắn sẽ nằm trong hàng chờ để tránh gắn nhầm. Chế độ Auto-pilot gắn ảnh trước khi đăng bài.
5. Tin, ảnh hoặc nhóm bị lỗi sẽ được thử lại sau khi quét xong tất cả nhóm. Mỗi nội dung được thử lại một lần; lỗi vẫn còn sau lượt này sẽ được báo trong Dashboard/Scheduler.
6. Chuyển sang Tab **"✍️ Studio Duyệt & Đăng Bài"**:
   - Bạn sẽ thấy bản xem trước Facebook và Threads theo mẫu: tiêu đề nổi bật, địa chỉ, diện tích, giá, tiện ích, chi phí và liên hệ. Điều kiện như nhận xe điện/khách nước ngoài chỉ hiện khi tin gốc có nhắc đến.
   - Bạn có thể chỉnh sửa lại câu từ nếu muốn.
   - Với phòng đã lưu từ trước, nhấn **"✨ Áp dụng mẫu bài viết mới"** để tạo lại caption theo mẫu hiện tại; thao tác này thay caption đang lưu của phòng đó.
   - Nhấn **"🚀 Đăng Lên Cả FB & Threads"** để đăng ngay lập tức.

### Chế độ 2: Nhập tin nhanh (Thử nghiệm & Dán tin thủ công)
- Bất cứ khi nào bạn thấy một bài đăng trên Zalo, Facebook hoặc Telegram, copy nội dung và dán vào ô **"Thử Nghiệm Nhanh Bằng Dán Tin Nhắn"**.
- Bấm **"🚀 Xử Lý & Sinh Bài Viết Ngay"** để bóc tách theo quy tắc, đẩy Sheets (nếu bật) và tạo caption mẫu.

### Chế độ 3: Chạy ngầm liên tục theo lịch (Scheduler)
Chạy lệnh sau trong cửa sổ terminal để phần mềm tự động quét và đăng bài mỗi 15 phút:
```powershell
python src/scheduler.py
```
