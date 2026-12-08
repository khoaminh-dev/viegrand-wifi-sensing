// Shared between tx_esp32 and rx_esp32s3. Keep both copies identical.
#pragma once
#include <stdint.h>

#define VG_CHANNEL      11    // 2.4 GHz channel used by both boards
#define VG_TX_RATE_HZ   100   // beacons per second

// Locally administered MAC the transmitter takes; the receiver accepts CSI from this address only.
static const uint8_t VG_TX_MAC[6] = {0x1A, 0x56, 0x47, 0x00, 0x00, 0x01};

static const char VG_MAGIC[4] = {'V', 'G', 'C', 'S'};

struct __attribute__((packed)) VgBeacon {
  char     magic[4];
  uint32_t seq;
  uint32_t uptime_ms;
};
