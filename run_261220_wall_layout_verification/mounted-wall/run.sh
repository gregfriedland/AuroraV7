#!/bin/bash
set -euo pipefail

self="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/$(basename "${BASH_SOURCE[0]}")"
directory=$(dirname "$self")
host=debian@aurora.local
# Validate outer syntax and both remote scripts before creating any terminal.
bash -n "$self"
for marker in DEMO CONTROL; do
  rtk proxy awk -v marker="$marker" 'active && $0 == marker {exit} active {print} index($0, "<<\047" marker "\047") {active=1; found=1} END {if (!found) exit 1}' "$self" | bash -n
done
init_once=0

if [[ ${1:-} == --demo ]]; then
  tag=$2
  init_once=$3
  trial=$4
  [[ $trial =~ ^(study|cube4)$ ]]
  rtk proxy ssh -o BatchMode=yes -o ConnectTimeout=30 -o StrictHostKeyChecking=yes "$host" bash -s -- "$tag" "$init_once" "$trial" <<'DEMO' | tee "$directory/timing-run-$tag.log"
set -euo pipefail
tag=$1
init_once=$2
[[ $tag =~ ^[0-9TZ-]+$ ]]
[[ $init_once == 0 || $init_once == 1 ]]
base=/home/debian/AuroraV7/run_261220_wall_layout_verification_9ebfb801
run=$base/timing-run-$tag
demo=$base/mounted-wall/line-test
exec 9>"$base/driver.lock"
flock -n 9 || { echo 'BLOCKED: another test owns the lock'; exit 1; }
if sudo -n fuser /dev/gpiomem0 /dev/gpiomem4 /dev/mem; then
  echo 'BLOCKED: GPIO is owned'; exit 1
fi
if pgrep -af 'python-pio-fade-test[.]py|fm6373c-command-probe|examples-api-use/demo|demo-cube-corrected|demo-cube-init-cycle47|demo-cube-motion-aa-cycle47-2x|mochi-rotate|aurora_web'; then
  echo 'BLOCKED: another driver is running'; exit 1
fi
if systemctl is-active --quiet aurora-web.service; then
  echo 'BLOCKED: Aurora service is running'; exit 1
fi
sha256sum -c "$base/mounted-wall/hashes"
strings "$demo" | grep -x SPWM_EXPERIMENTAL_FM6373_SYNC8
mkdir -m700 "$run"
cd "$run"
# Matches wall_mapper(): output row pairs 1,0,2; rotate alternate rows 180 degrees.
mapper='Remap:640,384|512,128n|384,128n|256,128n|128,128n|0,128n|0,192s|128,192s|256,192s|384,192s|512,192s|512,0n|384,0n|256,0n|128,0n|0,0n|0,64s|128,64s|256,64s|384,64s|512,64s|512,256n|384,256n|256,256n|128,256n|0,256n|0,320s|128,320s|256,320s|384,320s|512,320s'
args=(-D12 --led-rows=64 --led-cols=128 --led-chain=10 --led-parallel=3 --led-scan-mode=0 --led-gpio-mapping=regular --led-brightness=25 --led-slowdown-gpio=0 --led-pwm-bits=11 --led-pwm-dither-bits=0 --led-limit-refresh=60 --led-no-busy-waiting --led-panel-type=fm6373 --led-spwm-row-addr-type=0 --led-rp1-pio=0 --led-pixel-mapper="$mapper" swap)
printf 'started=%s init_sequence_once=%s log=%s\n' "$(date -Is)" "$init_once" "$run/demo.log" | tee "$run/launched.txt"
set +e
sudo -n env SPWM_OE_DURING_UPLOAD_CLK_COUNT=320 LINE_TRIAL="$3" SPWM_INIT_SEQUENCE_ONCE="$init_once" SPWM_AUTO_TUNE_OE_GAPS=0 SPWM_EXPERIMENTAL_FM6373_SYNC8=1 timeout --preserve-status --signal=TERM --kill-after=10s 85s taskset -c 3 chrt --fifo 90 /bin/bash -c 'pidfile=$1; shift; printf "%s\n" "$$" > "$pidfile"; exec stdbuf -oL -eL "$@"' bash "$run/demo.pid" "$demo" "${args[@]}" 2>&1 | tee "$run/demo.log"
result=${PIPESTATUS[0]}
set -e
printf 'finished=%s exit_code=%s\n' "$(date -Is)" "$result" | tee "$run/result.txt"
exit "$result"
DEMO
  exit
fi

