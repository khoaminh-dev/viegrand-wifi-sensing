// Hộp B - THU. Bo ESP32-S3-N16R8, cắm cổng USB đi qua chip USB-UART (CH340).
// Lấy CSI của đúng bộ phát rồi đẩy lên máy tính qua serial 921600 baud.
//
// Khung nhị phân (little-endian):
//   A5 5A C5 1A | ver u8 | type u8 | len u16 | payload[len] | crc16 u16
//   CRC-16/CCITT-FALSE tính từ ver tới hết payload.
//   type 1 (CSI): seq u32, rx_us u32, rssi i8, noise i8, channel u8, flags u8, csi_len u16, csi i8[csi_len]
// Dòng chữ bắt đầu bằng "#" nằm xen giữa các khung, mỗi giây một dòng thống kê.
//
// Máy tính gửi xuống 1 ký tự để đổi màu LED: C = đang hiệu chuẩn, E = yên, P = có chuyển động.
#include <WiFi.h>
#include <WiFiUdp.h>
#include <esp_wifi.h>
#include "protocol.h"
#include "wifi_secrets.h"   // danh sach mang: tao tu wifi_secrets.example.h, KHONG commit

static const uint32_t BAUD = 921600;
// LED RGB trên bo: bản S3 DevKitC dùng GPIO48 hoặc GPIO38 tùy đời. Chưa biết bo này dùng chân nào
// nên ghi cả hai. Lúc khởi động: GPIO48 chớp 2 lần, GPIO38 chớp 5 lần; đếm số chớp là biết.
static const uint8_t LED_PINS[2] = {48, 38};
static const uint16_t CSI_MAX = 384;

struct CsiItem {
  uint32_t seq;
  uint32_t rxUs;
  int8_t   rssi;
  int8_t   noise;
  uint8_t  channel;
  uint8_t  flags;     // bit0: 4 byte CSI đầu không hợp lệ, bit1: gói HT, bit2: 40 MHz
  uint16_t len;
  int8_t   csi[CSI_MAX];
};


// Thu lan luot cac mang trong KNOWN_WIFI (theo thu tu uu tien), mang nao dang co song thi vao. Mang mo: mat khau "".
static bool connectKnownWifi(uint32_t budgetMs) {
  const uint32_t t0 = millis();
  while (millis() - t0 < budgetMs) {
    const int found = WiFi.scanNetworks(false, false, false, 300);
    for (const KnownWifi &k : KNOWN_WIFI) {
      for (int j = 0; j < found; j++) {
        if (WiFi.SSID(j) != k.ssid) continue;
        WiFi.begin(k.ssid, k.pass[0] ? k.pass : nullptr);
        for (int i = 0; i < 20 && WiFi.status() != WL_CONNECTED; i++) delay(500);
        if (WiFi.status() == WL_CONNECTED) return true;
        WiFi.disconnect();
        break;
      }
    }
    WiFi.scanDelete();
    delay(500);
  }
  return false;
}
static QueueHandle_t g_queue;
static WiFiUDP g_udp;
static volatile uint32_t g_other = 0, g_noMagic = 0, g_queueDrop = 0;

#define CHECK(x) check((x), #x)
static void check(esp_err_t err, const char *what) {
  if (err == ESP_OK) return;
  Serial.printf("# LOI %s: %s. Khoi dong lai sau 3 s.\n", what, esp_err_to_name(err));
  delay(3000);
  ESP.restart();
}

