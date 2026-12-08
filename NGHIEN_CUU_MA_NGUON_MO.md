# Mã nguồn mở WiFi CSI trên ESP32: lấy được những chỉ số nào

Tra ngày 05/12/2026. Mình đọc README / trang dự án (một số có đọc mã), **chưa chạy thử dự án nào**. Số liệu độ chính xác
là do tác giả tự công bố. Không có gì ở đây dùng cho y tế hay cấp cứu.

## 1. Bảng chỉ số

| Chỉ số | Mức khả thi với 2 bo hiện có | Tham khảo | Cần thêm |
|---|---|---|---|
| Có chuyển động, mức độ chuyển động | Được. Đã có, chưa kiểm độ đúng | ESPectre, esp-radar | Đi thử có ghi giờ |
| Mức trằn trọc / ít-nhiều cử động theo thời gian | Suy ra từ mức chuyển động | gwiersma/wifi-sensing | Kiểm bằng ghi chép |
| Có người ngồi yên | Được một phần | esp-radar, esp_wifi_sensing | Hiệu chuẩn tại chỗ |
| Nhịp thở | Thử nghiệm, 1 người ngồi/nằm yên | PulseFi (bài báo), sgpcard, csisensor, RuView | Đếm tay để so |
| Nhịp tim | Thử nghiệm, rủi ro cao | csi_hr, PulseFi, csisensor, RuView | Máy đo tham chiếu + thu dữ liệu |
| Té ngã | Cần dữ liệu huấn luyện | sgpcard, WiFall | Tự thu, có đệm an toàn |
| Đi / đứng / ngồi / nằm | Cần tự thu và huấn luyện | sgpcard, gwiersma | Dữ liệu trong chính phòng đó |
| Đếm người | Kém với 1 đường truyền | gwiersma | 3–4 bo trở lên |
| Vị trí trong phòng | Chưa được | sgpcard (cần từ 3 bo cho x,y) | Thêm bo |
| Cử chỉ | Mức nghiên cứu | SenseFi (dữ liệu không phải từ ESP32) | Nhiều dữ liệu |
| Khung xương / tư thế 17 điểm | Không | RuView tự ghi mô hình trên mạch đạt PCK@20 = 3,0 % | |
| HRV, huyết áp | Không dự án nào mình đọc có | | |
| SpO2, nhiệt độ | Không (đánh giá của mình: biên độ sóng WiFi không đo được) | | Cảm biến riêng |

## 2. Riêng nhịp tim

**Chưa tìm thấy dự án nào cho sẵn mô hình nhịp tim đã được kiểm chứng.**

