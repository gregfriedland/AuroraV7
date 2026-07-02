// Static full-screen gray test for long-chain SPWM refresh/power diagnosis.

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
  canvas->Fill(128, 128, 128);
  canvas = matrix->SwapOnVSync(canvas);

  while (!interrupt_received) {
    usleep(100 * 1000);
  }

  canvas->Clear();
  matrix->SwapOnVSync(canvas);
  delete matrix;
  return 0;
}
