"""Tests for output driver selection and rgbmatrix configuration."""

import sys
import types

import pytest
import yaml

from aurora_web.core.output_factory import OutputManagerFactory
from aurora_web.core.rgbmatrix_process import RgbMatrixOptionsBuilder, RgbMatrixOutputManager
from aurora_web.core.serial_process import SerialOutputManager


class TestOutputManagerFactory:
    """Tests for output manager selection."""

    def test_default_driver_is_serial(self):
        manager = OutputManagerFactory.create({
            "width": 32,
            "height": 18,
            "serial_device": "/dev/test",
        })

        assert isinstance(manager, SerialOutputManager)
        assert manager.device == "/dev/test"

    def test_serial_driver_uses_nested_config_when_present(self):
        manager = OutputManagerFactory.create({
            "width": 64,
            "height": 32,
            "output_driver": "serial",
            "serial": {
                "device": "/dev/nested",
                "layout_left_to_right": False,
            },
        })

        assert isinstance(manager, SerialOutputManager)
        assert manager.device == "/dev/nested"
        assert manager.layout_ltr is False

    def test_v6_hzeller_matrix_selects_rgbmatrix(self):
        manager = OutputManagerFactory.create({
            "width": 192,
            "height": 96,
            "fps": 35,
            "matrix": "HzellerRpi",
        })

        assert isinstance(manager, RgbMatrixOutputManager)
        assert manager.rgbmatrix_config["rows"] == 32
        assert manager.rgbmatrix_config["cols"] == 32
        assert manager.rgbmatrix_config["chain_length"] == 6
        assert manager.rgbmatrix_config["parallel"] == 3


