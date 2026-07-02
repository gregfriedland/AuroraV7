// Horizontally moving rainbow test for conventional 64x32 HUB75 panels.
// Intended for chain-length testing on the 10-panel non-SPWM chain.

#include "led-matrix.h"

#include <signal.h>
#include <stdint.h>
#include <time.h>
#include <unistd.h>

using rgb_matrix::FrameCanvas;
using rgb_matrix::RGBMatrix;

volatile bool interrupt_received = false;

static void InterruptHandler(int) {
  interrupt_received = true;
}

static void SleepMillis(int millis) {
  struct timespec ts;
  ts.tv_sec = millis / 1000;
  ts.tv_nsec = (millis % 1000) * 1000000L;
  nanosleep(&ts, nullptr);
}

static uint8_t Clamp255(int value) {
  if (value < 0) return 0;
  if (value > 255) return 255;
  return value;
}

static void Wheel(uint8_t pos, uint8_t *r, uint8_t *g, uint8_t *b) {
  if (pos < 85) {
    *r = Clamp255(255 - pos * 3);
    *g = Clamp255(pos * 3);
    *b = 0;
  } else if (pos < 170) {
    pos -= 85;
    *r = 0;
    *g = Clamp255(255 - pos * 3);
    *b = Clamp255(pos * 3);
  } else {
    pos -= 170;
    *r = Clamp255(pos * 3);
    *g = 0;
    *b = Clamp255(255 - pos * 3);
  }
}

int main(int argc, char *argv[]) {
  RGBMatrix::Options defaults;
  defaults.hardware_mapping = "regular";
  defaults.rows = 32;
  defaults.cols = 64;
  defaults.chain_length = 1;
  defaults.parallel = 1;

  RGBMatrix *matrix = RGBMatrix::CreateFromFlags(&argc, &argv, &defaults);
  if (matrix == nullptr) return 1;

  signal(SIGTERM, InterruptHandler);
  signal(SIGINT, InterruptHandler);

  FrameCanvas *canvas = matrix->CreateFrameCanvas();
  int offset = 0;
  while (!interrupt_received) {
    for (int y = 0; y < canvas->height(); ++y) {
      for (int x = 0; x < canvas->width(); ++x) {
        uint8_t r = 0;
        uint8_t g = 0;
        uint8_t b = 0;
        const uint8_t hue = static_cast<uint8_t>((x + offset) & 0xff);
        Wheel(hue, &r, &g, &b);
        canvas->SetPixel(x, y, r, g, b);
      }
    }

    canvas = matrix->SwapOnVSync(canvas);
    offset = (offset + 1) & 0xff;
    SleepMillis(16);
  }

  canvas->Clear();
  matrix->SwapOnVSync(canvas);
  delete matrix;
  return 0;
}
