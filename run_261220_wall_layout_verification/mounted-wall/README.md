# Mounted LED wall: FM6373C timing checkpoint

This is the independent test, not a change to the Aurora service. Thirty
128x64 panels form a 640x384 wall. The top, middle and bottom row pairs
use ports 2, 1 and 3 respectively. Each ten-panel chain starts at the
right, runs left and returns right with the lower panels rotated 180 degrees.

## Rebuild

Use the PWM fork with commit c8657616ca4ac3c2876055c152099edd0ce5e0bd
(spwm-rp1-pio-dma). From that checkout create the base archive:

```sh
rtk git archive --format=tar.gz -o "$HOME/wall-base.tar.gz" c8657616ca4ac3c2876055c152099edd0ce5e0bd
```

From this directory on the Mac, with SSH access to debian@aurora.local:

```sh
base=AuroraV7/run_261220_wall_layout_verification_9ebfb801
rtk proxy ssh debian@aurora.local "mkdir -p $base/mounted-wall"
rtk proxy rsync -a build.sh lib examples-api-use "$HOME/wall-base.tar.gz" debian@aurora.local:$base/mounted-wall/
rtk proxy ssh debian@aurora.local "cd $base/mounted-wall && bash build.sh wall-base.tar.gz"
```

Build once in a fresh directory. The script checks the archive commit and
the two complete source files before compiling. It refuses to reuse stage.
The launcher uses Rex and RTK on the Mac, the existing shared driver lock
on the Pi, and passwordless sudo. Keep Aurora stopped. Run one at a time:

- `bash run.sh study`: 60 alternating line positions.
- `bash run.sh cube4`: 60 seconds of double-speed rotation.

## Evidence and limits

Both tests use 25% brightness, direct GPIO, repeated initialization,
sync8 spacing, disabled automatic gap tuning and normal scheduling after
startup (refresh on CPU 3, drawing on CPUs 0-2). The critical setting is
`SPWM_OE_DURING_UPLOAD_CLK_COUNT=320`. Ten panels require 655360 data
clocks, giving 2048 nominal row advances or 64 passes during upload.
This setting is specific to this chain length and reduces brightness.

At 5%, 112 clocks produced multi-frame mixing on 12/12 transitions.
At 320 clocks two 60-transition runs showed none. After restart at 25%
on 2026-12-22, both line positions changed together on all 60 moves:
one blended camera frame per move, never two consecutive mixed frames.
This addresses the observed persistent tearing; it does not establish
hardware double buffering or sub-frame atomicity.

A faint extra cube edge appeared in 6/900 original frames. It did not
recur in 1800 later exposures with a different camera angle. No separate
corner fix is claimed. Recordings and machine-specific logs are not tracked.
