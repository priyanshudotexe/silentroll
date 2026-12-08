// Near-ultrasonic UFSK transmitter over I2S (e.g. MAX98357A amp + piezo/dome tweeter).
#pragma once
#include <stdint.h>

namespace us {
void begin(int pin_bclk, int pin_lrc, int pin_dout, float amplitude);
// Plays one frame (0.8 s incl. trailing gap) carrying the 32-bit code. Blocking.
void play_frame(uint32_t code);
}  // namespace us
