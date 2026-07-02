// Static sparse color-band test for HUB75E/SPWM row-address sanity checks.
// Expected bands on a 64-row panel:
// rows 0-7 red, 24-31 green, 32-39 blue, 56-63 white.

#include "led-matrix.h"

#include <signal.h>
#include <stdint.h>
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

int main(int argc, char *argv[]) {
  RGBMatrix::Options defaults;
  defaults.hardware_mapping = "regular";
  defaults.rows = 64;
  defaults.cols = 128;
  defaults.chain_length = 1;
  defaults.parallel = 1;

  RGBMatrix *matrix = RGBMatrix::CreateFromFlags(&argc, &argv, &defaults);
  if (matrix == nullptr) return 1;

  signal(SIGTERM, InterruptHandler);
  signal(SIGINT, InterruptHandler);

  FrameCanvas *canvas = matrix->CreateFrameCanvas();
  canvas->Clear();
  for (int y_offset = 0; y_offset < canvas->height(); y_offset += 64) {
    FillBand(canvas, y_offset + 0, y_offset + 8, 255, 0, 0);
    FillBand(canvas, y_offset + 24, y_offset + 32, 0, 255, 0);
    FillBand(canvas, y_offset + 32, y_offset + 40, 0, 0, 255);
    FillBand(canvas, y_offset + 56, y_offset + 64, 255, 255, 255);
  }
  canvas = matrix->SwapOnVSync(canvas);

  while (!interrupt_received) {
    sleep(1);
  }

  canvas->Clear();
  matrix->SwapOnVSync(canvas);
  delete matrix;
  return 0;
}
