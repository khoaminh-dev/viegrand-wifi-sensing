// Hộp A - PHÁT. Bo ESP32 (ESP32-S 38 chân).
// Gửi gói ESP-NOW broadcast đều đặn ở chế độ HT20 MCS0 (OFDM, nên bên thu đo được CSI).
#include <WiFi.h>
#include <esp_wifi.h>
#include <esp_now.h>
#include <esp_timer.h>
#include "protocol.h"
#include "wifi_secrets.h"   // danh sach mang: tao tu wifi_secrets.example.h, KHONG commit

static const int LED_PIN = 2;  // LED xanh trên nhiều bo ESP32; chưa xác nhận trên bo này
static const uint8_t BROADCAST[6] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};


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
static volatile uint32_t g_seq = 0, g_ok = 0, g_fail = 0, g_queueErr = 0;

#define CHECK(x) check((x), #x)
static void check(esp_err_t err, const char *what) {
  if (err == ESP_OK) return;
  Serial.printf("LOI %s: %s. Khoi dong lai sau 3 s.\n", what, esp_err_to_name(err));
  delay(3000);
  ESP.restart();
}

static void onSent(const esp_now_send_info_t *, esp_now_send_status_t status) {
  if (status == ESP_NOW_SEND_SUCCESS) g_ok = g_ok + 1;
  else g_fail = g_fail + 1;
}

static void sendTick(void *) {
  VgBeacon b;
  memcpy(b.magic, VG_MAGIC, sizeof(b.magic));
  b.seq = g_seq;
  g_seq = g_seq + 1;
  b.uptime_ms = millis();
  if (esp_now_send(BROADCAST, (const uint8_t *)&b, sizeof(b)) != ESP_OK) g_queueErr = g_queueErr + 1;
}

void setup() {
  Serial.begin(115200);
  pinMode(LED_PIN, OUTPUT);
  delay(200);

  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  CHECK(esp_wifi_set_ps(WIFI_PS_NONE));
  CHECK(esp_wifi_set_bandwidth(WIFI_IF_STA, WIFI_BW_HT20));
  CHECK(esp_wifi_set_mac(WIFI_IF_STA, VG_TX_MAC));
  // Vao cung mang voi bo thu: ca hai tu dung chung kenh cua hotspot.
  connectKnownWifi(20000);   // toi da 20 giay
  if (WiFi.status() != WL_CONNECTED) {
    // Khong co hotspot (vd. mai khong co WiFi): chay nhu ban cu tren kenh co dinh de dung voi bo thu cam day.
    Serial.println("Khong vao duoc WiFi, chay kenh co dinh (che do cam day).");
    WiFi.setAutoReconnect(false);
    WiFi.disconnect();
    delay(200);
    CHECK(esp_wifi_set_channel(VG_CHANNEL, WIFI_SECOND_CHAN_NONE));
  }

  CHECK(esp_now_init());
  CHECK(esp_now_register_send_cb(onSent));
  esp_now_peer_info_t peer = {};
  memcpy(peer.peer_addr, BROADCAST, 6);
  peer.channel = 0;  // 0 = kenh hien tai
  peer.ifidx = WIFI_IF_STA;
  peer.encrypt = false;
  CHECK(esp_now_add_peer(&peer));
  // Mặc định ESP-NOW broadcast đi ở 1 Mbps (802.11b), kiểu gói này không cho CSI.
  esp_now_rate_config_t rate = {};
  rate.phymode = WIFI_PHY_MODE_HT20;
  rate.rate = WIFI_PHY_RATE_MCS0_LGI;
  CHECK(esp_now_set_peer_rate_config(BROADCAST, &rate));

  static esp_timer_handle_t timer;
  esp_timer_create_args_t args = {};
  args.callback = sendTick;
  args.name = "csi_tx";
  CHECK(esp_timer_create(&args, &timer));
  CHECK(esp_timer_start_periodic(timer, 1000000 / VG_TX_RATE_HZ));

  uint8_t mac[6];  // đọc từ driver: WiFi.macAddress() vẫn trả MAC gốc sau khi đổi
  CHECK(esp_wifi_get_mac(WIFI_IF_STA, mac));
  Serial.printf("VieGrand CSI TX: kenh %d, %d goi/s, MAC %02X:%02X:%02X:%02X:%02X:%02X\n", WiFi.channel(),
                VG_TX_RATE_HZ, mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
}

void loop() {
  static uint32_t lastOk = 0, lastMs = millis();
  static bool led = false;
  delay(1000);
  uint32_t now = millis(), ok = g_ok;
  float rate = (ok - lastOk) * 1000.0f / (now - lastMs);
  lastOk = ok;
  lastMs = now;
  led = !led;
  digitalWrite(LED_PIN, led);
  Serial.printf("TX seq=%lu gui_duoc=%.1f/s loi_gui=%lu loi_hang_doi=%lu\n",
                (unsigned long)g_seq, rate, (unsigned long)g_fail, (unsigned long)g_queueErr);
}
