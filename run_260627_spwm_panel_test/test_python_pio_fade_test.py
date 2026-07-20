import importlib.util
import sys
import types
import unittest
from pathlib import Path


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


if __name__ == "__main__":
    unittest.main()
