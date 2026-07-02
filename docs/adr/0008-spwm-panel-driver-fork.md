# ADR 0008: SPWM Panel Driver Fork for 6373C + 32019 HUB75 Panels

**Status:** Proposed  
**Date:** 2026-06-27

## Context

ADR 0002 selected the Raspberry Pi 5 plus hzeller `rpi-rgb-led-matrix`
path for the 30-panel HUB75 wall. The received/planned panels are marked as:

- 128 x 64 pixels per panel
- 1/32 scan
- 6373C column driver
- 32019 row-scan driver

These are not plain shift-register HUB75 panels. They are in the SPWM family
(smart PWM: the panel driver IC stores grayscale/PWM state internally and needs
panel-specific latch, output-enable, register, and row-select timing). The
upstream hzeller library is aimed primarily at conventional HUB75 panels and
does not document support for this SPWM panel family.

The relevant upstream discussion is:

- <https://github.com/hzeller/rpi-rgb-led-matrix/issues/466>
- <https://github.com/hzeller/rpi-rgb-led-matrix/issues/1866>

The fork that currently documents support for this class of panels is:

- <https://github.com/kingdo9/rpi-rgb-led-matrix_pwm_experiment>
- Documentation: <https://github.com/kingdo9/rpi-rgb-led-matrix_pwm_experiment/blob/master/spwm.md>

The fork calls the tested matching panel family `FM6373 / DP32019B - 128x64`.
Our panel documentation says `ICN6373C + ICN32019`. Treat this as the same
likely driver family until verified electrically on one physical panel; the
prefix/suffix mismatch is a validation risk, not proof of incompatibility.

## Decision

Use `kingdo9/rpi-rgb-led-matrix_pwm_experiment` as the experimental Raspberry
Pi direct-drive library for the 30-panel wall.

Keep upstream hzeller as the conceptual API base, but install the fork when
running these SPWM panels. Pin the fork to a tested commit once a one-panel
bring-up works. The current checked reference during this ADR is:

```text
repo: https://github.com/kingdo9/rpi-rgb-led-matrix_pwm_experiment
branch: master
observed commit: f17b6378bdf6
```

Use the fork's documented FM6373 / DP32019B settings as the starting point:

```text
--led-panel-type=fm6373
--led-spwm-row-addr-type=0
--led-rows=64
--led-cols=128
--led-chain=10
--led-parallel=3
--led-slowdown-gpio=0
--led-pwm-bits=11
--led-limit-refresh=60
--led-rp1-pio=0
```

Physical validation on 2026-06-27 found that the hzeller active-3 adapter must
route the HUB75E `E` address line to pin 8 for these 128 x 64 panels; leaving
`E` disconnected produced blank horizontal bands across about half the panel.
Pin 4 should remain grounded for this panel/adapter combination.

For Aurora's YAML config, the corresponding `rgbmatrix` block is:

```yaml
matrix:
  width: 640
  height: 384
  output_driver: "rgbmatrix"
  fps: 35
  gamma: 1.0
  rgbmatrix:
    rows: 64
    cols: 128
    chain_length: 10
    parallel: 3
    pixel_mapper_config: "U-mapper"
    panel_type: "fm6373"
    spwm_row_address_type: 0
    gpio_slowdown: 0
    brightness: 50
    pwm_bits: 11
    pwm_dither_bits: 0
    limit_refresh_rate_hz: 60
    rp1_pio: 0
```

`U-mapper` folds each 10-panel chain into two physical rows of five panels, so
the three parallel outputs cover rows 1-2, 3-4, and 5-6.

## Installation Path

Install Aurora with the fork selected through `RGB_MATRIX_REPO`:

```bash
RGB_MATRIX_REPO=https://github.com/kingdo9/rpi-rgb-led-matrix_pwm_experiment.git \
  ./install/install-aurora-web.sh
```

For manual install or testing:

```bash
git clone https://github.com/kingdo9/rpi-rgb-led-matrix_pwm_experiment.git \
  ~/.local/src/rpi-rgb-led-matrix-spwm
uv pip install ~/.local/src/rpi-rgb-led-matrix-spwm/bindings/python
```

Run Aurora with the SPWM config:

```bash
AURORA_CONFIG=config/hub75-30-panel-rgbmatrix.yaml \
  uv run uvicorn aurora_web.main:app --host 0.0.0.0 --port 80
```

## Bring-Up Plan

Start with one physical panel before connecting the full wall:

1. Build and run the fork's native demo against a single 128 x 64 panel.
2. Use `--led-panel-type=fm6373 --led-spwm-row-addr-type=0`.
3. On the hzeller active-3 adapter, solder `E` to HUB75 pin 8 and leave pin 4
   grounded before debugging software row mapping. If `E` is missing, the panel
   can still show correct colors but only reach part of the row address space.
4. On Raspberry Pi 5, use `--led-slowdown-gpio=0`. In validation,
   `--led-slowdown-gpio=1` made visible instability worse.
5. Use `--led-pwm-bits=11 --led-limit-refresh=60 --led-rp1-pio=0`. The fork
   reports that SPWM over RP1 PIO is not supported for this panel path.
6. Keep `--led-show-refresh` off except during short diagnostics because the
   fork documentation notes it can cause glitches on some SPWM panels.
7. If output is blank or scrambled, first re-check HUB75E pinout, panel power,
   and row-address behavior before changing driver families.
8. Use offscreen rendering plus `SwapOnVSync()` for animation and fades. Pixel
   value fades rendered this way validated cleanly at full PWM depth; the demo
   that changes global matrix brightness with `SetBrightness()` showed ghosting
   and is not a representative panel-quality test.
9. After one panel works, test one full 10-panel serpentine chain.
10. Only then test all three parallel chains and the complete 640 x 384 wall.

The fork recommends CPU isolation and real-time scheduling for best SPWM
timing. Apply the repo's Raspberry Pi timing setup before running the full wall:

```bash
sudo ./install/configure-pi-timing.sh
sudo reboot
```

This keeps Aurora's web/rendering process on cores 0-2 through systemd
`taskset`, isolates core 3 at boot (`isolcpus=3 nohz_full=3 rcu_nocbs=3`) for
the hzeller refresh thread, grants `CAP_SYS_NICE` so the library can raise that
thread's priority, and sets the CPU governor to `performance`.

Do not pin the entire Python rgbmatrix output subprocess to the isolated core.
The isolated core is intended for the timing-sensitive refresh thread; putting
the Python frame-copy loop there can make it compete with refresh.

## Consequences

- Direct Raspberry Pi control remains possible without Colorlight or NovaStar
  hardware, but the project now depends on an experimental fork for this panel
  family.
- SPWM timing is more sensitive than conventional HUB75 timing. Treat GPIO
  slowdown, refresh limiting, CPU isolation, and real-time scheduling as part of
  the driver bring-up, not cosmetic tuning.
- The panel marking mismatch (`ICN6373C + ICN32019` vs. fork-documented
  `FM6373 / DP32019B`) must be resolved by physical testing.
- Keep the Colorlight/NovaStar fallback from ADR 0002 if the fork cannot drive
  the final wall without flicker, image corruption, or excessive CPU isolation
  cost.

## Follow-Ups

- Pin `RGB_MATRIX_REPO` to the exact known-good fork commit after the full
  chain validation.
- If the fork's Python binding changes option names, update
  `RgbMatrixOptionsBuilder` and the 30-panel config together.
