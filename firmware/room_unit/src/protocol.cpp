#include "protocol.h"

#include <string.h>

namespace sr {

const uint8_t BEACON_UUID[16] = {0x5f, 0x1c, 0x0a, 0x8e, 0x3b, 0x7d, 0x4c, 0x2a,
                                 0x9e, 0x61, 0x7a, 0x4d, 0x2b, 0x8c, 0x9e, 0x10};

// ---------------------------------------------------------------- SHA-256
namespace {

const uint32_t K[64] = {
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2};

inline uint32_t rotr(uint32_t x, int n) { return (x >> n) | (x << (32 - n)); }

struct Sha256 {
  uint32_t h[8];
  uint8_t buf[64];
  size_t buf_len;
  uint64_t total;

  Sha256() {
    const uint32_t init[8] = {0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
                              0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19};
    memcpy(h, init, sizeof h);
    buf_len = 0;
    total = 0;
  }

  void block(const uint8_t* p) {
    uint32_t w[64];
    for (int i = 0; i < 16; i++)
      w[i] = (uint32_t)p[4 * i] << 24 | (uint32_t)p[4 * i + 1] << 16 | (uint32_t)p[4 * i + 2] << 8 | p[4 * i + 3];
    for (int i = 16; i < 64; i++) {
      uint32_t s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >> 3);
      uint32_t s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >> 10);
      w[i] = w[i - 16] + s0 + w[i - 7] + s1;
    }
    uint32_t a = h[0], b = h[1], c = h[2], d = h[3], e = h[4], f = h[5], g = h[6], hh = h[7];
    for (int i = 0; i < 64; i++) {
      uint32_t S1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
      uint32_t ch = (e & f) ^ (~e & g);
      uint32_t t1 = hh + S1 + ch + K[i] + w[i];
      uint32_t S0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
      uint32_t mj = (a & b) ^ (a & c) ^ (b & c);
      uint32_t t2 = S0 + mj;
      hh = g; g = f; f = e; e = d + t1; d = c; c = b; b = a; a = t1 + t2;
    }
    h[0] += a; h[1] += b; h[2] += c; h[3] += d; h[4] += e; h[5] += f; h[6] += g; h[7] += hh;
  }

  void update(const uint8_t* p, size_t n) {
    total += n;
    while (n) {
      size_t take = 64 - buf_len;
      if (take > n) take = n;
      memcpy(buf + buf_len, p, take);
      buf_len += take; p += take; n -= take;
      if (buf_len == 64) { block(buf); buf_len = 0; }
    }
  }

  void final(uint8_t out[32]) {
    uint64_t bits = total * 8;
    uint8_t pad = 0x80;
    update(&pad, 1);
    uint8_t zero = 0;
    while (buf_len != 56) update(&zero, 1);
    uint8_t len[8];
    for (int i = 0; i < 8; i++) len[i] = (uint8_t)(bits >> (56 - 8 * i));
    update(len, 8);
    for (int i = 0; i < 8; i++) {
      out[4 * i] = h[i] >> 24; out[4 * i + 1] = h[i] >> 16; out[4 * i + 2] = h[i] >> 8; out[4 * i + 3] = h[i];
    }
  }
};

uint32_t be32(const uint8_t* p) {
  return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3];
}

uint32_t hmac_u32(const uint8_t seed[32], const uint8_t* msg, size_t len) {
  uint8_t d[32];
  hmac_sha256(seed, 32, msg, len, d);
  return be32(d);
}

}  // namespace

void hmac_sha256(const uint8_t* key, size_t key_len, const uint8_t* msg, size_t msg_len,
                 uint8_t out[32]) {
  uint8_t k[64] = {0};
  if (key_len > 64) {
    Sha256 s; s.update(key, key_len); s.final(k);
  } else {
    memcpy(k, key, key_len);
  }
  uint8_t ipad[64], opad[64];
  for (int i = 0; i < 64; i++) { ipad[i] = k[i] ^ 0x36; opad[i] = k[i] ^ 0x5c; }
  uint8_t inner[32];
  Sha256 a; a.update(ipad, 64); a.update(msg, msg_len); a.final(inner);
  Sha256 b; b.update(opad, 64); b.update(inner, 32); b.final(out);
}

void session_seed(const uint8_t room_key[32], uint64_t session_start, uint8_t seed[32]) {
  uint8_t msg[12] = {'S', 'E', 'E', 'D'};
  for (int i = 0; i < 8; i++) msg[4 + i] = (uint8_t)(session_start >> (56 - 8 * i));
  hmac_sha256(room_key, 32, msg, sizeof msg, seed);
}

bool slot_starts(const uint8_t seed[32], uint64_t session_start, uint32_t duration,
                 int n_slots, uint64_t* out) {
  if (n_slots <= 0 || n_slots > MAX_SLOTS) return false;
  uint32_t seg = duration / n_slots;
  if (seg < SLOT_LEN) return false;
  uint32_t span = seg - SLOT_LEN;
  for (int k = 0; k < n_slots; k++) {
    uint8_t msg[5] = {'S', 'L', 'O', 'T', (uint8_t)k};
    uint32_t r = hmac_u32(seed, msg, sizeof msg);
    out[k] = session_start + (uint64_t)k * seg + r % (span + 1);
  }
  return true;
}

uint32_t slot_token(const uint8_t seed[32], int k) {
  uint8_t msg[4] = {'T', 'O', 'K', (uint8_t)k};
  return hmac_u32(seed, msg, sizeof msg);
}

uint32_t tier2_code(const uint8_t seed[32], uint32_t window) {
  uint8_t msg[8] = {'C', 'H', 'A', 'L', (uint8_t)(window >> 24), (uint8_t)(window >> 16),
                    (uint8_t)(window >> 8), (uint8_t)window};
  return hmac_u32(seed, msg, sizeof msg);
}

void ibeacon_payload(uint32_t token, int8_t measured_power, uint8_t out[25]) {
  out[0] = 0x4C; out[1] = 0x00;  // Apple company id, little endian
  out[2] = 0x02; out[3] = 0x15;  // iBeacon type, length 21
  memcpy(out + 4, BEACON_UUID, 16);
  out[20] = token >> 24; out[21] = token >> 16;  // major
  out[22] = token >> 8;  out[23] = token;        // minor
  out[24] = (uint8_t)measured_power;
}

uint8_t crc8(const uint8_t* data, size_t len) {
  uint8_t crc = 0;
  for (size_t i = 0; i < len; i++) {
    crc ^= data[i];
    for (int b = 0; b < 8; b++) crc = (crc & 0x80) ? (uint8_t)((crc << 1) ^ 0x07) : (uint8_t)(crc << 1);
  }
  return crc;
}

void ufsk_symbols(uint32_t code, uint8_t out[UFSK_SYMBOLS]) {
  uint8_t data[5] = {(uint8_t)(code >> 24), (uint8_t)(code >> 16), (uint8_t)(code >> 8), (uint8_t)code, 0};
  data[4] = crc8(data, 4);
  out[0] = 15; out[1] = 0; out[2] = 15; out[3] = 0;
  for (int i = 0; i < 5; i++) { out[4 + 2 * i] = data[i] >> 4; out[5 + 2 * i] = data[i] & 0x0F; }
}

}  // namespace sr
