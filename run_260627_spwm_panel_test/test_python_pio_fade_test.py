import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest import mock


class SpatialDitherTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        rgbmatrix = types.ModuleType("rgbmatrix")
        rgbmatrix.RGBMatrix = object
        rgbmatrix.RGBMatrixOptions = object
        sys.modules["rgbmatrix"] = rgbmatrix
        path = Path(__file__).with_name("python-pio-fade-test.py")
        spec = importlib.util.spec_from_file_location("python_pio_fade_test", path)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        sys.modules.pop("rgbmatrix")
        cls.module = module
        cls.test_pattern = module.PioFadeTest(
            12, 1, 10, 1, None, 0, 0, False, True, False, 64
        )

    def test_every_fraction_is_balanced_per_panel_row(self) -> None:
        for cutoff in range(1, 128):
            image = self.test_pattern.render_color(
                (1536, 64), (0, 255, 0), cutoff / (128 * 255)
            )
            green = image.getchannel("G")
            for panel in range(12):
                x0 = panel * 128
                counts = [
                    sum(green.crop((x0, y, x0 + 128, y + 1)).tobytes())
                    for y in range(64)
                ]
                self.assertEqual(min(counts), max(counts), (cutoff, panel))

    def test_wall_mapper_matches_every_chain_and_panel(self) -> None:
        """Place all thirty panels in the requested non-rotated zigzag."""
        config = self.module.PioFadeTest.wall_mapper()
        size, *tiles = config.removeprefix("Remap:").split("|")
        self.assertEqual(size, "640,384")
        self.assertEqual(len(tiles), 30)
        self.assertEqual(len(set(tiles)), 30)
        for chain in range(3):
            y = chain * 128
            expected = [
                f"{x},{y}n" for x in (512, 384, 256, 128, 0)
            ] + [
                f"{x},{y + 64}n" for x in (0, 128, 256, 384, 512)
            ]
            self.assertEqual(tiles[chain * 10:(chain + 1) * 10], expected)

    def test_even_row_rotation_does_not_change_panel_positions(self) -> None:
        """Rotate only the five tiles in each chain's second physical row."""
        normal = self.module.PioFadeTest.wall_mapper().split("|")[1:]
        rotated = self.module.PioFadeTest.wall_mapper(True).split("|")[1:]
        for index, (before, after) in enumerate(zip(normal, rotated)):
            self.assertEqual(before[:-1], after[:-1])
            self.assertEqual(after[-1], "s" if index % 10 >= 5 else "n")

    def test_spatial_dither_repeats_on_all_six_panel_rows(self) -> None:
        """Keep the same fractional fade on every 128x64 panel."""
        image = self.test_pattern.render_color(
            (640, 384), (0, 255, 0), 0.5
        )
        reference = image.crop((0, 0, 128, 64)).tobytes()
        for row in range(6):
            for column in range(5):
                x, y = column * 128, row * 64
                tile = image.crop((x, y, x + 128, y + 64))
                self.assertEqual(tile.tobytes(), reference)
        self.assertEqual(set(image.getchannel("G").tobytes()), {127, 128})

    def test_run_renders_the_mapped_canvas_not_the_raw_chains(self) -> None:
        """Submit a complete wall-sized image through a hardware-free mock."""
        options = types.SimpleNamespace()
        canvas = mock.Mock(width=640, height=384)
        matrix = mock.Mock()
        matrix.CreateFrameCanvas.return_value = canvas
        matrix.SwapOnVSync.return_value = canvas
        mapper = self.module.PioFadeTest.wall_mapper()
        with (
            mock.patch.object(
                self.test_pattern, "static_color", (0, 255, 0)
            ),
            mock.patch.object(self.test_pattern, "duration", 0),
            mock.patch.object(self.test_pattern, "chain_length", 10),
            mock.patch.object(self.test_pattern, "parallel", 3),
            mock.patch.object(self.test_pattern, "pixel_mapper", mapper),
            mock.patch.object(
                self.module, "RGBMatrixOptions", return_value=options
            ),
            mock.patch.object(
                self.module, "RGBMatrix", return_value=matrix
            ),
        ):
            self.test_pattern.run()
        image = canvas.SetImage.call_args.args[0]
        self.assertEqual(image.size, (640, 384))
        self.assertEqual(image.getextrema(), ((0, 0), (255, 255), (0, 0)))
        self.assertEqual(options.pixel_mapper_config, mapper)
        self.assertEqual((options.chain_length, options.parallel), (10, 3))
        matrix.Clear.assert_called_once()


if __name__ == "__main__":
    unittest.main()
