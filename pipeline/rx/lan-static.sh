#!/bin/bash
# Usage: sudo ./lan-static.sh <ip/cidr>   e.g. 192.168.51.11/24
# Point-to-point wired link to the host Pi. Profile is not bound to an interface name,
# so it works on eth0 or a USB-Ethernet adapter. Never becomes default route (internet stays on Wi-Fi).
set -e; ADDR=$1
nmcli con mod "Wired connection 1" connection.autoconnect no 2>/dev/null || true
nmcli con down "Wired connection 1" >/dev/null 2>&1 || true
nmcli con show rx-lan >/dev/null 2>&1 && nmcli con delete rx-lan >/dev/null
nmcli con add type ethernet con-name rx-lan ifname "" connection.autoconnect yes connection.autoconnect-priority 50 \
  ipv4.method manual ipv4.addresses "$ADDR" ipv4.never-default yes ipv6.method link-local >/dev/null
nmcli con up rx-lan >/dev/null 2>&1 || echo "(no cable yet - profile will activate when plugged)"
install -m 644 "$(dirname "$0")/nftables.conf" /etc/nftables.conf && nft -f /etc/nftables.conf
echo "LAN_OK $ADDR"