if [[ $# != 1 || ! $1 =~ ^(study|cube4)$ ]]; then
  echo 'Expected study or cube4'
  exit 2
fi

tag="$(date -u +%Y%m%dT%H%M%SZ)-$$"
created=$(rex run --label 'Wall timing study' --keep-open --focus=false --json --shell=none -- /bin/bash "$self" --demo "$tag" "$init_once" "$1")
printf '%s\n' "$created"
block=$(printf '%s\n' "$created" | rtk proxy jq -er '.block_ids[0]')
printf 'Local log: %s/timing-run-%s.log\n' "$directory" "$tag"

# Preserve FIFO initialization, then normalize both threads after the first cube frame settles.
rtk proxy ssh -o BatchMode=yes -o ConnectTimeout=30 -o StrictHostKeyChecking=yes "$host" sudo -n taskset -c 0-2 bash -s -- "$tag" "$init_once" <<'CONTROL'
set -euo pipefail
tag=$1
init_once=$2
[[ $tag =~ ^[0-9TZ-]+$ ]]
[[ $init_once == 0 || $init_once == 1 ]]
base=/home/debian/AuroraV7/run_261220_wall_layout_verification_9ebfb801
run=$base/timing-run-$tag
expected=$base/mounted-wall/line-test
pid=
verified=0
normalized=0
start_ticks=
cleanup() {
  if [[ $verified == 1 && $normalized == 0 && -r /proc/$pid/stat ]]; then
    if [[ $(readlink -f "/proc/$pid/exe") == "$expected" && $(awk '{print $22}' "/proc/$pid/stat") == "$start_ticks" ]]; then
      kill -TERM "$pid"
    fi
  fi
}
trap cleanup EXIT
ready=0
for attempt in $(seq 1 200); do
  if [[ -r $run/demo.pid ]]; then
    pid=$(cat "$run/demo.pid")
    [[ $pid =~ ^[0-9]+$ ]]
    if [[ $(readlink -f "/proc/$pid/exe") == "$expected" ]]; then
      start_ticks=$(awk '{print $22}' "/proc/$pid/stat")
      verified=1
      count=$(ps -L -p "$pid" -o tid= | wc -l)
      if [[ $count -ge 2 ]] && grep -q "^Size: 640x384[.] Hardware gpio mapping: regular$" "$run/demo.log" && grep -q "Press <CTRL-C>" "$run/demo.log"; then
        ready=1
        break
      fi
    fi
  fi
  sleep 0.05
done
[[ $ready == 1 ]] || { echo 'BLOCKED: verified native refresh thread did not become ready'; exit 1; }
ps -L -p "$pid" -o pid,tid,psr,cls,rtprio,stat,comm | tee "$run/startup-scheduling.txt"
sleep 3
tr '\000' '\n' < "/proc/$pid/environ" | grep -x "SPWM_INIT_SEQUENCE_ONCE=$init_once"
tr '\000' '\n' < "/proc/$pid/environ" | grep -x SPWM_AUTO_TUNE_OE_GAPS=0
tr '\000' '\n' < "/proc/$pid/environ" | grep -x SPWM_OE_DURING_UPLOAD_CLK_COUNT=320
tr '\000' '\n' < "/proc/$pid/environ" | grep -x SPWM_EXPERIMENTAL_FM6373_SYNC8=1
[[ $(readlink -f "/proc/$pid/exe") == "$expected" ]]
[[ $(awk '{print $22}' "/proc/$pid/stat") == "$start_ticks" ]]
printf 'utc=%s pid=%s command=chrt --all-tasks --other --pid 0\n' "$(date -u +%Y-%m-%dT%H:%M:%S.%NZ)" "$pid" | tee "$run/scheduling.txt"
chrt --all-tasks --other --pid 0 "$pid"
printf 'utc=%s pid=%s command=taskset -pc 0-2 main-thread-only\n' "$(date -u +%Y-%m-%dT%H:%M:%S.%NZ)" "$pid" | tee -a "$run/scheduling.txt"
taskset -pc 0-2 "$pid" | tee -a "$run/scheduling.txt"
count=0
for task in /proc/"$pid"/task/*; do
  tid=${task##*/}
  chrt -p "$tid" | grep -q SCHED_OTHER
  affinity=$(awk '$1 == "Cpus_allowed_list:" {print $2}' "$task/status")
  if [[ $tid == "$pid" ]]; then
    [[ $affinity == 0-2 ]]
  else
    [[ $affinity == 3 ]]
  fi
  printf 'tid=%s policy=SCHED_OTHER affinity=%s\n' "$tid" "$affinity" | tee -a "$run/scheduling.txt"
  count=$((count + 1))
done
[[ $count == 2 ]]
normalized=1
printf 'Verified %s threads NORMAL: main CPU0-2, refresh CPU3; log=%s/demo.log\n' "$count" "$run"
CONTROL

for attempt in $(seq 1 80); do
  state=$(rex block call -b "$block" process '{}')
  result=$(printf '%s\n' "$state" | rtk proxy jq -r 'if .last_exit == null then "running" else .last_exit.exit_code end')
  if [[ $result != running ]]; then
    [[ $result == 0 ]] || { printf 'Native test exited %s; inspect %s\n' "$result" "$block" >&2; exit 1; }
    printf 'Completed: native demo exited 0; local log=%s/timing-run-%s.log\n' "$directory" "$tag"
    exit 0
  fi
  sleep 2
done
echo 'Terminal wait deadline reached; the remote native command has its own 85-second safety timeout.' >&2
exit 1
