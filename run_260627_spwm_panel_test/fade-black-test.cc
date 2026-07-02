// Full-screen black/color fade test for SPWM HUB75 panels.
// Draws pixel values into an offscreen frame and swaps on vsync.

#include "led-matrix.h"

#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <unistd.h>

using rgb_matrix::FrameCanvas;
using rgb_matrix::RGBMatrix;

volatile bool interrupt_received = false;

static void InterruptHandler(int) {
  interrupt_received = true;
}

struct Color {
  uint8_t r;
  uint8_t g;
  uint8_t b;
};

static uint8_t Scale(uint8_t value, int level) {
  return static_cast<uint8_t>((static_cast<int>(value) * level) / 255);
}

static void FillScaled(FrameCanvas *canvas, Color color, int level) {
  canvas->Fill(Scale(color.r, level), Scale(color.g, level),
               Scale(color.b, level));
}

static void Fade(RGBMatrix *matrix, FrameCanvas **canvas, Color color,
                 int start, int end, int step, useconds_t frame_us) {
  for (int level = start; !interrupt_received;
       level += step) {
    FillScaled(*canvas, color, level);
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
  defaults.chain_length = 2;
  defaults.parallel = 1;

  RGBMatrix *matrix = RGBMatrix::CreateFromFlags(&argc, &argv, &defaults);
  if (matrix == NULL) return 1;

  signal(SIGTERM, InterruptHandler);
  signal(SIGINT, InterruptHandler);

  FrameCanvas *canvas = matrix->CreateFrameCanvas();
  const Color colors[] = {
      {255, 0, 0},
      {0, 255, 0},
      {0, 0, 255},
      {255, 255, 255},
  };

  while (!interrupt_received) {
    for (const Color &color : colors) {
      Fade(matrix, &canvas, color, 0, 255, 1, 8 * 1000);
      usleep(250 * 1000);
      Fade(matrix, &canvas, color, 255, 0, -1, 8 * 1000);
      usleep(250 * 1000);
      if (interrupt_received) break;
    }
  }

  canvas->Clear();
  matrix->SwapOnVSync(canvas);
  delete matrix;
  return 0;
}
