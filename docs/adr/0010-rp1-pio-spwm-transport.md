# ADR 0010: RP1 PIO Transport for FM6373C SPWM Panels

**Status:** Proposed  
**Date:** 2026-07-19

## Context

ADRs 0008 and 0009 established a working FM6373-compatible profile for the
128 x 64 panels marked `6373C + 32019`, but the Raspberry Pi 5 RP1 RIO path
uses a CPU core continuously and has shown periodic whole-chain flicker on
long SPWM chains. The conventional non-SPWM driver became stable after CPU 3
was isolated, which made the SPWM frame generator and transport the remaining
scaling problem.

The FM6373C datasheet specifies a maximum DCLK frequency of 15 MHz. A complete
three-chain, twelve-panels-per-chain upload contains 799,760 DCLK pulses because
the panel protocol shifts 16-bit grayscale words even when Aurora uses fewer
effective PWM bits. This creates a physical upper bound of about 18.75 complete
uploads per second before command and frame overhead.

The upstream RP1 PIO userspace API is synchronous and copies each submission
through kernel DMA bounce buffers; it does not expose a mapped or zero-copy
buffer. Sending one 32-bit GPIO state for every DCLK pulse therefore takes
about 67 ms for the 3 x 12 geometry even when PIO instruction execution is
faster.

## Decision

Maintain the RP1 PIO SPWM implementation on the
`spwm-rp1-pio-dma` branch of the local
`rpi-rgb-led-matrix_pwm_experiment` fork at commit
`c8657616ca4ac3c2876055c152099edd0ce5e0bd`. Select it explicitly with:

```text
--led-panel-type=fm6373
--led-spwm-row-addr-type=0
--led-rp1-pio=1
```

Keep `--led-rp1-pio=0` as the known RIO rollback. PIO mode currently supports
only the `regular` hardware mapping and requires `/dev/pio0`.

In RP1 PIO mode, emit the FM6373 startup/register sequence once when the panel
profile is configured, not before every framebuffer upload. Replaying startup
commands during animation caused visible whole-panel flashes and partial-frame
bands. `SPWM_INIT_SEQUENCE_ONCE=0` remains a recovery and protocol-diagnostic
override; it is not the normal animation setting.

The PIO transport uses these rules:

- Build each SPWM frame in a producer-owned command vector while the previous
  vector is transferred by a worker thread.
- Store the GPIO state in command bits 0-27, a DCLK pulse flag in bit 28, and
  zero to seven additional identical pulses in bits 29-31.
- End every frame with a pulse-free, OE-high blank command and pad that blank
  command until the DMA word count is divisible by four.
- Use a 4 MiB DMA buffer so the worst-case 3 x 12 command frame is submitted as
  one aligned buffer. Abort and blank the outputs after a transfer failure.
- Decode repeated pulses with a constant seven PIO cycles high and seven cycles
  low. RP1 PIO runs at 200 MHz, producing a 14.29 MHz DCLK that remains below
  the FM6373C 15 MHz maximum.
- Keep Aurora web/rendering work on CPUs 0-2 through the existing service setup,
  with matrix refresh work pinned to isolated CPU 3 at FIFO priority.

## Measured Gates

The RP1 DMA/PIO platform gate passed a 600.041-second continuous transfer at
the default DMA threshold while three OpenSSL SHA-256 workers saturated CPUs
0-2 for 620 seconds. The PIO gate remained FIFO-priority 90 on isolated CPU 3
and completed 13,112 transfers (27.50 GB) with zero transfer errors. Mean
transfer time was 45.279 ms, worst transfer time was 46.126 ms against a 60 ms
limit, and first-half/second-half drift was 1.000192. Raising the DMA threshold
produced misleading throughput by dropping FIFO data and is not supported.

This stress run also produced 44 Pi undervoltage detections and 44 recoveries,
reached thermal throttling around 85-87 C, and still logged zero RP1 PIO/DMA
kernel errors. That validates the transport under contention but separately
demonstrates that the Pi needs a better power path and active cooling.

The live encoder and transport produced these measurements on the Pi 5:

| Geometry | Encoded commands | Logical pulses | Mean transfer | Worst transfer |
| --- | ---: | ---: | ---: | ---: |
| 2 x 128 x 64, one chain | 19,451 | 137,488 | 9.70 ms | 9.84 ms |
| 3 chains x 12 panels, logical test | 110,331 | 799,760 | 56.46 ms | 56.99 ms |

The 3 x 12 black frame compresses by about 7.25x; a square test frame compresses
by about 5.64x. Pulse conservation, repeated-run boundaries, fused/generic
encoder equivalence, unsafe-tail rejection, and all DMA alignment residues are
covered by `utils/rp1-spwm-encoder-test`.

A physical 12-panel chain completed 1,884 fade frames at 25% brightness with a
56.423 ms mean and 57.069 ms worst transfer. The transport reported no DMA
failure, but visual confirmation of smoothness, flashes, row corruption, and
tail-panel behavior remains pending. The logical 3 x 12 benchmark proves
command sizing, DMA alignment, and timing, but physical 3 x 12 validation still
requires all three chains to be connected.

