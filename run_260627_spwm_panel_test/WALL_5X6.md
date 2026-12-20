# Three-chain 5x6 PWM wall fade

Thirty 128x64 FM6373C + 32019 panels form a 640x384 canvas.
Looking at the front, each chain starts at the right of its upper row:

```text
chain 1:  5  4  3  2  1
          6  7  8  9 10
chain 2:  5  4  3  2  1
          6  7  8  9 10
chain 3:  5  4  3  2  1
          6  7  8  9 10
```

`--wall-5x6` selects ten panels per chain, three parallel chains, and the
fork's existing `Remap` mapper. Its entries follow connector order, starting
at panel 1 on chain 1, not raw framebuffer x order. Rendering uses the
mapped canvas dimensions; spatial dither repeats within each 128x64 panel.

Default assumption: all panels have the same upright orientation.
Zigzag cabling alone does not imply rotation. If physical rows 2, 4, and 6
are mounted upside down, add `--rotate-even-rows`. Do not use `U-mapper`
unless its built-in second-row rotation matches the physical installation.
A uniform fade cannot establish panel position or rotation visually.

## Run Later On The Pi

The Pi must have the PWM fork's Python binding and `/dev/pio0`.
The existing Pi 5 profile uses `regular` hardware mapping, FM6373 mode,
direct A-E row addressing, RP1 PIO, 11 PWM bits, and no temporal PWM dither.
On the known active-3 adapter, E must be routed to HUB75 pin 8 with pin 4
grounded. Other adapters require their own verified pin mapping.

With Aurora stopped and CPU 3 already isolated, run from the Pi checkout:

```sh
sudo env SPWM_INIT_SEQUENCE_ONCE=1 chrt -f 90 taskset -c 3 \
  /home/debian/AuroraV7/.venv/bin/python \
  /home/debian/AuroraV7/run_260627_spwm_panel_test/python-pio-fade-test.py \
  --wall-5x6 --brightness 5 --duration 120 --refresh-limit 0 \
  --fade-cycle-seconds 20
```

This is the existing green cosine fade, bounded to 5% matrix brightness,
with a twenty-second black-to-green-to-black cycle. It clears on normal
exit or handled termination. Do not raise brightness until the full-wall
power distribution and cooling have been checked.

No frame-commit commands, register experiments, overclocking, or production
defaults change. The ten-panel transfer remains about 46.6 ms; parallel
chains share the upload, rather than taking three times as long.
PIO timing does not make panel SRAM updates atomic. Existing rolling-update
artifacts may remain. Keep initialization-once enabled to avoid the known
whole-wall flash from repeated startup commands.

The commit intentionally excludes unrelated, pre-existing fade experiments.
Its documented invocation uses only options available in the committed code.
It has not been run on the assembled wall; the Pi was off during configuration.
