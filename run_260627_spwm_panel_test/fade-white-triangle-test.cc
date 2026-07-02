// Full-screen white triangle fade that avoids 0/255 endpoints.
// Used to distinguish long-chain refresh flicker from fade-turnaround artifacts.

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
  int level = 32;
  int direction = 1;
  while (!interrupt_received) {
    level += direction;
    if (level >= 224) {
      level = 223;
      direction = -1;
    } else if (level <= 32) {
      level = 33;
      direction = 1;
    }

    const uint8_t c = static_cast<uint8_t>(level);
    canvas->Fill(c, c, c);
    canvas = matrix->SwapOnVSync(canvas);
    usleep(8 * 1000);
  }

  canvas->Clear();
  matrix->SwapOnVSync(canvas);
  delete matrix;
  return 0;
}
