# Firmware WiFi sensing: 2 bo ESP32

| Vai trò | Bo | MAC gốc | Cổng lúc nạp | Sketch |
|---|---|---|---|---|
| Phát (hộp A) | ESP32-D0WD-V3, flash 4 MB (ESP32-S 38 chân) | b8:d6:1a:b9:e1:38 | COM11 | `tx_esp32/` |
| Thu (hộp B) | ESP32-S3, flash 16 MB, PSRAM 8 MB | 10:51:db:77:ff:fc | COM10 (cổng USB đi qua CH340) | `rx_esp32s3/` |

Số COM có thể đổi khi cắm cổng khác.

**Đã nạp cả hai bo.** Cấp điện là chạy. Bộ phát chỉ cần nguồn (USB hoặc pin); bộ thu phải cắm vào máy tính.
Nếu hộp đã đấu mạch tăng áp thì **tắt công tắc trước khi cắm USB**.

## Chạy

```powershell
cd C:\workspace\project\viegrand\wifi_sensing\firmware\pc
```

```powershell
python monitor.py
```

- Script tự tìm cổng của bộ thu (hoặc thêm `--port COM10`). Đóng Serial Monitor trước khi chạy.
- Lúc mở, có **15 giây để ra khỏi phòng**, rồi **30 giây đo phòng trống**. Hiệu chuẩn lại: bấm `c` trong cửa sổ đồ thị.
- Nếu hiện `CẢNH BÁO ... dao động mạnh` thì lúc hiệu chuẩn có thứ gì đó cử động, nên làm lại.
- Tùy chọn: `--headless` (chỉ in chữ), `--breath` (nhịp thở, thử nghiệm), `--record ten.npz` (lưu CSI thô),
  `--cal-delay`, `--cal-seconds`, `--seconds`.
- Cần Python có numpy, matplotlib, pyserial (máy này đã có đủ).

Ba trạng thái:

| Trạng thái | Nghĩa |
|---|---|
| CÓ CHUYỂN ĐỘNG | Biên độ CSI dao động quá ngưỡng |
| YÊN, giống lúc phòng trống | Không dao động, dạng phổ gần lúc hiệu chuẩn |
| YÊN, nhưng khác lúc phòng trống | Không dao động nhưng dạng phổ đã đổi: có thể người ngồi yên, cũng có thể ghế, cửa, bo bị xê dịch. **Gợi ý yếu**, đừng coi là phát hiện người |

Hai bo nên đặt cố định, cách 1–3 m, người đi lại ở giữa. Xê dịch bo thì phải hiệu chuẩn lại.

## Chỉ nhịp thở và nhịp tim: `vitals.py`

```powershell
python vitals.py
```

Chạy trong thư mục `pc`, mỗi lúc chỉ một chương trình mở cổng COM.

1. Đặt hai bo ngang ngực, cách nhau 1–2 m, ngồi giữa sao cho đường thẳng nối hai bo đi qua ngực.
2. Không cần ra khỏi phòng: 10 s ngồi vào chỗ, 20 s đo nền khi đang ngồi yên.
3. Giữ yên khoảng 20 s thì có nhịp tim, 30 s thì có nhịp thở. Dòng chữ xanh đậm đếm giúp.
4. Thử **Thở theo nhịp 12/phút** trước, rồi **Đếm mạch 60 s**.

Số đen: có một nhịp nổi trội. Số xám: tín hiệu yếu, dễ sai. Cả hai đều **thử nghiệm, chưa kiểm chứng trên người**,
không dùng cho y tế. Hai khung sóng là tín hiệu WiFi đã lọc, không phải điện tâm đồ.

## Đếm người thô: `people.py`

```powershell
python people.py
```

