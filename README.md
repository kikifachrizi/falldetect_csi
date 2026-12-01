# csi_ws — Pipeline WiFi CSI Fall Detection (bilik 2×2 m)

Router TP-Link C54 (5 GHz ch36/20 MHz) → 2 Raspi RX (nexmon_csi, mode monitor) → host Raspi (LAN) merekam CSI + video webcam (ground truth).

| Folder | Isi | Framework |
|---|---|---|
| `pipeline/rx/` | Script di RX1 (`firstrx`, Pi 4) & RX2 (`secondrx`, Pi 5): `csi-on/off`, smoketest, build nexmon, provisioning, hardening, chrony | Bash + systemd + NetworkManager, Raspberry Pi OS Bookworm (kernel 6.12) |
| `pipeline/host/` | Host `raspi` (Pi 5, Ubuntu 24.04): `csi-record`, netplan LAN, chrony server, watchdog + login TelU-Guest | Bash, Python, ffmpeg, tcpdump, chrony |
| `pipeline/nexmon-artifacts/` | Hasil build nexmon_csi (firmware bcm43455c0 7_45_189, `nexutil`, `makecsiparams`) + `SHA256SUMS` | biner ARM |
| `analysis/` | Parser & validasi CSI (belum ada) | Python |
| `firmware/csi_node/` | (lama) ESP32-S3 penerima CSI 2.4 GHz + OTA | C, ESP-IDF 5.3.2 |
| `firmware/traffic_gen/` | (cadangan) ESP32-S3 pengirim UDP broadcast 100 Hz | C, ESP-IDF 5.3.2 |
| `scripts/` | (lama) perekam/plot serial ESP32 | Python |

Lokasi terpasang tiap script & penjelasannya: vault Obsidian `Thesis/03_Eksperimen_dan_Setup/` —
"Kode Pipeline CSI - Peta dan Isi Script" dan "Belajar Pipeline CSI Nexmon dari Nol".

## Tidak masuk repo
- `src/`: `git clone -b v5.3.2 --recursive https://github.com/espressif/esp-idf src/esp-idf` (+ esp-csi bila perlu)
- `data/`, rekaman `*.pcap`/`*.mkv` (disimpan di host `~/csi_data/`)
- Rahasia: `sdkconfig`, `sdkconfig.secrets` (password WiFi), kode TelU-Guest (`~/raspi-setup/secrets/`), token Cloudflare.

## Deploy (ringkas)
Script RX: `scp pipeline/rx/<file> raspi:` → dari host `scp` ke `firstrx-lan`/`secondrx-lan` → `sudo install -m 755 <file> /usr/local/sbin/<nama-tanpa-.sh>`.
Host: `scp pipeline/host/csi-record raspi:` → `sudo install -m 755 csi-record /usr/local/bin/`.
