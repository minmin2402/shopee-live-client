# MinShopee Live Studio — Desktop SDK Client & Account Inspector

Ứng dụng Desktop giao diện trực quan (Python + PyWebView + Native C-ABI `minsign_sdk.dll` v2.3.0) dùng để kiểm thử và vận hành phiên **Shopee Live**, quản lý tài khoản Cookie, chấm điểm cấu trúc trường Cookie (`0–100đ`), phân bổ Proxy linh hoạt (`1:1` hoặc `N Acc : 1 Proxy`) và theo dõi chỉ số phòng Live theo thời gian thực trên 8 quốc gia (`VN, TH, ID, PH, MY, SG, TW, BR`).

> **Yêu cầu xác thực:** Công cụ sử dụng nhân ký đám mây chính thức của **MinSign**. Để thực thi các tác vụ gọi API Shopee hoặc kết nối phòng Live, bạn cần nhập mã **`X-API-Key`** hợp lệ lấy tại:
> - Cổng quản lý & lấy Key: [https://vip-sign.minmintool.site](https://vip-sign.minmintool.site)
> - Tài liệu & SDK lõi đa ngôn ngữ (C#, Python, Node.js, C++): [https://github.com/minmin2402/shopeeapi](https://github.com/minmin2402/shopeeapi)

---

## Tính năng chính

1. **Quản lý Tài khoản & Chấm điểm Trường Cookie (`0–100đ`)**
   - Hỗ trợ nạp hàng loạt theo dòng (`cookie`, `cookie | proxy`, `tên_gợi_nhớ | cookie | proxy`) hoặc mảng JSON xuất từ tiện ích trình duyệt.
   - Tự động kiểm tra các trường trọng yếu để giữ **UID thật** trên WebSocket phòng Live (không bị hạ về Guest `uid=0`):
     - `SPC_ST` (+35đ — bắt buộc để không bị `401` khi mở WebSocket Comet)
     - `SPC_U` số nguyên dương (+25đ — tự động vá `SPC_U` từ `userid` nếu gặp cookie Android có `SPC_U=-`)
     - `SPC_F` (+15đ), `csrftoken` (+10đ), `SPC_T_ID` / `shopee_token` (+8đ), `SPC_SI` (+7đ).
   - Nhận diện nguồn Cookie (`App Mobile`, `Web (Đủ SPC_ST)`, `Web (Thiếu SPC_ST)`) và kiểm tra sống/chết đa luồng qua hàm SDK `get_account_profile`.

2. **Phân bổ Proxy linh hoạt (`1 Acc : 1 Proxy` hoặc `N Dòng Acc : 1 Proxy`)**
   - **1 Acc : 1 Proxy (`per_account`)**: Gán riêng từng Proxy cố định cho từng tài khoản.
   - **Gộp nhiều Acc chung 1 Proxy (`group_n`)**: Chia tự động `N` dòng tài khoản dùng chung 1 Proxy (ví dụ `3 Acc / 1 Proxy` hoặc `5 Acc / 1 Proxy`).
   - **Kho Proxy xoay (`shared_pool`)**: Hỗ trợ biến mẫu `{session}` và `{country}` cho các cổng Proxy dân cư xoay phiên.
   - **Split-Tunnel tiết kiệm băng thông (`bypassStreamProxy`)**: Chỉ định tuyến gói tin Join & WebSocket qua Proxy, tách luồng đọc FLV media để giảm tiêu hao dung lượng Proxy tính theo GB.

3. **Đếm & Theo dõi Chỉ số Phòng Live Thời gian thực (`Realtime Telemetry`)**
   - Nhập Link chia sẻ Shopee Live (`live.shopee.*`, `shp.ee`) hoặc mã `Session ID`.
   - Đọc trực tiếp và tự động cập nhật định kỳ (`5s / 10s / 15s / 30s`) các chỉ số:
     - **Đỉnh mắt WebSocket (`wsCcu`)** & số kết nối SDK đang giữ đồng thời.
     - **Mắt xem API (`viewerCount`)**, **Tổng lượt vào phòng (`memberCnt`)**, **Lượt thả tim (`likeCnt`)** cùng độ chênh lệch **`+Δ`** so với mốc gốc ban đầu.
     - Biểu đồ đường (SVG Sparkline) trực quan hóa biến thiên mắt xem và lượt vào theo thời gian thực.

4. **Hai Chế độ Thực thi Linh hoạt (`Cloud Server 2 Lượt Ký/Mắt/Giờ` & `SDK Cục Bộ DLL`)**
   - **Chế độ Cloud Server (`/api/v1/live-buff/*` — Mặc định khuyên dùng)**: Gửi Cookie & Proxy lên máy chủ MinSign để tự động ký nội bộ và giữ kết nối WebSocket thực suốt 30–240 phút với chi phí siêu tiết kiệm chỉ **2 lượt ký / 1 mắt / 60 phút** (`30 phút = 1 lượt/mắt`), tối đa **500 mắt đồng thời**, tự động nối lại miễn phí nếu rớt mạng và tự hoàn lượt nếu phòng Live đã kết thúc.
   - **Chế độ SDK Cục bộ (`buff_live_view` SDK v2.3.0)**: Chạy trực tiếp từ máy tính qua `minsign_sdk.dll` với đầy đủ các Preset giữ WS an toàn, lặp CCU hoặc Guest vãng lai, thống kê minh bạch từng tài khoản giữ UID thật hay rớt `uid=0`.

---

## Tải bản chạy ngay (.EXE Windows x64) hoặc Chạy từ Mã nguồn

### Cách 1: Bản Portable `.EXE` đóng gói sẵn (Không cần cài Python)
- Tải trực tiếp tại cổng MinSign: [https://vip-sign.minmintool.site/docs/MinShopee_Live_Client_v1.0_win_x64.zip](https://vip-sign.minmintool.site/docs/MinShopee_Live_Client_v1.0_win_x64.zip)
- Hoặc tải tại mục **Releases** của kho mã nguồn này.
- Giải nén thư mục và mở **`MinShopee_Live_Client.exe`**, sau đó vào mục **3. Cấu Hình API Key & Proxy** để điền mã `X-API-Key`.

### Cách 2: Chạy trực tiếp từ mã nguồn Python (Windows x64)
Yêu cầu **Python 3.10+ (64-bit)** trên Windows (để nạp `sdk/minsign_sdk.dll` x64):

```bash
pip install -r requirements.txt
python app.py
```

Hoặc nhấp đúp vào tệp `Run_Client.bat`.

### Tự đóng gói lại file `.EXE` từ mã nguồn
```bash
python build_portable.py
```

---

## Cấu trúc thư mục

```text
Client_Shopee_Live/
├── app.py                 # Nhân Flask cục bộ + điều phối đa luồng SDK & bộ đếm Live Realtime
├── cookie_inspector.py    # Bộ phân tích trường Cookie, tự vá SPC_U & chấm điểm 0–100đ
├── build_portable.py      # Script đóng gói bản Portable Windows x64 (.exe + .zip sạch)
├── requirements.txt       # Thư viện Python cần thiết (flask, pywebview, pyinstaller)
├── Run_Client.bat         # File khởi chạy nhanh trên Windows
├── assets/
│   └── app.ico            # Biểu tượng ứng dụng
├── sdk/
│   ├── minsign_sdk.dll    # Thư viện Native C-ABI v2.3.0 (Android OkHttp4 uTLS + WebSocket)
│   └── minsign_sdk.py     # Python ctypes wrapper chính thức
└── ui/                    # Giao diện chuẩn MinShopee Studio Template (tái sử dụng cho các tool SDK)
    ├── index.html
    ├── styles.css
    └── app.js
```

---

## Liên kết tham khảo

- **Trang chủ đăng ký & quản lý `X-API-Key`:** [https://vip-sign.minmintool.site](https://vip-sign.minmintool.site)
- **Kho SDK gốc đa ngôn ngữ (`minsign_sdk.dll`):** [https://github.com/minmin2402/shopeeapi](https://github.com/minmin2402/shopeeapi)