Không có cách tính sẵn: phải **học mẫu** trong đúng căn phòng và đúng vị trí hai bo. Bấm **Học 0 người** (không ai
trong phòng), **Học 1 người**, **Học 2 người**, **Học 3 người**. Mỗi lượt có 8 s vào vị trí rồi 30 s cử động tự nhiên
(đi lại, ngồi xuống đứng lên); dùng cùng kiểu cử động khi đếm. Học xong từ 2 mức trở lên thì màn hình ước lượng số người
theo mẫu gần nhất của cửa sổ 5 s, làm mượt 5 s. Mẫu lưu ở `logs/people_model.json` và dùng lại lần sau; đổi chỗ hai bo
thì bấm **Xóa mẫu** rồi học lại. `python people.py --learn 0,1,2,3` tự chạy lần lượt các lượt học.

Một cặp ESP chỉ cho một tín hiệu tổng hợp của mọi người trong vùng giữa hai bo, nên đây là ước lượng thống kê chứ
không tách được từng người. Màn hình hiện "độ rõ" (gần 0 là nằm giữa hai mức) và "tự kiểm" (học trên nửa đầu mẫu, thử
trên nửa sau của cùng lượt học, nên lạc quan hơn thực tế).

## Bảng chỉ số đầy đủ (chỉ cần 2 ESP và máy tính)

```powershell
python dashboard.py
```

Chạy trong thư mục `pc`. Không mở cùng lúc với `monitor.py` (chung một cổng COM). Hiệu chuẩn phòng trống như trên,
rồi vào ngồi yên giữa hai bo.

| Chỉ số | Ghi chú |
|---|---|
| Trạng thái, mức cử động 0–100 | 50 = đúng ngưỡng báo chuyển động |
| Thời gian yên / cử động, số đợt, trằn trọc 5 phút | Tính từ trạng thái chuyển động |
| Nhịp thở | **Thử nghiệm.** Cần yên 30 s |
| Nhịp tim | **Thử nghiệm, chưa tin được.** Cần yên 20 s. Không dùng cho y tế |

Khung sóng nền đen là **tín hiệu CSI thật** lọc dải 0,8–2 Hz, **không phải điện tâm đồ**: WiFi không đo được điện
tim nên không có các đỉnh P-QRS-T, và không vẽ giả theo con số. Sóng được phóng cho vừa khung nên chỉ có nhiễu nó
cũng uốn lượn cao gần như khi có tín hiệu. Muốn sóng điện tim thật thì cần cảm biến điện cực (ví dụ AD8232).

Đọc nhịp tim:

- Cách tính (lọc 0,8–2 Hz rồi lấy đỉnh phổ) **luôn ra một con số, kể cả khi chỉ có nhiễu hay phòng không có người**.
- Số màu xám, ghi "tín hiệu YẾU": gần như đoán mò. Số màu đen, "có đỉnh rõ": vẫn chưa chắc là tim.
- Đồ thị dưới cùng có nhiều đỉnh cao ngang nhau thì đừng tin.

Tự kiểm không cần thiết bị:

- **Đếm mạch 60 s:** bấm nút, ngồi yên, đếm mạch ở cổ tay đủ 60 s, gõ số vào ô rồi Enter.
- **Thở theo nhịp 12/phút:** bấm nút, thở theo vòng tròn trong 60 s.

Kết quả cộng dồn vào `pc/logs/so_sanh.csv`, màn hình hiện độ lệch trung bình. Từ 3 lần đếm mạch trở lên có thêm mốc
"cứ đoán trung bình": nếu CSI lệch không ít hơn mốc đó thì con số nhịp tim không mang thông tin gì.
Chỉ số mỗi giây được ghi vào `pc/logs/chi_so_*.csv`. Đây là dữ liệu cá nhân, cân nhắc trước khi gửi đi.

## LED trên bo S3

Chân LED **chưa xác nhận**, nên firmware ghi cả GPIO48 và GPIO38. Khi khởi động (bấm nút RST), đếm số chớp trắng:
**2 chớp = GPIO48, 5 chớp = GPIO38**. Không thấy chớp nghĩa là LED RGB nằm ở chân khác hoặc bo không có.

