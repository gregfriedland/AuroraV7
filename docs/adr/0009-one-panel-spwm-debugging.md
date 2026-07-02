# ADR 0009: One-Panel SPWM Debugging for 6373C + 32019 Panels

**Status:** Proposed  
**Date:** 2026-06-27

## Context

ADR 0008 selected `kingdo9/rpi-rgb-led-matrix_pwm_experiment` as the
experimental Raspberry Pi direct-drive library for the 6373C + 32019 HUB75E
panels. One-panel bring-up is now the active debugging scope before returning
to multi-panel chains or the full 30-panel wall.

The current clean fork checkout on the Raspberry Pi is:

```text
path: /home/debian/spwm_panel_test_260627/rpi-rgb-led-matrix-spwm-git
repo: https://github.com/kingdo9/rpi-rgb-led-matrix_pwm_experiment.git
branch: master
commit: f17b6378bdf6d21151b3beb4f7d2d8c5f763ad87
```

The panel is tested through the hzeller active-3 adapter. The adapter must
route HUB75E `E` to pin 8, with pin 4 grounded, as documented in ADR 0008.

## Known Baseline

Use the ADR 0008 profile as the baseline unless a specific diagnostic says
otherwise:

```text
--led-rows=64
--led-cols=128
--led-chain=1
--led-parallel=1
--led-scan-mode=0
--led-gpio-mapping=regular
--led-brightness=50
--led-slowdown-gpio=0
--led-pwm-bits=11
--led-pwm-dither-bits=0
--led-limit-refresh=60
--led-no-busy-waiting
--led-panel-type=fm6373
--led-spwm-row-addr-type=0
--led-rp1-pio=0
```

Keep `--led-no-busy-waiting` in the baseline. Omitting it forces the refresh
thread to busy-wait and brought back the approximately 1 Hz flicker in the
current one-panel test.

## Findings So Far

1. **E-line wiring was required.** Before soldering the adapter `E` line to
   HUB75 pin 8, output showed large blank horizontal bands. After pin 8 was
   soldered and pin 4 left grounded, full-height output became possible.

2. **`--led-spwm-row-addr-type=0` is the only viable row transport found so
   far.** Row-address type `1` produced two horizontal lines and is not useful
   for these panels in the current wiring.

3. **`--led-slowdown-gpio=1` made output worse.** On this Pi 5 + active-3
   setup, slowdown `0` remains the baseline.

4. **Shared ground matters.** After fixing the shared ground line, one-panel
   fade output improved substantially. Ground integrity should be treated as a
   prerequisite before interpreting software timing results.

5. **Clean git checkout is required for driver debugging.** Earlier tarball
   test trees were modified with temporary diagnostics. Active testing now uses
   the clean git checkout above. Custom test programs may still exist as
   untracked files, but the fork library source should remain clean unless a
   deliberate patch is being tested.

6. **Custom fade tests are not stock fork tests.** `fade-white-loop-test` and
   `static-gray-test` are custom local diagnostics. Stock fork behavior should
   be validated with `examples-api-use/demo`.

7. **The custom full-panel fade mostly works on one panel after the ground
   fix, but low-brightness glitching remains.** The custom fade sleeps 8 ms per
   pixel-value step, but `--led-limit-refresh=60` caps visible update cadence
   near 60 Hz.

8. **Stock `demo -D0` initially looked good, then developed row-phase
   corruption.** The user observed lines from the second 16-row band being
   drawn over the first 16-row band. The effect changed over time, sometimes
   improving and sometimes worsening. This points to row-phase drift or timing
   jitter rather than a fixed coordinate mapping error.

9. **Disabling SPWM auto-tune did not obviously eliminate flicker in the custom
   fade.** `SPWM_AUTO_TUNE_OE_GAPS=0` is still worth testing with stock demos,
   but it is not yet a confirmed fix.

10. **Busy-waiting brought back the 1 Hz flicker.** Running stock `demo -D0`
    without `--led-no-busy-waiting` did not fix the row-band overlay and
    reintroduced the approximately 1 Hz flicker. Restoring
    `--led-no-busy-waiting` removed that flicker while the band overlay
    remained.

11. **One-clock `OE`/`SWITCH` pulses are not viable.** Shortening
    `SPWM_OE_CLK_LENGTH` and `SPWM_FIRST_OE_CLK_LENGTH` to `1` caused horizontal
    black bands and likely pushed the panel scanner into a bad phase.

