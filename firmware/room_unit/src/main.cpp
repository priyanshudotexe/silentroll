// SilentRoll room unit (ESP32).
//  Tier 1: at each secret random slot, advertise an iBeacon whose major/minor is the slot token.
//          Silent between slots, so phones see a fresh "enter" event per slot.
//  Tier 2: while the server says a phone is verifying, play the rotating ultrasonic code.
#include <Arduino.h>
#include <ArduinoJson.h>
#include <HTTPClient.h>
#include <NimBLEDevice.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <time.h>

#if __has_include("room_config.h")
#include "room_config.h"
#else
#warning "src/room_config.h missing: building with room_config.example.h placeholders"
#include "room_config.example.h"
#endif

#include "protocol.h"
#include "ultrasound.h"

namespace {

struct Session {
  uint64_t start;
  uint32_t duration;
  int n_slots;
  uint8_t seed[32];
  uint64_t slots[sr::MAX_SLOTS];
  uint32_t tokens[sr::MAX_SLOTS];
};

constexpr int MAX_SESSIONS = 12;
Session sessions[MAX_SESSIONS];
int n_sessions = 0;
uint8_t room_key[32];

NimBLEAdvertising* adv = nullptr;
bool advertising = false;
uint32_t adv_token = 0;

uint32_t last_schedule_ms = 0;
bool have_schedule = false;
uint32_t last_tier2_poll_ms = 0;
bool tier2_active = false;

bool parse_hex(const char* hex, uint8_t* out, size_t n) {
  if (strlen(hex) != 2 * n) return false;
  for (size_t i = 0; i < n; i++) {
    char b[3] = {hex[2 * i], hex[2 * i + 1], 0};
    char* end;
    out[i] = (uint8_t)strtoul(b, &end, 16);
    if (*end) return false;
  }
  return true;
}

uint64_t now_s() {
  time_t t = time(nullptr);
  return t > 1700000000 ? (uint64_t)t : 0;  // 0 = clock not synced yet
}

bool http_get(const String& path, JsonDocument& doc) {
  if (WiFi.status() != WL_CONNECTED) return false;
  HTTPClient http;
  WiFiClientSecure tls;
  String url = String(SERVER_URL) + path;
  bool ok;
  if (url.startsWith("https://")) {
    if (strlen(SERVER_CA_CERT)) tls.setCACert(SERVER_CA_CERT); else tls.setInsecure();
    ok = http.begin(tls, url);
  } else {
    ok = http.begin(url);
  }
  if (!ok) return false;
  http.addHeader("X-Room-Token", ROOM_TOKEN);
  http.setTimeout(4000);
  int code = http.GET();
  bool good = false;
  if (code == 200) good = !deserializeJson(doc, http.getStream());
  else Serial.printf("GET %s -> %d\n", path.c_str(), code);
  http.end();
  return good;
}

void fetch_schedule() {
  JsonDocument doc;
  if (!http_get(String("/api/rooms/") + ROOM_ID + "/schedule", doc)) return;
  int n = 0;
  for (JsonObject s : doc["sessions"].as<JsonArray>()) {
    if (n >= MAX_SESSIONS) break;
    Session& x = sessions[n];
    x.start = s["start"].as<uint64_t>();
    x.duration = s["duration"].as<uint32_t>();
    x.n_slots = s["n_slots"].as<int>();
    sr::session_seed(room_key, x.start, x.seed);
    if (!sr::slot_starts(x.seed, x.start, x.duration, x.n_slots, x.slots)) continue;
    for (int k = 0; k < x.n_slots; k++) x.tokens[k] = sr::slot_token(x.seed, k);
    n++;
  }
  n_sessions = n;
  have_schedule = true;
  Serial.printf("schedule: %d session(s)\n", n_sessions);
  for (int i = 0; i < n_sessions; i++)
    for (int k = 0; k < sessions[i].n_slots; k++)
      Serial.printf("  session %llu slot %d at %llu\n", sessions[i].start, k, sessions[i].slots[k]);
}

void ble_set(bool on, uint32_t token) {
  if (on && advertising && token == adv_token) return;
  if (!on && !advertising) return;
  adv->stop();
  advertising = false;
  if (!on) {
    Serial.println("BLE: off");
    return;
  }
  uint8_t m[25];
  sr::ibeacon_payload(token, MEASURED_POWER, m);
  NimBLEAdvertisementData d;
  d.setFlags(0x04);  // BR/EDR not supported, non-discoverable beacon
  d.setManufacturerData(std::string((const char*)m, sizeof m));
  adv->setAdvertisementData(d);
  adv->setScanResponse(false);
  adv->setAdvertisementType(BLE_GAP_CONN_MODE_NON);
  adv->setMinInterval(160);  // 100 ms
  adv->setMaxInterval(160);
  adv->start();
  advertising = true;
  adv_token = token;
  Serial.printf("BLE: slot token %08lx\n", (unsigned long)token);
}

const Session* current_session(uint64_t t) {
  for (int i = 0; i < n_sessions; i++)
    if (sessions[i].start <= t && t < sessions[i].start + sessions[i].duration) return &sessions[i];
  return nullptr;
}

}  // namespace

void setup() {
  Serial.begin(115200);
  pinMode(PIN_STATUS_LED, OUTPUT);
  if (!parse_hex(ROOM_KEY_HEX, room_key, 32)) {
    Serial.println("ROOM_KEY_HEX must be 64 hex characters. Halting.");
    while (true) { digitalWrite(PIN_STATUS_LED, !digitalRead(PIN_STATUS_LED)); delay(100); }
  }
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  configTime(0, 0, "pool.ntp.org", "time.google.com");

  NimBLEDevice::init("SilentRoll");
  NimBLEDevice::setPower(BLE_TX_POWER);
  adv = NimBLEDevice::getAdvertising();

  us::begin(PIN_I2S_BCLK, PIN_I2S_LRC, PIN_I2S_DOUT, US_AMPLITUDE);
  Serial.println("SilentRoll room unit " ROOM_ID " started");
}

void loop() {
  const uint32_t ms = millis();
  const uint64_t t = now_s();
  if (!t) {  // wait for NTP
    digitalWrite(PIN_STATUS_LED, (ms / 500) % 2);
    delay(100);
    return;
  }

  if (!have_schedule || ms - last_schedule_ms > 10UL * 60 * 1000) {
    last_schedule_ms = ms;
    fetch_schedule();
  }

  // Tier 1: beacon on only inside a slot window.
  bool in_slot = false;
  uint32_t token = 0;
  for (int i = 0; i < n_sessions && !in_slot; i++)
    for (int k = 0; k < sessions[i].n_slots; k++)
      if (sessions[i].slots[k] <= t && t < sessions[i].slots[k] + sr::SLOT_LEN) {
        in_slot = true;
        token = sessions[i].tokens[k];
        break;
      }
  ble_set(in_slot, token);

  // Tier 2: ask the server every 3 s during class whether a phone is verifying.
  const Session* s = current_session(t);
  if (s && ms - last_tier2_poll_ms > 3000) {
    last_tier2_poll_ms = ms;
    JsonDocument doc;
    if (http_get(String("/api/rooms/") + ROOM_ID + "/tier2", doc)) tier2_active = doc["active"] | false;
  } else if (!s) {
    tier2_active = false;
  }

  digitalWrite(PIN_STATUS_LED, in_slot || tier2_active);
  if (s && tier2_active) {
    us::play_frame(sr::tier2_code(s->seed, (uint32_t)(now_s() / sr::TIER2_WINDOW)));
  } else {
    delay(200);
  }
}
