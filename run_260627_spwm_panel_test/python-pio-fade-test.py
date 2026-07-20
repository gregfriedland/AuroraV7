#!/usr/bin/env python3
"""Exercise the Aurora Pillow-to-RP1-PIO path with a bounded color fade."""

import argparse
import math
import signal
import time

from PIL import Image
from rgbmatrix import RGBMatrix, RGBMatrixOptions


class PioFadeTest:
    DITHER_THRESHOLDS = tuple(int(f"{value:07b}"[::-1], 2) for value in range(128))

    def __init__(
        self,
        chain_length: int,
        parallel: int,
        brightness: int,
        duration: float,
        static_color: tuple[int, int, int] | None,
        refresh_limit: int,
        frame_dwell: float,
        temporal_color_dither: bool,
        spatial_color_dither: bool,
        frame_sync_probe: bool,
        fade_cycle_seconds: float,
    ):
        if not 1 <= brightness <= 50:
            raise ValueError("brightness must remain between 1 and 50 percent")
        self.chain_length = chain_length
        self.parallel = parallel
        self.brightness = brightness
        self.duration = duration
        self.static_color = static_color
        self.refresh_limit = refresh_limit
        self.frame_dwell = frame_dwell
        self.temporal_color_dither = temporal_color_dither
        self.spatial_color_dither = spatial_color_dither
        self.frame_sync_probe = frame_sync_probe
        if fade_cycle_seconds <= 0:
            raise ValueError("fade cycle must be positive")
        self.fade_cycle_seconds = fade_cycle_seconds
        self.dither_error = [0.0, 0.0, 0.0]
        self.stopping = False

    def stop(self, _signum: int, _frame: object) -> None:
        self.stopping = True

    def quantize_color(
        self, color: tuple[int, int, int], level: float
    ) -> tuple[int, int, int]:
        if not self.temporal_color_dither:
            return tuple(round(channel * level) for channel in color)

        quantized = []
        for index, channel in enumerate(color):
            ideal = channel * level
            value = math.floor(ideal)
            self.dither_error[index] += ideal - value
            if self.dither_error[index] >= 1.0 and value < 255:
                value += 1
                self.dither_error[index] -= 1.0
            quantized.append(value)
        return tuple(quantized)

    def render_color(
        self,
        size: tuple[int, int],
        color: tuple[int, int, int],
        level: float,
    ) -> Image.Image:
        if not self.spatial_color_dither:
            return Image.new("RGB", size, self.quantize_color(color, level))

        width, height = size
        planes = []
        for channel in color:
            ideal = channel * level
            base = math.floor(ideal)
            fraction = ideal - base
            plane = Image.new("L", size, base)
            if fraction > 0 and base < 255:
                cutoff = fraction * 128.0
                rows = []
                for y in range(height):
                    row_xor = (y * 53) & 127
                    pattern = bytes(
                        255
                        if self.DITHER_THRESHOLDS[x ^ row_xor] < cutoff
                        else 0
                        for x in range(128)
                    )
                    rows.append((pattern * ((width + 127) // 128))[:width])
                mask = Image.frombytes("L", size, b"".join(rows))
                plane.paste(base + 1, mask=mask)
            planes.append(plane)
        return Image.merge("RGB", tuple(planes))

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
        options.limit_refresh_rate_hz = self.refresh_limit
        options.panel_type = "fm6373"
        options.spwm_row_address_type = 0
        options.rp1_pio = 1
        options.drop_privileges = False

        matrix = RGBMatrix(options=options)
        canvas = matrix.CreateFrameCanvas()
        width = 128 * self.chain_length
        height = 64 * self.parallel
        probe_colors = ((255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255))
        fade_color = (0, 255, 0)
        started = time.monotonic()
        frame = 0

        try:
            if self.frame_sync_probe:
                shown_color = -1
                while not self.stopping and time.monotonic() - started < self.duration:
                    color_index = int(time.monotonic() - started) % len(probe_colors)
                    if color_index != shown_color:
                        canvas.SetImage(
                            Image.new("RGB", (width, height), probe_colors[color_index])
                        )
                        canvas = matrix.SwapOnVSync(canvas)
                        frame += 1
                        shown_color = color_index
                    time.sleep(0.05)
                return

            if self.static_color is not None:
                canvas.SetImage(Image.new("RGB", (width, height), self.static_color))
                canvas = matrix.SwapOnVSync(canvas)
                frame = 1
                while not self.stopping and time.monotonic() - started < self.duration:
                    time.sleep(0.1)
                return

            while not self.stopping and time.monotonic() - started < self.duration:
                elapsed = time.monotonic() - started
                phase = (elapsed % self.fade_cycle_seconds) / self.fade_cycle_seconds
                level = 0.5 - 0.5 * math.cos(phase * 2.0 * math.pi)
                canvas.SetImage(self.render_color((width, height), fade_color, level))
                canvas = matrix.SwapOnVSync(canvas)
                frame += 1
                if self.frame_dwell > 0:
                    time.sleep(self.frame_dwell)
        finally:
            matrix.Clear()
            print(f"completed_frames={frame} duration_seconds={time.monotonic() - started:.3f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--chain", type=int, default=2)
    parser.add_argument("--parallel", type=int, default=1)
    parser.add_argument("--brightness", type=int, default=10)
    parser.add_argument("--duration", type=float, default=120.0)
    parser.add_argument("--static-color", type=str)
    parser.add_argument("--refresh-limit", type=int, default=60)
    parser.add_argument("--frame-dwell", type=float, default=0.0)
    dither_group = parser.add_mutually_exclusive_group()
    dither_group.add_argument(
        "--temporal-color-dither",
        dest="color_dither",
        action="store_const",
        const="temporal",
    )
    dither_group.add_argument(
        "--spatial-color-dither",
        dest="color_dither",
        action="store_const",
        const="spatial",
    )
    dither_group.add_argument(
        "--no-color-dither",
        dest="color_dither",
        action="store_const",
        const="none",
    )
    parser.set_defaults(color_dither="spatial")
    parser.add_argument("--frame-sync-probe", action="store_true")
    parser.add_argument("--fade-cycle-seconds", type=float, default=64.0)
    args = parser.parse_args()

    static_color = None
    if args.static_color is not None:
        static_color = tuple(int(value) for value in args.static_color.split(","))
        if len(static_color) != 3 or any(not 0 <= value <= 255 for value in static_color):
            parser.error("--static-color must be R,G,B with values from 0 to 255")

    test = PioFadeTest(
        args.chain,
        args.parallel,
        args.brightness,
        args.duration,
        static_color,
        args.refresh_limit,
        args.frame_dwell,
        args.color_dither == "temporal",
        args.color_dither == "spatial",
        args.frame_sync_probe,
        args.fade_cycle_seconds,
    )
    signal.signal(signal.SIGINT, test.stop)
    signal.signal(signal.SIGTERM, test.stop)
    test.run()