12. **The FM6373C PDF is a short-form datasheet, not a programming manual.** It
    confirms `SDI`, `DCLK`, `LE`, `SWITCH`, internal GCLK generation, 1-64 scan
    support, and a 15 MHz maximum DCLK, but it does not provide the hidden
    register map or init command words.

13. **The sparse row-band test isolates the latest artifact to the `E` bit.**
    The test lights rows `0-7` red, `24-31` green, `32-39` blue, and `56-63`
    white. After a cold start it is initially correct, then rows `8-15` start
    showing green bleed from rows `24-31`. That is a `-16` row offset, exactly
    the address weight of the HUB75E `E` line.

14. **The latest failure is time/temperature dependent.** After a cold
    approximately 10 minute wait, the sparse row-band test starts clean and
    begins to fail after roughly 10 seconds. A quick Pi + panel PSU reboot
    reproduces the green bleed immediately. A continuity beep between pin 8
    (`E`) and GND appears only when the panel power supply is on, and disappears
    when the power supply is off; treat that as a powered-circuit measurement
    artifact, not proof of a hard short.

15. **The two-parallel-chain test showed immediate banding on the second
    output.** The repeated sparse row-band test was run with
    `--led-parallel=2`, `--led-chain=1`, and the same baseline timing flags.
    The second connected panel showed the banding bug immediately even though
    that output had not been exercised in the prior one-chain test. This makes a
    single warmed-up panel-only fault less likely and increases suspicion on the
    adapter/Pi output path, shared signal timing, shared power/ground behavior,
    or a parallel-output-specific mapping/timing issue.

16. **High airflow on the Pi/adapter did not change the failure.** Pointing a
    fan at the adapter/Pi on high speed had no observed effect. This weakens the
    hypothesis that bulk Pi or adapter-board temperature alone is the trigger,
    but it does not rule out local heating at a solder bridge, connector contact,
    panel input receiver, ribbon, or power/ground return path.

17. **A conventional 64x32 non-PWM control panel showed load-dependent blue
    flicker.** An older 64x32 HUB75 panel was connected to chain 1 and driven
    with the standard non-SPWM path, without `--led-panel-type=fm6373` and
    without SPWM row-address flags. A custom sparse fade lit rows `0-7` red and
    rows `24-31` green, with rows `8-23` blank. At
    `--led-brightness=100`, the user observed rare flicker on a single blue row
    near the maximum intensity point of the fade cycle, even though no blue was
    commanded. Repeating the same test at `--led-brightness=50` eliminated the
    visible flicker. Since a 64x32 1/16-scan panel does not use the `E` line,
    this is evidence for a separate load/signal-integrity or power/ground issue
    under peak current, not only the 128x64 panel's `E`-bit problem.

18. **`--led-slowdown-gpio=1` worsened the 64x32 control-panel blue-row
    artifact.** After shortening the Pi-to-power-supply ground, the
    full-brightness 64x32 sparse fade still showed a single blue edge-row
    flicker near peak brightness. Repeating the same test with only
    `--led-slowdown-gpio=1` changed made it flicker twice per fade cycle: once
    at peak and once on the way down. For this control-panel artifact, slowdown
    `1` is not a fix and may reduce timing margin.

19. **Lowering the refresh cap did not remove the 64x32 blue-row artifact.**
    Repeating the full-brightness 64x32 sparse fade with
    `--led-slowdown-gpio=0` and `--led-limit-refresh=30` made the entire display
    visibly flicker in a steady low-refresh way, but the single blue-row flicker
    still occurred at maximum fade brightness. This makes the artifact unlikely
    to be fixed by a simple frame-rate cap.

20. **A 10-panel 64x32 non-SPWM chain showed rare tail-panel row flicker.**
    Ten conventional 64x32 HUB75 panels were connected on chain 1 and driven at
    `--led-brightness=50`, `--led-rgb-sequence=RBG`,
    `--led-limit-refresh=60`, and full PWM depth. The user observed very slight,
    infrequent flicker on random red rows of the 10th panel. Unlike the earlier
    one-panel full-brightness artifact, this was much less visible, was not tied
    to maximum fade brightness, and was not synchronized with the current phase.
    This points more toward accumulated chain-end signal margin, inter-panel
    ribbon/contact quality, tail-panel power/ground quality, or Linux scheduling
    jitter than toward the peak-current single-panel artifact.

## Current Hypothesis