// Chạy trong task WiFi: chỉ lọc, chép rồi đẩy vào hàng đợi.
static void onCsi(void *, wifi_csi_info_t *info) {
  if (!info || !info->buf) return;
  if (memcmp(info->mac, VG_TX_MAC, 6) != 0) {
    g_other = g_other + 1;
    return;
  }
  const uint8_t *beacon = nullptr;
  if (info->payload) {
    for (int i = 0; i + (int)sizeof(VgBeacon) <= (int)info->payload_len && i < 48; i++) {
      if (memcmp(info->payload + i, VG_MAGIC, sizeof(VG_MAGIC)) == 0) {
        beacon = info->payload + i;
        break;
      }
    }
  }
  if (!beacon) {
    g_noMagic = g_noMagic + 1;
    return;
  }
  static CsiItem item;
  VgBeacon b;
  memcpy(&b, beacon, sizeof(b));
  item.seq = b.seq;
  item.rxUs = info->rx_ctrl.timestamp;
  item.rssi = info->rx_ctrl.rssi;
  item.noise = info->rx_ctrl.noise_floor;
  item.channel = info->rx_ctrl.channel;
  item.flags = (info->first_word_invalid ? 1 : 0) | (info->rx_ctrl.sig_mode ? 2 : 0) |
               (info->rx_ctrl.cwb ? 4 : 0);
  item.len = info->len > CSI_MAX ? CSI_MAX : info->len;
  memcpy(item.csi, info->buf, item.len);
  if (xQueueSend(g_queue, &item, 0) != pdTRUE) g_queueDrop = g_queueDrop + 1;
}

static uint16_t crc16(const uint8_t *p, size_t n) {
  uint16_t crc = 0xFFFF;
  while (n--) {
    crc ^= (uint16_t)(*p++) << 8;
    for (int i = 0; i < 8; i++) crc = (crc & 0x8000) ? (crc << 1) ^ 0x1021 : crc << 1;
  }
  return crc;
}

static void sendFrame(const CsiItem &item) {
  static uint8_t out[8 + 14 + CSI_MAX + 2];
  const uint16_t len = 14 + item.len;
  uint8_t *p = out;
  *p++ = 0xA5; *p++ = 0x5A; *p++ = 0xC5; *p++ = 0x1A;
  *p++ = 1;  // ver
  *p++ = 1;  // type CSI
  memcpy(p, &len, 2);        p += 2;
  memcpy(p, &item.seq, 4);   p += 4;
  memcpy(p, &item.rxUs, 4);  p += 4;
  *p++ = (uint8_t)item.rssi;
  *p++ = (uint8_t)item.noise;
  *p++ = item.channel;
  *p++ = item.flags;
  memcpy(p, &item.len, 2);   p += 2;
  memcpy(p, item.csi, item.len); p += item.len;
  const uint16_t crc = crc16(out + 4, 4 + len);
  memcpy(p, &crc, 2);        p += 2;
  Serial.write(out, p - out);  // van ghi ra USB nhu cu (cam day thi monitor.py / dashboard.py van chay)
  // Khong day: moi khung CSI la mot goi UDP broadcast trong mang hotspot, may tinh nghe cong VG_UDP_PORT.
  if (WiFi.status() == WL_CONNECTED && g_udp.beginPacket(WiFi.broadcastIP(), VG_UDP_PORT)) {
    g_udp.write(out, p - out);
    g_udp.endPacket();
  }
}

static void ledColor(uint8_t r, uint8_t g, uint8_t b) {
  static uint32_t last = 0xFFFFFFFF;
  const uint32_t v = ((uint32_t)r << 16) | ((uint32_t)g << 8) | b;
  if (v == last) return;
  last = v;
  for (uint8_t pin : LED_PINS) rgbLedWrite(pin, r, g, b);
}

static void ledBootTest() {
  const int blinks[2] = {2, 5};
  for (int k = 0; k < 2; k++) {
    for (int i = 0; i < blinks[k]; i++) {
      rgbLedWrite(LED_PINS[k], 40, 40, 40);
      delay(200);
      rgbLedWrite(LED_PINS[k], 0, 0, 0);
      delay(200);
    }
    delay(700);
  }
}

