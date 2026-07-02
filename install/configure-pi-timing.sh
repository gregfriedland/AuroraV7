#!/bin/bash
# Configure Raspberry Pi timing settings for direct HUB75 output.

set -euo pipefail

ISOLATED_CPU="${AURORA_ISOLATED_CPU:-3}"
CMDLINE_FILE="${AURORA_CMDLINE_FILE:-}"

if [ -z "$CMDLINE_FILE" ]; then
    if [ -f /boot/firmware/cmdline.txt ]; then
        CMDLINE_FILE=/boot/firmware/cmdline.txt
    elif [ -f /boot/cmdline.txt ]; then
        CMDLINE_FILE=/boot/cmdline.txt
    fi
fi

if [ -z "$CMDLINE_FILE" ] || [ ! -f "$CMDLINE_FILE" ]; then
    echo "No Raspberry Pi cmdline.txt found; skipping CPU isolation."
else
    echo "Configuring CPU isolation in $CMDLINE_FILE for CPU $ISOLATED_CPU..."
    current_cmdline="$(tr -d '\n' < "$CMDLINE_FILE")"
    read -r -a cmdline_parts <<< "$current_cmdline"

    for option_name in isolcpus nohz_full rcu_nocbs; do
        option_value="${option_name}=${ISOLATED_CPU}"
        found=0
        for i in "${!cmdline_parts[@]}"; do
            if [[ "${cmdline_parts[$i]}" == "${option_name}="* ]]; then
                cmdline_parts[$i]="$option_value"
                found=1
            fi
        done
        if [ "$found" -eq 0 ]; then
            cmdline_parts+=("$option_value")
        fi
    done
    updated_cmdline="${cmdline_parts[*]}"

    if [ "$updated_cmdline" != "$current_cmdline" ]; then
        backup="${CMDLINE_FILE}.aurora-backup-$(date +%Y%m%d-%H%M%S)"
        sudo cp "$CMDLINE_FILE" "$backup"
        printf '%s\n' "$updated_cmdline" | sudo tee "$CMDLINE_FILE" >/dev/null
        echo "Updated $CMDLINE_FILE; backup written to $backup"
        echo "Reboot required for CPU isolation to take effect."
    else
        echo "CPU isolation options already present."
    fi
fi

echo "Installing performance-governor systemd unit..."
sudo cp "$(dirname "$0")/aurora-performance-governor.service" /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable aurora-performance-governor.service
sudo systemctl start aurora-performance-governor.service

echo "Aurora Pi timing configuration complete."
