# Lấy code và nạp ESP trên máy khác

Máy kia cần: Git, Arduino IDE 2 (cài board "esp32" của Espressif, bản 3.3.x), Python 3.

## 1. Lấy code

```powershell
git clone https://github.com/khoaminh-dev/viegrand-wifi-sensing.git viegrand-wifi
```

Lần sau chỉ cần cập nhật (chạy trong thư mục đã clone):

```powershell
git pull
```

## 2. Nạp bằng Arduino IDE (mỗi lần cắm một bo)

| Bo | Mở tệp | Board | Cài đặt |
|---|---|---|---|
| Bộ phát (ESP32 thường) | `tx_esp32/tx_esp32.ino` | ESP32 Dev Module | Upload Speed 230400 |
| Bộ thu (ESP32-S3 16 MB) | `rx_esp32s3/rx_esp32s3.ino` | ESP32S3 Dev Module | Flash Size 16MB; Partition "16M Flash (3MB APP/9.9MB FATFS)" |

Chọn đúng cổng COM rồi bấm Upload. Bộ phát chỉ cần cấp nguồn USB; bộ thu cắm vào máy chạy chương trình.

## 3. Chạy camera + nhịp tim

```powershell
python -m pip install numpy pyserial opencv-python matplotlib
```

```powershell
cd pc
```

```powershell
python camera_vitals.py
```

## 4. Sửa rồi đẩy lên lại

```powershell
git add -A
```

```powershell
git commit -m "mo ta thay doi"
```

```powershell
git push
```

## 5. Gửi số lên app VieGrand (CHƯA dùng được: máy chủ chưa có địa chỉ nhận)

Sau khi phía app triển khai xong, chạy trong thư mục `pc`, trỏ tới `config.json` của ViegrandROI để lấy khoá:

```powershell
python camera_vitals.py --send --config "C:\duong\dan\config.json"
```

Thêm `--demo` để gửi số mô phỏng (app gắn nhãn dữ liệu giả lập). Không chép khoá vào repo.
