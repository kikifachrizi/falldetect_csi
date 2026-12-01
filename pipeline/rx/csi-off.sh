#!/bin/bash
# Back to normal WiFi (stock firmware, NetworkManager). Reconnects only WiFi profiles with autoconnect=yes;
# starts net-watchdog only if it is enabled (RX are LAN-only since 30-11, TelU-Guest disabled).
set -u
ip link del mon0 2>/dev/null
update-alternatives --auto cyfmac43455-sdio.bin >/dev/null
modprobe -r brcmfmac_wcc brcmfmac_cyw brcmfmac 2>/dev/null; modprobe brcmfmac
for i in $(seq 20); do ip link show wlan0 >/dev/null 2>&1 && break; sleep 1; done
rfkill unblock wifi; nmcli radio wifi on; nmcli dev set wlan0 managed yes; nmcli dev set wlan0 autoconnect yes
ok=0
for try in 1 2; do
  sleep 4; nmcli dev wifi rescan ifname wlan0 >/dev/null 2>&1; sleep 3
  for c in $(nmcli -t -f NAME,AUTOCONNECT,TYPE con show | awk -F: '$2=="yes" && $3=="802-11-wireless"{print $1}'); do
    nmcli -w 25 con up "$c" ifname wlan0 >/dev/null 2>&1 && { ok=1; break 2; }
  done
done
systemctl is-enabled -q net-watchdog.service && systemctl start net-watchdog.service
echo "CSI mode OFF (ok=$ok): $(nmcli -t -f NAME,DEVICE con show --active | grep wlan0)"