Camera A/B validation on 2026-07-19 identified repeated startup commands as the
12-panel fade artifact. A 30 fps FaceTime-camera recording measured the 99th
percentile absolute frame-to-frame panel-brightness change at 106.938 camera
levels when the full init sequence ran before every upload. The same fade with
init emitted once measured 1.438 levels, comparable to the static-red control at
1.279 levels. After making init-once the RP1 PIO default, a no-environment-flag
repeat measured 1.393 levels, completed 1,247 transfers with zero failures, and
had a 55.964 ms mean transfer time. The worst temporal frames were spatially
uniform, with no horizontal update boundary visible in the rectified panel
crop.

Low-brightness validation used a 64-second black-to-green-to-black fade at 10%
matrix brightness. The original whole-frame integer quantization produced a
99th-percentile temporal top/bottom mismatch of 2.745 camera levels and a
3.201-level whole-panel frame jump during the final ten seconds of the descent.
Temporal dithering was rejected because alternating whole-frame values increased
shimmer. The accepted fade uses a deterministic 128-level spatial threshold
pattern aligned to each 128-pixel panel. Every panel row contains every threshold
exactly once, so fractional values cannot favor one row. All 127 fractional
cutoffs pass that row-balance invariant. The final no-flag camera run reduced the
top/bottom mismatch to 1.343 and the whole-panel jump to 2.155; its worst frames
showed no visible horizontal boundary. The diagnostic fade now defaults to this
spatial mode and provides `--no-color-dither` and `--temporal-color-dither` only
for comparisons.

The FM6363-style three-clock `LE` hypothesis did not provide a global frame
commit for these FM6373C panels. Injecting it every approximately five seconds
created a matching whole-wall flicker, and injecting it after every upload
blanked visible output until the normal startup sequence was replayed. Do not
use that pulse as frame synchronization without an FM6373C command definition.

The fork's Python wheel was built and imported on the Pi from the pinned commit.
Its CMake source list includes all RP1 backends and enforces no undefined native
symbols; the binding uses Pillow's public RGB byte export rather than its
private `Imaging.h` ABI. Aurora can set `panel_type=fm6373`,
`spwm_row_address_type=0`, and `rp1_pio=1` through `RGBMatrixOptions`.

After reboot, the bounded Aurora/Pillow fade test completed on both tested
geometries at 25% brightness:

| Physical geometry | Generated fade frames | PIO transfers | Mean transfer | Worst transfer |
| --- | ---: | ---: | ---: | ---: |
| 2 panels, chain 1 | 1,441 | 7,206 | 9.701 ms | 9.795 ms |
| 12 panels, chain 1 | 1,458 | 1,580 | 56.381 ms | 56.912 ms |

Both two-minute runs exited normally and blanked the panels. These measurements
validate the Python data path and native transport; visual correctness remains
a separate observer gate.

The Python binding also captured a black 3 x 12 frame through the live encoder.
Expanding its repeat commands produced 799,769 flat commands and 799,760 DCLK
pulses with SHA-256
`ac151b805535e4c9878ad9d705adf0cb8b326e782801fed58ee77aa37d8b24af`,
byte-for-byte identical to the native 3 x 12 golden capture. This proves native
and Python waveform generation are equivalent for the full logical geometry;
it does not replace observing three physically connected chains.

## Operational Constraints

- A 3 x 12 wall cannot receive 60 complete 16-bit SPWM uploads per second from
  one controller without exceeding the FM6373C DCLK limit. The expected ceiling
  is approximately 17-18 updates per second after protocol overhead.
- The panel IC continues its internal PWM scan between uploads, so upload rate
  and visible panel scan flicker are different concerns. Physical testing must
  still check animation smoothness, whole-frame flashes, row corruption, and
  ghosting.
- Replaying the FM6373 startup sequence per upload is not a refresh mechanism;
  keep the RP1 PIO init-once default for animation.
- The Pi logged intermittent undervoltage events during testing. Stabilize the
  Pi power path before attributing a coincident flash to the PIO transport.
- The active-3 adapter must still route HUB75E to pin 8 with pin 4 grounded, as
  established in ADRs 0008 and 0009.

## Validation Sequence

1. Confirm the two-panel fade is visually correct at 25% brightness.
2. Run the same fade on one physical 12-panel chain and compare frame cadence,
   whole-chain flashes, and tail-panel corruption.
3. Connect all three 12-panel chains and repeat at no more than 25% brightness
   until the wall power system is sized for higher output.
4. Run Aurora through its Python binding with `rp1_pio: 1` and confirm that the
   native and Python paths produce the same output.
5. Only after those gates pass, pin the fork commit and change the production
   wall config from `rp1_pio: 0` to `rp1_pio: 1`.

## Consequences

- RP1 PIO removes Linux scheduling from individual GPIO edges and reduces the
  refresh worker to command generation plus DMA submission.
- Frame transfer time now follows the FM6373C clock limit rather than kernel
  jitter, but the single-controller full-wall update ceiling is below Aurora's
  current 35 fps render target.
- If 17-18 updates per second is not visually adequate, the next architecture
  step is multiple synchronized controllers or a receiver-card system, not an
  out-of-spec DCLK increase.
