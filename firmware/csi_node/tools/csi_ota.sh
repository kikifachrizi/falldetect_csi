#!/usr/bin/env bash
# OTA lewat WiFi: kirim firmware ke node csi_node.
# Pakai: tools/csi_ota.sh <ip-node> [firmware.bin]
# Syarat: komputer pengirim ada di jaringan router CSI (WiFi csi-lab atau kabel LAN ke router).
set -euo pipefail
IP=${1:?pakai: csi_ota.sh <ip-node> [firmware.bin]}
BIN=${2:-$(dirname "$0")/../build/csi_node.bin}
echo "sebelum: $(curl -s -m 3 http://$IP/info)"
curl -sS -m 120 -H 'Content-Type: application/octet-stream' --data-binary @"$BIN" "http://$IP/ota"
for i in $(seq 1 30); do sleep 2; R=$(curl -s -m 2 "http://$IP/info" || true); [ -n "$R" ] && { echo "sesudah: $R"; exit 0; }; done
echo "node belum muncul lagi setelah 60 s (cek serial; firmware gagal = otomatis rollback)"; exit 1
