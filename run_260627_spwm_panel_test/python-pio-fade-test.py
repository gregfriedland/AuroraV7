#!/usr/bin/env python3
"""Exercise the Aurora Pillow-to-RP1-PIO path with a bounded color fade."""

import argparse
import math
import signal
import time

from PIL import Image
from rgbmatrix import RGBMatrix, RGBMatrixOptions


class PioFadeTest:
    def __init__(self, chain_length: int, parallel: int, brightness: int, duration: float):
        if not 1 <= brightness <= 25:
            raise ValueError("brightness must remain between 1 and 25 percent")
        self.chain_length = chain_length
        self.parallel = parallel
        self.brightness = brightness
        self.duration = duration
        self.stopping = False

    def stop(self, _signum: int, _frame: object) -> None:
        self.stopping = True

    def run(self) -> None:
        options = RGBMatrixOptions()
        options.rows = 64
        options.cols = 128
        options.chain_length = self.chain_length
        options.parallel = self.parallel
        options.hardware_mapping = "regular"
        options.gpio_slowdown = 0
        options.brightness = self.brightness
        options.pwm_bits = 11
        options.pwm_dither_bits = 0
        options.limit_refresh_rate_hz = 60
        options.panel_type = "fm6373"
        options.spwm_row_address_type = 0
        options.rp1_pio = 1
        options.drop_privileges = False

        matrix = RGBMatrix(options=options)
        canvas = matrix.CreateFrameCanvas()
        width = 128 * self.chain_length
        height = 64 * self.parallel
        colors = ((255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255))
        started = time.monotonic()
        frame = 0

        try:
            while not self.stopping and time.monotonic() - started < self.duration:
                phase = (frame % 240) / 239.0
                level = 0.5 - 0.5 * math.cos(phase * 2.0 * math.pi)
                color = colors[(frame // 240) % len(colors)]
                scaled = tuple(round(channel * level) for channel in color)
                canvas.SetImage(Image.new("RGB", (width, height), scaled))
                canvas = matrix.SwapOnVSync(canvas)
                frame += 1
                time.sleep(1.0 / 15.0)
        finally:
            matrix.Clear()
            print(f"completed_frames={frame} duration_seconds={time.monotonic() - started:.3f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--chain", type=int, default=2)
    parser.add_argument("--parallel", type=int, default=1)
    parser.add_argument("--brightness", type=int, default=25)
    parser.add_argument("--duration", type=float, default=120.0)
    args = parser.parse_args()

    test = PioFadeTest(args.chain, args.parallel, args.brightness, args.duration)
    signal.signal(signal.SIGINT, test.stop)
    signal.signal(signal.SIGTERM, test.stop)
    test.run()