| Màu | Nghĩa |
|---|---|
| Tím nháy | Không nhận được gói từ bộ phát |
| Xanh dương | Đang thu, máy tính chưa điều khiển |
| Vàng | Đang hiệu chuẩn |
| Xanh lá | Yên |
| Đỏ | Có chuyển động |

(Nếu đỏ và xanh lá bị đảo thì LED trên bo dùng thứ tự màu khác; báo lại để sửa.)

LED xanh của bo phát (GPIO2, cũng chưa xác nhận) đổi trạng thái mỗi giây.

## Đã kiểm

- Hai sketch biên dịch được (core esp32 3.3.12, CSI bật sẵn trong core) và nạp xong, esptool xác nhận hash.
- Bộ phát tự báo qua serial (115200): 99–101 gói/s, không lỗi gửi.
- Bộ thu, đọc thật qua COM10 ở 921600:
  - đo 33 s: **99,8 CSI/s**, mất 13/3330 gói (0,39 %), 0 lỗi CRC;
  - lượt khoảng 110 s: 10976 gói, mất 0,17 %, 0 lỗi CRC;
  - mỗi gói 256 byte CSI (L-LTF + HT-LTF, 108 sóng mang con dùng được), kênh 11, RSSI khoảng -35 đến -46 dBm.
- Bộ thu nhận được lệnh LED từ máy tính (dòng thống kê báo lại `lenh_led=C/E/P`).
- `monitor.py` chạy trên dữ liệu thật: tự tìm cổng, hiệu chuẩn, đổi trạng thái, vẽ đồ thị.
- `python test_core.py` (dữ liệu **tổng hợp**): giải khung, bật/tắt phát hiện, hiệu chuẩn bị nhiễu, tìm đúng sóng sin
  10/15/22 lần/phút, 0/100 lần báo số nhầm trên mỗi loại nhiễu giả.

- `dashboard.py`: `python test_dashboard.py` (sóng giả thở 12, tim 72) ra đúng, ghi đúng file so sánh; nút bấm và ô
  nhập đã kích bằng mã; chạy trên dữ liệu thật thì cửa sổ mở được, chỉ số cập nhật.
- Nhịp tim trên **nhiễu giả thuần** vẫn ra số 59–90 nhịp/phút, độ tin tối đa 0,33 (dưới ngưỡng "có đỉnh rõ" 0,45).
  Trên dữ liệu thật đã ghi (không biết có ai ngồi, không có máy đo) số nhảy trong khoảng 50–81, có đoạn độ tin vượt
  ngưỡng (tới 0,62). Vậy "có đỉnh rõ" **không chứng minh** con số đúng.

- `vitals.py`: dữ liệu giả ra đúng 12 và 72, nút bấm kích bằng mã chạy được; chạy trên dữ liệu thật thì hai khung
  sóng cập nhật. Một lượt thử có người dùng bằng `dashboard.py` (khoảng 3 phút) chưa đủ yên: không ra nhịp thở, nhịp
  tim chỉ hiện khoảng 11 s với độ tin ngang nhiễu.

- `people.py`: chạy hết đường ống bằng dữ liệu giả (đặc trưng, học 4 mức, lưu và đọc lại mẫu, xóa mẫu, các nút). Trên
  nhóm người giả mới hoàn toàn chỉ đúng 4/7 nhóm; mô hình giả do mình viết nên con số này không nói gì về người thật.
  Chưa chạy trên mạch thật: lúc thử, hai bo không cắm vào máy.

## Chưa kiểm

- **Đếm người (`people.py`) chưa thử trên người thật lần nào.**
- **Nhịp tim chưa so với mạch của người thật lần nào. Nhịp thở chưa so với đếm tay hay nhịp mẫu lần nào.**

