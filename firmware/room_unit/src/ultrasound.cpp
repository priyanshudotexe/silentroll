#include "ultrasound.h"

#include <Arduino.h>
#include <driver/i2s.h>
#include <math.h>

#include "protocol.h"

namespace us {
namespace {
constexpr int FS = 48000;
constexpr int SYMBOL = FS * 50 / 1000;  // 50 ms
constexpr int RAMP = FS * 4 / 1000;     // 4 ms raised cosine
constexpr int GAP = FS * 100 / 1000;    // 100 ms silence
constexpr int CHUNK = 240;
constexpr i2s_port_t PORT = I2S_NUM_0;
float amp = 0.3f;
int16_t buf[CHUNK * 2];  // stereo frames

void write_frames(int n) {
  size_t written;
  i2s_write(PORT, buf, n * 2 * sizeof(int16_t), &written, portMAX_DELAY);
}

void tone(float freq) {
  const float w = 2.0f * (float)M_PI * freq / FS;
  for (int i = 0; i < SYMBOL; i += CHUNK) {
    int n = min(CHUNK, SYMBOL - i);
    for (int j = 0; j < n; j++) {
      int s = i + j;
      float env = 1.0f;
      if (s < RAMP) env = 0.5f - 0.5f * cosf((float)M_PI * s / RAMP);
      else if (s >= SYMBOL - RAMP) env = 0.5f - 0.5f * cosf((float)M_PI * (SYMBOL - 1 - s) / RAMP);
      int16_t v = (int16_t)(amp * env * 32767.0f * sinf(w * s));
      buf[2 * j] = v;
      buf[2 * j + 1] = v;
    }
    write_frames(n);
  }
}

void silence(int samples) {
  memset(buf, 0, sizeof buf);
  for (int i = 0; i < samples; i += CHUNK) write_frames(min(CHUNK, samples - i));
}
}  // namespace

void begin(int pin_bclk, int pin_lrc, int pin_dout, float amplitude) {
  amp = amplitude;
  i2s_config_t cfg = {};
  cfg.mode = (i2s_mode_t)(I2S_MODE_MASTER | I2S_MODE_TX);
  cfg.sample_rate = FS;
  cfg.bits_per_sample = I2S_BITS_PER_SAMPLE_16BIT;
  cfg.channel_format = I2S_CHANNEL_FMT_RIGHT_LEFT;
  cfg.communication_format = I2S_COMM_FORMAT_STAND_I2S;
  cfg.dma_buf_count = 8;
  cfg.dma_buf_len = 256;
  cfg.use_apll = true;
  cfg.tx_desc_auto_clear = true;
  i2s_driver_install(PORT, &cfg, 0, nullptr);
  i2s_pin_config_t pins = {};
  pins.mck_io_num = I2S_PIN_NO_CHANGE;
  pins.bck_io_num = pin_bclk;
  pins.ws_io_num = pin_lrc;
  pins.data_out_num = pin_dout;
  pins.data_in_num = I2S_PIN_NO_CHANGE;
  i2s_set_pin(PORT, &pins);
  i2s_zero_dma_buffer(PORT);
}

void play_frame(uint32_t code) {
  uint8_t sym[sr::UFSK_SYMBOLS];
  sr::ufsk_symbols(code, sym);
  for (int i = 0; i < sr::UFSK_SYMBOLS; i++) tone(18000.0f + 100.0f * sym[i]);
  silence(GAP);
}

}  // namespace us