| Nguồn | Cách làm | Có mô hình / dữ liệu? | Độ chính xác công bố | Giấy phép |
|---|---|---|---|---|
| [PulseFi, bài báo](https://arxiv.org/html/2510.24744v1) | 2 ESP32 + LSTM | Trang đã đọc không đưa link mã hay dữ liệu | Sai 0,50 nhịp/phút (cửa sổ 5 s), chia 64/16/20 có xáo trộn; không thấy kết quả bỏ-một-người-ra | |
| [Jaypatil588/PulseFi](https://github.com/Jaypatil588/PulseFi) (cùng tên, không chắc của tác giả bài báo) | 2 ESP32 + MAX30105 + LSTM | Không commit trọng số, dữ liệu | **14,36 nhịp/phút** | Không ghi |
| [nickbild/csi_hr](https://github.com/nickbild/csi_hr) | 2 ESP32 thường + MAX30102 để lấy nhãn + LSTM | Không có | Không có; tác giả ghi có thể đo sai, chỉ để học | Không ghi |
| [libremelon/csi_stress_detector](https://github.com/libremelon/csi_stress_detector) | Nhánh từ csi_hr, nhãn từ Galaxy Watch 4 | Không có | Có mã tính sai số, không có kết quả; tên ghi "stress/lie" nhưng repo không có phần đó | Không ghi |
| [apoi1/csisensor](https://github.com/apoi1/csisensor) | ESP32-S3, lọc 0,8–2 Hz + FFT, khoảng 10 Hz | Không dùng học máy | Không có | MIT |
| [RuView](https://github.com/ruvnet/RuView) | ESP32-S3, pha CSI, tự tương quan | Có firmware dựng sẵn | Dự án tự ghi chưa kiểm chứng; [một người dùng báo gần như luôn sai](https://github.com/ruvnet/RuView/issues/37) | MIT |

Nhận xét của mình:

- Chênh lệch 0,5 so với 14 nhịp/phút cho thấy con số đẹp phụ thuộc rất mạnh vào cách thu và cách chia dữ liệu.
- Lọc dải 0,8–2 Hz rồi lấy đỉnh phổ **lúc nào cũng cho ra một con số**, kể cả khi đó chỉ là nhiễu hoặc hài của nhịp thở.
  (Mã của RuView có ghi chú từng bị kẹt ở khoảng 45 BPM vì lý do này.)
- Muốn biết số đúng hay sai thì phải có máy đo tham chiếu chạy song song, thử trên ngày/người không nằm trong dữ liệu
  huấn luyện, và so với cách đoán ngây thơ "luôn trả giá trị trung bình".
- Có một [bài ACM](https://dl.acm.org/doi/full/10.1145/3860551) theo đoạn trích tìm kiếm là chia theo người, đạt khoảng
  88–91 % "accuracy"; trang chặn (403) nên mình chưa đọc, không rõ con số đó đo cái gì.

## 3. Dự án đáng chú ý

| Dự án | Cho gì | Hợp bo của mình? | Ghi chú |
|---|---|---|---|
| [espressif/esp-csi](https://github.com/espressif/esp-csi), [esp-radar](https://components.espressif.com/components/espressif/esp-radar) | Chuyển động, có người | Cả hai | Chính hãng, Apache-2.0; cần cài ESP-IDF 5.4 trở lên. Ăng-ten ngoài tốt hơn ăng-ten in |
| [francescopace/espectre](https://github.com/francescopace/espectre) | Chuyển động, điểm chuyển động; Home Assistant, Arduino | Cả hai | Nhiều sao nhất trong nhóm dùng được; **GPLv3**; không đếm người, không đảm bảo phòng trống |
| [sgpcard/wifi-csi](https://github.com/sgpcard/wifi-csi) | Chuyển động, nhịp thở, hoạt động, té ngã, khoảng cách | Chỉ S3 | MIT; rất mới (1 commit, 6 sao); phần học máy phải tự huấn luyện. Không có nhịp tim |
| [RuView](https://github.com/ruvnet/RuView) | Quảng cáo nhiều nhất | Chỉ S3 làm nút thu, cần router; **không hỗ trợ ESP32 thường** | Đếm người chỉ là phỏng đoán theo chính README firmware. Firmware mở cổng HTTP 8032 cho cập nhật và tải mã WASM; mình chưa xác nhận có mật khẩu không |
| [gwiersma/wifi-sensing](https://github.com/gwiersma/wifi-sensing) | Có người, đếm, vị trí, tư thế, nhịp thở | Cần 3–4 bo | MIT; **mọi số độ chính xác là mô phỏng** (đếm đúng 2 người 40 %, tư thế 62 %). Nhịp tim chỉ từ radar mmWave gắn thêm |
| [ESP32-CSI-Tool](https://github.com/StevenMHernandez/ESP32-CSI-Tool) | Chỉ thu CSI thô | ESP32 thường | MIT; dùng ESP-IDF 4.3 cũ |
| [SenseFi](https://github.com/xyanchen/WiFi-CSI-Sensing-Benchmark) | Bộ đánh giá nhận dạng hoạt động, cử chỉ | Chỉ chạy trên máy tính | Dữ liệu không phải từ ESP32 |
| [WiFall](https://huggingface.co/datasets/RS2002/WiFall/blob/refs%2Fpr%2F1/README.md) | Dữ liệu té ngã, hành động (ESP32-S3) | Tham khảo | Mới thấy qua kết quả tìm kiếm |

## 4. Đề xuất

Giữ firmware đang chạy (đã đo được khoảng 100 gói CSI/s), làm thêm trên máy tính, không thay bằng RuView.

1. Đi thử có ghi giờ để biết phát hiện chuyển động đúng tới đâu.
2. Bảng nhiều chỉ số: mức chuyển động, có người, thời gian yên/động, mức trằn trọc, nhịp thở (thử nghiệm), chất lượng
   tín hiệu.
3. Nhịp tim: công cụ thu CSI **cùng lúc với máy đo tham chiếu** (dây đeo ngực hoặc đồng hồ phát nhịp tim chuẩn
   Bluetooth, hoặc MAX30102), thử cả FFT lẫn mô hình nhỏ, và chỉ hiện số kèm sai số đo được, luôn ghi "thử nghiệm".
4. Hoạt động và té ngã: thu dữ liệu có nhãn sau khi bước 1 ổn.

Nếu thứ cần nhất là nhịp tim dùng được: radar mmWave 60 GHz (đã ghi trong `../DE_XUAT.md`) là hướng đáng cân nhắc hơn
WiFi; hãng đó mình cũng chưa thấy công bố sai số.
