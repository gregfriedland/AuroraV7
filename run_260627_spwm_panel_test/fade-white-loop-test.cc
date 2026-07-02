// Full-screen white fade loop for SPWM HUB75 long-chain timing tests.
// Uses pixel-value fades through an offscreen frame and SwapOnVSync().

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

static void FillGray(FrameCanvas *canvas, int level) {
  const uint8_t c = static_cast<uint8_t>(level);
  canvas->Fill(c, c, c);
}

static void Fade(RGBMatrix *matrix, FrameCanvas **canvas, int start, int end,
                 int step, useconds_t frame_us) {
  for (int level = start; !interrupt_received; level += step) {
    FillGray(*canvas, level);
    *canvas = matrix->SwapOnVSync(*canvas);
    if (level == end) break;
    usleep(frame_us);
  }
}

int main(int argc, char *argv[]) {
  RGBMatrix::Options defaults;
  defaults.hardware_mapping = "regular";
  defaults.rows = 64;
  defaults.cols = 128;
  defaults.chain_length = 10;
  defaults.parallel = 1;

  RGBMatrix *matrix = RGBMatrix::CreateFromFlags(&argc, &argv, &defaults);
  if (matrix == NULL) return 1;

  signal(SIGTERM, InterruptHandler);
  signal(SIGINT, InterruptHandler);

  FrameCanvas *canvas = matrix->CreateFrameCanvas();
  while (!interrupt_received) {
    Fade(matrix, &canvas, 0, 255, 1, 8 * 1000);
    Fade(matrix, &canvas, 255, 0, -1, 8 * 1000);
  }

  canvas->Clear();
  matrix->SwapOnVSync(canvas);
  delete matrix;
  return 0;
}