The remaining one-panel failure is most likely an `E`-path physical or timing
issue. Rows `24-31` leaking into rows `8-15` is exactly the difference between
`E=1` and `E=0`, so the high row-address bit is the primary suspect.

Because the corruption evolves with warm-up, it is unlikely to be a fixed
geometry, mapper, or row-address mode. The leading suspects are:

- marginal/cold solder joint on the pin 8 `E` path,
- temperature-dependent leakage or crosstalk between pin 8 (`E`) and nearby
  ground copper/pin 4,
- ribbon/IDC connector intermittency on the `E` conductor,
- `E` setup/hold timing violation that worsens as the panel/adapter warms,
- parallel-output timing or GPIO-bank interaction when `--led-parallel=2` is
  enabled,
- load-dependent signal integrity or power/ground noise that can couple into
  color data lines even on non-SPWM 64x32 panels,
- FM6373C-specific row-change semantics that differ from the fork's FM6373
  profile.

## Next Tests

Prioritize no-resolder hardware isolation of the `E` path before more driver
timing experiments.

### E Path Thermal Test

When green bleed appears on rows `8-15`, cool and warm only the `E` solder/jump
area:

- Use freeze spray or inverted canned air briefly on the `E` joint. If the green
  bleed clears quickly, the joint or nearby leakage path is temperature
  sensitive.
- Use gentle warm air to reproduce the bleed from a cold-good state. If it can
  be induced locally, the problem is physical around that area.

### Power-Off Resistance Checks

Continuity mode is not reliable while any part of the panel circuit is powered.
With Pi and panel power fully off:

- Measure resistance from adapter HUB75 pin 8 to GND with the ribbon
  disconnected.
- Repeat with the ribbon connected and panel unpowered.
- Flex the solder joint, adapter, and ribbon while watching resistance.
- A near-zero or jumping low resistance only when warm points to a physical
  `E` fault.

### Signal Capture

If the physical checks are inconclusive, capture A-E with a logic analyzer or
scope during warm-up. A clean `A-D` set with a weak, floating, or noisy `E`
line confirms the diagnosis.

### Peak-Current Power Integrity

The 64x32 non-SPWM control panel showed rare uncommanded blue-row flicker at
`--led-brightness=100`, but not at `--led-brightness=50`. If full-brightness
artifacts recur, treat local power integrity as a first-class mitigation:

- Add bulk capacitance near the panel power input, starting with a
  1000-2200 uF electrolytic rated above 5 V, plus local ceramic decoupling if
  available.
- Keep panel 5 V and GND leads short and heavy enough for the expected current.
- Tie Pi/adapter signal ground and panel power ground together with a short,
  low-impedance connection near the panel power input or power distribution
  point.
- Keep HUB75 ribbon cables away from high-current 5 V/GND wiring where
  practical.

### Software Timing Fallback

Only if the `E` path checks out electrically, repeat the sparse row-band test
with lower refresh caps:

```text
--led-limit-refresh=45
--led-limit-refresh=30
```

Expected observation:

- Improvement at lower caps implies an `E` setup/hold timing issue rather than a
  physical intermittent.

### OE Timing Sweep

If lower refresh helps or band brightness remains uneven, sweep one variable at
a time:

```text
SPWM_OE_CLK_LENGTH
SPWM_OE_AFTER_UPLOAD_CLK_COUNT
SPWM_OE_DURING_UPLOAD_CLK_COUNT
SPWM_FIRST_OE_CLK_LENGTH
SPWM_FRAME_END_SLEEP_US
```

Do not return to one-clock pulses.

## Decisions

- Keep ADR 0008 as the broad fork-selection and 30-panel configuration ADR.
- Use this ADR as the one-panel bring-up/debugging record.
- Prefer stock fork demos (`demo -D0`, `-D4`, `-D5`, `-D12`) when deciding
  whether the fork/library is stable.
- Use custom tests only for targeted reproduction after stock demo behavior is
  understood.
- Treat the sparse row-band test as the primary `E` line diagnostic until the
  physical `E` path is proven stable.

## Open Questions

- Is the pin 8 `E` solder/jumper path temperature sensitive?
- Does cooling or warming only the `E` joint change the green bleed?
- Does lowering `--led-limit-refresh` prevent the `E=1` to `E=0` bleed after
  the physical path is verified?
- Are FM6373C `SWITCH` semantics different enough from the fork's FM6373
  profile to require a new `fm6373c` profile?
- Is there a receiver-card config or vendor programming note that exposes the
  FM6373C register words for these panels?
