// Slow fading sparse row-address test for a conventional 64x32 HUB75 panel.
// Expected layout:
// rows 0-7 red, 8-23 blank, 24-31 blue, fading down/up from black.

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

static void FillBand(FrameCanvas *canvas, int y0, int y1,
                     uint8_t r, uint8_t g, uint8_t b) {
  for (int y = y0; y < y1; ++y) {
    for (int x = 0; x < canvas->width(); ++x) {
      canvas->SetPixel(x, y, r, g, b);
    }
  }
}

static void SleepMillis(int millis) {
  struct timespec ts;
  ts.tv_sec = millis / 1000;
  ts.tv_nsec = (millis % 1000) * 1000000L;
  nanosleep(&ts, nullptr);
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
  int level = 0;
  int delta = 1;
  while (!interrupt_received) {
    canvas->Clear();
  const int y_offset = canvas->height() > 32 ? 32 : 0;
  FillBand(canvas, y_offset + 0, y_offset + 8, level, 0, 0);
  FillBand(canvas, y_offset + 24, y_offset + 32, 0, 0, level);
    canvas = matrix->SwapOnVSync(canvas);

    level += delta;
    if (level >= 255) {
      level = 255;
      delta = -1;
    } else if (level <= 0) {
      level = 0;
      delta = 1;
    }
    SleepMillis(12);
  }

  canvas->Clear();
  matrix->SwapOnVSync(canvas);
  delete matrix;
  return 0;
}
