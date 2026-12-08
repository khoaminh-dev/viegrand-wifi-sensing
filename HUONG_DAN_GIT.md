# Lấy code và nạp ESP trên máy khác

**Hai bo đã nạp sẵn thì KHÔNG cần nạp lại.** Chỉ cần cấp nguồn bộ phát, cắm bộ thu vào máy tính rồi làm mục 3.

Máy kia cần Python 3 (khi cài nhớ tick "Add python.exe to PATH"). Muốn nạp mà không cần Arduino IDE: dùng gói zip ở
https://github.com/khoaminh-dev/viegrand-wifi-sensing/releases/download/v0.1/viegrand-wifi-nap.zip (đọc `DOC_TRUOC.txt`).
Các mục dưới đây là cách dùng Git và Arduino IDE.

## 0. Chuẩn bị cho người làm lần đầu

1. Cài Git (git-scm.com) và Arduino IDE 2 (arduino.cc).
2. Driver CH340: nếu cắm bo mà Device Manager không hiện thêm cổng "USB-SERIAL CH340 (COMx)" thì tải driver CH341SER
   từ trang hãng wch-ic.com. Nhớ dùng cáp USB truyền được dữ liệu. Bo dùng chip CP210x thì cài driver của Silicon Labs.
3. Trong Arduino IDE: File → Preferences → "Additional boards manager URLs", dán
   `https://espressif.github.io/arduino-esp32/package_esp32_index.json`
4. Tools → Board → Boards Manager, tìm "esp32" của Espressif Systems, cài bản 3.3.x.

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

### Kiểm tra đã nạp đúng

Mở Tools → Serial Monitor.

| Bo | Tốc độ | Thấy gì là đúng |
|---|---|---|
| Bộ phát | 115200 | Dòng `TX seq=... gui_duoc=` gần 100/s, `loi_gui` không tăng |
| Bộ thu (khi bộ phát đang có điện) | 921600 | Mỗi giây một dòng `# csi=` gần 100/s. Xen giữa là ký tự lạ (dữ liệu nhị phân), bình thường |

Đóng Serial Monitor trước khi chạy chương trình ở mục 3, vì mỗi lúc chỉ một chương trình mở được cổng COM.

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

## 5. Không gửi lên app

Nhịp tim, nhịp thở chỉ hiện trên máy tính: **không dùng `--send`**. Đây là số thử nghiệm, không dùng cho y tế.