class TestRgbMatrixOptionsBuilder:
    """Tests for rpi-rgb-led-matrix option mapping."""

    def test_normalize_config_uses_v6_compatible_defaults(self):
        config = RgbMatrixOptionsBuilder.normalize_config({
            "width": 192,
            "height": 96,
            "rgbmatrix": {},
        })

        assert config["rows"] == 32
        assert config["cols"] == 32
        assert config["chain_length"] == 6
        assert config["parallel"] == 3
        assert config["hardware_mapping"] == "regular"
        assert config["gpio_slowdown"] == 2
        assert config["luminance_correct"] is True

    def test_normalize_config_honors_overrides(self):
        config = RgbMatrixOptionsBuilder.normalize_config({
            "width": 128,
            "height": 64,
            "rgbmatrix": {
                "rows": 64,
                "cols": 64,
                "chain_length": 2,
                "parallel": 1,
                "hardware_mapping": "adafruit-hat",
                "gpio_slowdown": 4,
                "brightness": 70,
                "pwm_bits": 7,
                "pwm_lsb_nanoseconds": 130,
                "limit_refresh_rate_hz": 180,
                "scan_mode": 1,
                "multiplexing": 4,
                "row_address_type": 5,
                "spwm_row_address_type": 0,
                "spwm_scan_rows": 32,
                "spwm_register_config": 1,
                "disable_hardware_pulsing": "true",
                "inverse_colors": True,
                "led_rgb_sequence": "RBG",
                "pixel_mapper_config": "U-mapper;Rotate:180",
                "panel_type": "FM6126A",
                "rp1_pio": 1,
                "daemon": 0,
                "drop_privileges": "false",
                "drop_priv_user": "matrix",
                "drop_priv_group": "gpio",
            },
        })

        assert config["rows"] == 64
        assert config["cols"] == 64
        assert config["chain_length"] == 2
        assert config["parallel"] == 1
        assert config["hardware_mapping"] == "adafruit-hat"
        assert config["gpio_slowdown"] == 4
        assert config["brightness"] == 70
        assert config["pwm_bits"] == 7
        assert config["pwm_lsb_nanoseconds"] == 130
        assert config["limit_refresh_rate_hz"] == 180
        assert config["scan_mode"] == 1
        assert config["multiplexing"] == 4
        assert config["row_address_type"] == 5
        assert config["spwm_row_address_type"] == 0
        assert config["spwm_scan_rows"] == 32
        assert config["spwm_register_config"] == 1
        assert config["disable_hardware_pulsing"] is True
        assert config["inverse_colors"] is True
        assert config["led_rgb_sequence"] == "RBG"
        assert config["pixel_mapper_config"] == "U-mapper;Rotate:180"
        assert config["panel_type"] == "FM6126A"
        assert config["rp1_pio"] == 1
        assert config["daemon"] == 0
        assert config["drop_privileges"] is False
        assert config["drop_priv_user"] == "matrix"
        assert config["drop_priv_group"] == "gpio"

    def test_normalize_config_rejects_unknown_rgbmatrix_options(self):
        with pytest.raises(ValueError, match="unknown_option"):
            RgbMatrixOptionsBuilder.normalize_config({
                "width": 128,
                "height": 64,
                "rgbmatrix": {"unknown_option": True},
            })

    def test_build_options_sets_rgbmatrix_options(self, monkeypatch):
        class FakeOptions:
            pass

        fake_module = types.SimpleNamespace(RGBMatrixOptions=FakeOptions)
        monkeypatch.setitem(sys.modules, "rgbmatrix", fake_module)

        options = RgbMatrixOptionsBuilder.build_options({
            "rows": 32,
            "cols": 64,
            "chain_length": 3,
            "parallel": 2,
            "hardware_mapping": "regular",
            "gpio_slowdown": 2,
            "show_refresh_rate": True,
            "brightness": 80,
            "pwm_dither_bits": 1,
            "led_rgb_sequence": "BGR",
            "pixel_mapper_config": "U-mapper",
            "panel_type": "FM6126A",
            "spwm_row_address_type": 0,
            "spwm_scan_rows": 32,
            "spwm_register_config": 1,
            "disable_hardware_pulsing": True,
            "inverse_colors": True,
            "rp1_pio": 1,
            "drop_privileges": False,
            "drop_priv_user": "matrix",
            "drop_priv_group": "gpio",
        })

        assert options.rows == 32
        assert options.cols == 64
        assert options.chain_length == 3
        assert options.parallel == 2
        assert options.hardware_mapping == "regular"
        assert options.gpio_slowdown == 2
        assert options.show_refresh_rate is True
        assert options.brightness == 80
        assert options.pwm_dither_bits == 1
        assert options.led_rgb_sequence == "BGR"
        assert options.pixel_mapper_config == "U-mapper"
        assert options.panel_type == "FM6126A"
        assert options.spwm_row_address_type == 0
        assert options.spwm_scan_rows == 32
        assert options.spwm_register_config == 1
        assert options.disable_hardware_pulsing is True
        assert options.inverse_colors is True
        assert options.rp1_pio == 1
        assert options.drop_privileges is False
        assert options.drop_priv_user == "matrix"
        assert options.drop_priv_group == "gpio"


class TestRgbMatrixPanelConfigs:
    """Tests for checked-in HUB75 panel configs."""

    def test_30_panel_rgbmatrix_config_uses_three_serpentine_chains(self):
        with open("config/hub75-30-panel-rgbmatrix.yaml") as f:
            config = yaml.safe_load(f)

        manager = OutputManagerFactory.create(config["matrix"])

        assert isinstance(manager, RgbMatrixOutputManager)
        assert manager.width == 640
        assert manager.height == 384
        assert manager.fps == 35
        assert manager.rgbmatrix_config["rows"] == 64
        assert manager.rgbmatrix_config["cols"] == 128
        assert manager.rgbmatrix_config["chain_length"] == 10
        assert manager.rgbmatrix_config["parallel"] == 3
        assert manager.rgbmatrix_config["pixel_mapper_config"] == "U-mapper"
        assert manager.rgbmatrix_config["panel_type"] == "fm6373"
        assert manager.rgbmatrix_config["spwm_row_address_type"] == 0
