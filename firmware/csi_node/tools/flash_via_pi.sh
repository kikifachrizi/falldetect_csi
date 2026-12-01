#!/usr/bin/env bash
# Flash lewat USB yang tercolok di Pi (jalur cadangan, tetap jalan walau firmware/WiFi rusak).
# Pakai: PI=raspi tools/flash_via_pi.sh /dev/csi_rx1 [full]
#   tanpa "full" = hanya app (cepat). "full" = bootloader + tabel partisi + app (wajib saat pertama pindah ke csi_node).
# Syarat di Pi: pip install esptool (mis. di ~/venvs/esp), dan stop perekam dulu (port tidak boleh dipakai 2 program).
set -euo pipefail
PORT=${1:?pakai: flash_via_pi.sh /dev/csi_rxN [full]}
PI=${PI:-raspi}; ESPTOOL=${ESPTOOL:-'~/venvs/esp/bin/esptool.py'}
B=$(dirname "$0")/../build
ssh "$PI" 'mkdir -p ~/csi_fw/bootloader ~/csi_fw/partition_table'
scp -q "$B/csi_node.bin" "$B/ota_data_initial.bin" "$PI":~/csi_fw/
scp -q "$B/bootloader/bootloader.bin" "$PI":~/csi_fw/bootloader/
scp -q "$B/partition_table/partition-table.bin" "$PI":~/csi_fw/partition_table/
ARGS="--chip esp32s3 -p $PORT -b 460800 --before default_reset --after hard_reset write_flash --flash_mode dio --flash_size 2MB --flash_freq 80m"
if [ "${2:-}" = full ]; then
  FILES="0x0 bootloader/bootloader.bin 0x8000 partition_table/partition-table.bin 0xd000 ota_data_initial.bin 0x10000 csi_node.bin"
else
  FILES="0x10000 csi_node.bin 0xd000 ota_data_initial.bin"
fi
ssh "$PI" "cd ~/csi_fw && $ESPTOOL $ARGS $FILES"