- **Độ đúng của phát hiện chuyển động / có người.** Các lượt chạy thật không có ai ghi lại lúc nào phòng trống hay có
  người. Có thấy dao động tăng vọt và trạng thái đổi, nhưng chưa biết đúng hay sai.
- Mức dao động lúc yên đổi giữa các lượt (khoảng 0,03–0,08), nên ngưỡng phụ thuộc từng lần hiệu chuẩn.
- **Nhịp thở**: chưa so với đếm tay lần nào; trên dữ liệu thật chưa lượt nào ra con số. Độ tin trên nhiễu giả có lúc
  tới 0,66 (cao hơn ngưỡng 0,55), nên vẫn có thể ra số sai.
- Không có gì ở đây dùng cho y tế hay cấp cứu.
- Chưa nhìn tận mắt LED; chưa thử phím trong cửa sổ `monitor.py`; chưa bấm `dashboard.py` bằng chuột thật; chưa thử
  cổng USB native của S3; chưa chạy bằng pin, chưa đặt trong hộp, chưa chạy lâu nhiều giờ.

## Việc nên thử tiếp (cần người trong phòng)

1. `python monitor.py --record thu1.npz`, ra khỏi phòng, đợi hiệu chuẩn xong.
2. Đứng ngoài 1 phút: không được báo chuyển động.
3. Vào đi lại giữa hai bo 30 giây, ra ngoài 30 giây, lặp vài lần, ghi giờ.
4. Nhịp thở: ngồi yên giữa hai bo, `python monitor.py --breath`, đếm tay song song. Mốc đạt đề xuất: lệch ≤ 2 lần/phút.

## Biên dịch, nạp lại

Chạy trong thư mục `firmware`.

```powershell
$cli = "C:\Program Files\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe"
```

```powershell
& $cli compile --upload -p COM11 --fqbn esp32:esp32:esp32:UploadSpeed=230400 tx_esp32
```

```powershell
& $cli compile --upload -p COM10 --fqbn esp32:esp32:esp32s3:FlashSize=16M,PartitionScheme=app3M_fat9M_16MB rx_esp32s3
```

Trước khi nạp, kiểm đúng cổng: robot chó cũng dùng ESP32 thường.

Đổi kênh Wi-Fi hoặc tốc độ gói: sửa `protocol.h` (**cả hai bản phải giống nhau**; đổi tốc độ thì sửa thêm
`TX_RATE_HZ` trong `pc/csi_core.py`) rồi nạp lại cả hai.

## Firmware cũ

Trước khi nạp, hai bo đang chạy một firmware CSI khác (S3 phát Wi-Fi `CSI_HEART`, bo ESP32 in dòng `CSI,...`).
Không tìm thấy mã nguồn của nó trong các thư mục đã tìm, nên đã chép nguyên flash vào `backup/`.
Các file này có thể chứa mật khẩu Wi-Fi đã lưu, đừng gửi cho người khác.

Khôi phục (ghi đè firmware mới):

```powershell
$esptool = "$env:LOCALAPPDATA\Arduino15\packages\esp32\tools\esptool_py\5.3.1\esptool.exe"
```

```powershell
& $esptool --port COM11 --baud 230400 write-flash 0 backup\esp32_b8d61ab9e138_4MB_goc.bin
```

```powershell
& $esptool --port COM10 --baud 921600 write-flash 0 backup\esp32s3_1051db77fffc_16MB_goc.bin
```

## Dữ liệu serial của bộ thu

Khung nhị phân: `A5 5A C5 1A | ver | type | len | payload | CRC-16/CCITT-FALSE`; payload gồm số thứ tự gói, thời
điểm thu (µs), RSSI, nền nhiễu, kênh, cờ, độ dài và CSI (cặp int8 ảo, thực). Mỗi giây thêm một dòng chữ bắt đầu
bằng `#`. Chi tiết ở đầu `rx_esp32s3/rx_esp32s3.ino`.
