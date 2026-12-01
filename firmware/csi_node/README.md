# csi_node — firmware RX CSI (ESP32-S3) + OTA

Turunan `esp-csi/examples/get-started/csi_recv_router` (contoh asli tidak diubah).
Format baris `CSI_DATA` sama → `scripts/csi_record.py` dan `csi_plot.py` tetap jalan.

## Build (PC aiserver)
    get_idf            # atau: . ~/csi_ws/src/esp-idf/export.sh
    cd ~/csi_ws/firmware/csi_node && idf.py build

## Pertama kali (wajib via USB, karena tabel partisi berubah)
    idf.py -p /dev/ttyACM0 flash                 # di PC, atau:
    PI=raspi tools/flash_via_pi.sh /dev/csi_rx1 full
Lalu beri nama (IP dilihat dari baris CSI_NODE / log boot):
    curl "http://<ip>/set?name=rx1"

## Update berikutnya
| Jalur | Perintah | Kapan |
|---|---|---|
| OTA WiFi | `tools/csi_ota.sh <ip>` | normal; pengirim harus di jaringan router CSI |
| USB via Pi | `PI=raspi tools/flash_via_pi.sh /dev/csi_rx1` | cadangan bila WiFi/firmware rusak |

Firmware OTA yang crash / tidak bisa konek WiFi → otomatis kembali ke versi lama (rollback).

## Endpoint HTTP
| URL | Fungsi |
|---|---|
| `/info` | JSON: nama, fw, IP, RSSI, kanal, rate, paket, partisi |
| `/set?name=rx1&rate=100&serial=1&udp=IP:PORT\|off` | simpan ke NVS lalu restart |
| `/reboot` | restart |
| `POST /ota` | body = `build/csi_node.bin` |

Tanpa password (jaringan CSI terisolasi). Jangan sambungkan router CSI ke internet.