void setup() {
  Serial.setTxBufferSize(8192);
  Serial.begin(BAUD);
  delay(200);
  ledBootTest();

  g_queue = xQueueCreate(48, sizeof(CsiItem));
  if (!g_queue) check(ESP_ERR_NO_MEM, "xQueueCreate");

  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  CHECK(esp_wifi_set_ps(WIFI_PS_NONE));
  CHECK(esp_wifi_set_bandwidth(WIFI_IF_STA, WIFI_BW_HT20));
  // Vao hotspot; bo phat vao cung hotspot nen hai bo tu dung chung kenh.
  WiFi.setAutoReconnect(true);
  connectKnownWifi(20000);   // toi da 20 giay
  if (WiFi.status() != WL_CONNECTED) {
    // Khong co hotspot: chay nhu ban cu tren kenh co dinh, chi gui qua cap USB.
    Serial.println("# Khong vao duoc WiFi, chay kenh co dinh (che do cam day).");
    WiFi.setAutoReconnect(false);
    WiFi.disconnect();
    delay(200);
    CHECK(esp_wifi_set_channel(VG_CHANNEL, WIFI_SECOND_CHAN_NONE));
  }

  wifi_promiscuous_filter_t filter = {};
  filter.filter_mask = WIFI_PROMIS_FILTER_MASK_MGMT;  // ESP-NOW là khung quản lý (action)
  CHECK(esp_wifi_set_promiscuous_filter(&filter));
  CHECK(esp_wifi_set_promiscuous(true));

  wifi_csi_config_t cfg = {};
  cfg.lltf_en = true;
  cfg.htltf_en = true;
  cfg.stbc_htltf2_en = false;
  cfg.ltf_merge_en = false;
  cfg.channel_filter_en = false;
  cfg.manu_scale = false;
  cfg.dump_ack_en = false;
  CHECK(esp_wifi_set_csi_config(&cfg));
  CHECK(esp_wifi_set_csi_rx_cb(onCsi, nullptr));
  CHECK(esp_wifi_set_csi(true));

  Serial.printf("# VieGrand CSI RX: kenh %d, IP %s, UDP %d, chi nhan tu %02X:%02X:%02X:%02X:%02X:%02X\n", WiFi.channel(), WiFi.localIP().toString().c_str(), VG_UDP_PORT,
                VG_TX_MAC[0], VG_TX_MAC[1], VG_TX_MAC[2], VG_TX_MAC[3], VG_TX_MAC[4], VG_TX_MAC[5]);
}

void loop() {
  static CsiItem item;
  static uint32_t count = 0, lost = 0, lastSeq = 0, lastStat = millis(), lastCsiMs = 0;
  static uint32_t lastCmdMs = 0;
  static bool haveSeq = false;
  static char cmd = 0;
  static int8_t rssi = 0;
  static uint16_t csiLen = 0;

  if (xQueueReceive(g_queue, &item, pdMS_TO_TICKS(20)) == pdTRUE) {
    if (haveSeq) {
      const uint32_t gap = item.seq - lastSeq;
      if (gap > 1 && gap < 100000) lost += gap - 1;  // gap rất lớn = bộ phát vừa khởi động lại
    }
    haveSeq = true;
    lastSeq = item.seq;
    count++;
    rssi = item.rssi;
    csiLen = item.len;
    lastCsiMs = millis();
    sendFrame(item);
  }

  while (Serial.available()) {
    const char c = Serial.read();
    if (c == 'C' || c == 'E' || c == 'P') {
      cmd = c;
      lastCmdMs = millis();
    }
  }

  const uint32_t now = millis();
  const bool receiving = lastCsiMs && now - lastCsiMs < 1000;
  if (!receiving) ledColor((now / 500) % 2 ? 20 : 0, 0, (now / 500) % 2 ? 20 : 0);  // tím nháy: mất bộ phát
  else if (cmd && now - lastCmdMs < 3000) {
    if (cmd == 'C') ledColor(30, 20, 0);        // vàng: đang hiệu chuẩn
    else if (cmd == 'P') ledColor(40, 0, 0);    // đỏ: có chuyển động
    else ledColor(0, 25, 0);                    // xanh lá: yên
  } else ledColor(0, 0, 15);                    // xanh dương: đang thu, máy tính chưa điều khiển

  if (now - lastStat >= 1000) {
    const float dt = (now - lastStat) / 1000.0f;
    const char shownCmd = (cmd && now - lastCmdMs < 3000) ? cmd : '-';
    Serial.printf("# csi=%.1f/s mat=%lu rssi=%d len=%u nguon_khac=%lu khong_ma=%lu day_hang_doi=%lu lenh_led=%c heap=%lu\n",
                  count / dt, (unsigned long)lost, rssi, csiLen, (unsigned long)g_other,
                  (unsigned long)g_noMagic, (unsigned long)g_queueDrop, shownCmd,
                  (unsigned long)ESP.getFreeHeap());
    count = 0;
    lost = 0;
    lastStat = now;
  }
}
