// SilentRoll protocol for the room unit. Mirrors server/silentroll/protocol.py.
// Portable C++ (no Arduino headers) so it can be unit-tested on a PC: see test/host_test.cpp.
#pragma once
#include <stddef.h>
#include <stdint.h>

namespace sr {

constexpr uint32_t SLOT_LEN = 60;
constexpr uint32_t TIER2_WINDOW = 10;
constexpr int MAX_SLOTS = 16;

// 16-byte iBeacon proximity UUID: 5f1c0a8e-3b7d-4c2a-9e61-7a4d2b8c9e10
extern const uint8_t BEACON_UUID[16];

void hmac_sha256(const uint8_t* key, size_t key_len, const uint8_t* msg, size_t msg_len,
                 uint8_t out[32]);

void session_seed(const uint8_t room_key[32], uint64_t session_start, uint8_t seed[32]);

// Fills out[0..n_slots). Returns false if the session is too short.
bool slot_starts(const uint8_t seed[32], uint64_t session_start, uint32_t duration,
                 int n_slots, uint64_t* out);

uint32_t slot_token(const uint8_t seed[32], int k);
uint32_t tier2_code(const uint8_t seed[32], uint32_t window);

// iBeacon manufacturer data (25 bytes incl. Apple company id 0x004C).
void ibeacon_payload(uint32_t token, int8_t measured_power, uint8_t out[25]);

// UFSK framing (see server/silentroll/ufsk.py): preamble + 10 nibbles.
constexpr int UFSK_SYMBOLS = 14;
uint8_t crc8(const uint8_t* data, size_t len);
void ufsk_symbols(uint32_t code, uint8_t out[UFSK_SYMBOLS]);

}  // namespace sr
