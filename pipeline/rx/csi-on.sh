#!/bin/bash
# Switch wlan0 into nexmon_csi capture mode. WiFi/tunnel go DOWN; reach this RX over LAN via host.
# usage: sudo csi-on <chanspec e.g. 36/20> [mac1,mac2 ...]   (no MAC = CSI from every frame on that channel)
set -eu
CH=${1:?chanspec, e.g. 36/20}; MAC=${2:-}
FW=/usr/lib/firmware/nexmon/brcmfmac43455-sdio.bin
[ -f "$FW" ] || { echo "nexmon firmware missing: $FW"; exit 1; }
ARGS=(-c "$CH" -C 1 -N 1); [ -n "$MAC" ] && ARGS+=(-m "$MAC")
P=$(/usr/local/bin/makecsiparams "${ARGS[@]}")
systemctl stop net-watchdog.service || true
nmcli dev disconnect wlan0 || true
nmcli dev set wlan0 managed no
nmcli radio wifi off; rfkill unblock wifi
update-alternatives --install /usr/lib/firmware/cypress/cyfmac43455-sdio.bin cyfmac43455-sdio.bin "$FW" 30 >/dev/null
update-alternatives --set cyfmac43455-sdio.bin "$FW" >/dev/null
modprobe -r brcmfmac_wcc brcmfmac_cyw brcmfmac 2>/dev/null || true
modprobe brcmfmac; sleep 3
ip link set wlan0 up; iw dev wlan0 set power_save off || true
nexutil -Iwlan0 -s500 -b -l34 -v"$P"
nexutil -Iwlan0 -m1
echo "CSI mode ON: chanspec=$CH mac=${MAC:-any} params=$P chip=$(nexutil -Iwlan0 -k 2>&1)"
echo "capture: tcpdump -i wlan0 -w - dst port 5500"
