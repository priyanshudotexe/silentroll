// Copy to room_config.h and fill in. room_config.h is git-ignored: it holds the room secret.
#pragma once

#define WIFI_SSID      "your-wifi"
#define WIFI_PASSWORD  "your-password"

// Base URL of the SilentRoll server, no trailing slash. http:// is fine on a closed LAN
// for testing; use https:// in production (see SERVER_CA_CERT below).
#define SERVER_URL     "http://192.168.1.50:8000"

// From POST /admin/rooms on the server.
#define ROOM_ID        "LH-101"
#define ROOM_TOKEN     "paste api_token here"
#define ROOM_KEY_HEX   "paste 64-hex-char key_hex here"

// Optional PEM root certificate for https. Leave empty to skip certificate checks
// (testing only).
#define SERVER_CA_CERT ""

// BLE transmit power. Lower = less leakage into corridors and neighbouring rooms.
// One of ESP_PWR_LVL_N12, N9, N6, N3, N0, P3, P6, P9.
#define BLE_TX_POWER   ESP_PWR_LVL_N12
// RSSI at 1 m, measured with your enclosure; only informational for iBeacon.
#define MEASURED_POWER (-70)

// I2S amplifier (MAX98357A) pins and ultrasound loudness (0..1). Start low.
#define PIN_I2S_BCLK   26
#define PIN_I2S_LRC    25
#define PIN_I2S_DOUT   22
#define US_AMPLITUDE   0.25f

#define PIN_STATUS_LED 2
