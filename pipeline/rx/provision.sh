#!/bin/bash
# Usage: sudo ./provision.sh <hostname> <cf0-ip>   (run on the RX Pi from the unpacked rx/ dir)
set -e; NAME=$1; CFIP=$2; [ -n "$CFIP" ] || { echo "usage: provision.sh name ip"; exit 1; }
cd "$(dirname "$0")"
# 1. freeze kernel (nexmon_csi builds against this exact kernel)
apt-mark hold linux-image-rpi-v8 linux-image-rpi-2712 linux-headers-rpi-v8 linux-headers-rpi-2712 \
  "linux-image-$(uname -r)" "linux-headers-$(uname -r)" raspi-firmware >/dev/null 2>&1 || true
# 2. TelU-Guest portal + watchdog
install -m 755 telu-login.py telu-capture.py /usr/local/sbin/
install -m 755 net-watchdog.sh /usr/local/sbin/net-watchdog.sh
install -m 600 telu-guest.code /etc/telu-guest.code
cat > /etc/systemd/system/net-watchdog.service <<EOT
[Unit]
Description=Wi-Fi internet watchdog + TelU-Guest portal login (NetworkManager)
After=NetworkManager.service network-online.target
[Service]
ExecStart=/usr/local/sbin/net-watchdog.sh
Restart=always
[Install]
WantedBy=multi-user.target
EOT
# 3. Wi-Fi profiles + cf0
nmcli con mod preconfigured connection.autoconnect-priority 10 || true
nmcli con show TelU-Guest >/dev/null 2>&1 || nmcli con add type wifi ifname wlan0 con-name TelU-Guest ssid TelU-Guest connection.autoconnect yes connection.autoconnect-priority 0 >/dev/null
nmcli con show cf0 >/dev/null 2>&1 || nmcli con add type dummy ifname cf0 con-name cf0 ipv4.method manual ipv4.addresses "$CFIP/32" ipv6.method disabled connection.autoconnect yes >/dev/null
nmcli con up cf0 >/dev/null
# Wi-Fi power saving causes silent link drops on Pi 4 (brcmfmac) -> disable
for c in preconfigured TelU-Guest; do nmcli con mod "$c" 802-11-wireless.powersave 2 2>/dev/null || true; done
# direct-cable LAN: no DHCP server there -> stable link-local only (no endless DHCP retries)
nmcli con mod "Wired connection 1" ipv4.method link-local ipv6.method link-local 2>/dev/null && nmcli con up "Wired connection 1" >/dev/null 2>&1 || true
# 4. cloudflared (token installed separately with set-cf-token)
mkdir -p --mode=0755 /usr/share/keyrings; install -d -m 700 /etc/cloudflared
curl -fsSL https://pkg.cloudflare.com/cloudflare-main.gpg > /usr/share/keyrings/cloudflare-main.gpg
echo "deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared bookworm main" > /etc/apt/sources.list.d/cloudflared.list
apt-get update -qq; DEBIAN_FRONTEND=noninteractive apt-get install -y -qq cloudflared nftables >/dev/null
cat > /etc/systemd/system/cloudflared.service <<EOT
[Unit]
Description=Cloudflare Tunnel ($NAME)
After=network-online.target
Wants=network-online.target
ConditionPathExists=/etc/cloudflared/token
[Service]
Type=notify
ExecStart=/usr/bin/cloudflared --no-autoupdate tunnel run --token-file /etc/cloudflared/token
Restart=on-failure
RestartSec=5s
[Install]
WantedBy=multi-user.target
EOT
install -m 755 set-cf-token /usr/local/sbin/set-cf-token
# 5. hardening files (activated by harden-apply)
install -m 644 nftables.conf /etc/nftables.conf.rx
install -m 644 sshd-hardening.conf /etc/ssh/sshd_config.d/10-hardening.conf.rx
systemctl daemon-reload; systemctl enable --now net-watchdog >/dev/null 2>&1
echo "PROVISION_OK $NAME cf0=$CFIP"
