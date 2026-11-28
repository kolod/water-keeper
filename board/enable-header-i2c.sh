#!/bin/bash
# Enable header TWI2 (/dev/i2c-2) and TWI7 (/dev/i2c-7). Reboot afterwards.
set -euo pipefail

if [[ $EUID -ne 0 ]]; then
	echo "Run as root: sudo $0" >&2
	exit 1
fi

here=$(cd "$(dirname "$0")" && pwd)
armbian-add-overlay "${here}/twi2-twi7.dts"

install -d /etc/udev/rules.d
cat > /etc/udev/rules.d/99-i2c.rules << 'EOF'
KERNEL=="i2c-[0-9]*", GROUP="i2c", MODE="0660"
EOF
udevadm control --reload-rules
udevadm trigger --subsystem-match=i2c-dev

echo "Overlay installed. Reboot so /dev/i2c-2 and /dev/i2c-7 appear."
