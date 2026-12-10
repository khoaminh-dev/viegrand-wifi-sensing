// Sao chep thanh wifi_secrets.h (file do bi git bo qua) roi dien cac mang co the dung, mang uu tien dung dau.
// Hai bo (phat va thu) phai co CUNG danh sach, CUNG thu tu. Mang khong mat khau: de "".
#pragma once
struct KnownWifi { const char *ssid; const char *pass; };
static const KnownWifi KNOWN_WIFI[] = {
  {"ten-hotspot", "mat-khau-hotspot"},
  {"Studio 1", ""},
};
