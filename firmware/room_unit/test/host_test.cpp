// Host test: checks the firmware protocol against the Python reference vectors.
//   g++ -std=c++17 -I../src host_test.cpp ../src/protocol.cpp -o host_test && ./host_test
#include <stdio.h>
#include <string.h>

#include "protocol.h"

static int failures = 0;
#define CHECK(cond)                                              \
  do {                                                           \
    if (!(cond)) { printf("FAIL %s:%d %s\n", __FILE__, __LINE__, #cond); failures++; } \
  } while (0)

static void hex(const uint8_t* p, size_t n, char* out) {
  for (size_t i = 0; i < n; i++) sprintf(out + 2 * i, "%02x", p[i]);
}

int main() {
  // RFC 4231-style sanity check for HMAC-SHA256
  {
    const char* key = "key";
    const char* msg = "The quick brown fox jumps over the lazy dog";
    uint8_t d[32]; char h[65];
    sr::hmac_sha256((const uint8_t*)key, 3, (const uint8_t*)msg, strlen(msg), d);
    hex(d, 32, h);
    CHECK(strcmp(h, "f7bc83f430538424b13298e6aa6fb143ef4d59a14946175997479dbc2d1a3cd8") == 0);
  }
  // Same vectors as server/tests/test_protocol.py
  uint8_t key[32];
  for (int i = 0; i < 32; i++) key[i] = i;
  const uint64_t START = 1767225600ULL;
  uint8_t seed[32]; char h[65];
  sr::session_seed(key, START, seed);
  hex(seed, 32, h);
  CHECK(strcmp(h, "560ea9b90c7fe1faf2d6efce673f74f7f7879071503702a214328904ea8b9e8b") == 0);

  uint64_t slots[6];
  CHECK(sr::slot_starts(seed, START, 3000, 6, slots));
  const uint64_t want_slots[6] = {1767226010, 1767226475, 1767226725, 1767227307, 1767227651, 1767228524};
  for (int k = 0; k < 6; k++) CHECK(slots[k] == want_slots[k]);

  const uint32_t want_tok[6] = {2899434724u, 2931277129u, 847902669u, 2782332450u, 4008666382u, 2234826051u};
  for (int k = 0; k < 6; k++) CHECK(sr::slot_token(seed, k) == want_tok[k]);

  CHECK(sr::tier2_code(seed, (uint32_t)((START + 125) / sr::TIER2_WINDOW)) == 1322067775u);
  CHECK(!sr::slot_starts(seed, START, 300, 6, slots));

  CHECK(sr::crc8((const uint8_t*)"123456789", 9) == 0xF4);
  uint8_t sym[sr::UFSK_SYMBOLS];
  sr::ufsk_symbols(0xA1B2C3D4, sym);
  const uint8_t want_sym[14] = {15, 0, 15, 0, 0xA, 1, 0xB, 2, 0xC, 3, 0xD, 4, 0, 0};
  uint8_t c = sr::crc8((const uint8_t*)"\xA1\xB2\xC3\xD4", 4);
  for (int i = 0; i < 12; i++) CHECK(sym[i] == want_sym[i]);
  CHECK(sym[12] == (c >> 4) && sym[13] == (c & 0xF));

  uint8_t adv[25];
  sr::ibeacon_payload(0xDEADBEEF, -59, adv);
  CHECK(adv[0] == 0x4C && adv[2] == 0x02 && adv[3] == 0x15 && adv[4] == 0x5f);
  CHECK(adv[20] == 0xDE && adv[21] == 0xAD && adv[22] == 0xBE && adv[23] == 0xEF && adv[24] == 0xC5);

  if (failures) { printf("%d failure(s)\n", failures); return 1; }
  printf("all firmware protocol checks passed\n");
  return 0;
}
