---
created: 2026-11-29
tags: [thesis, topik-2, wifi-csi, nexmon, raspi4, raspi5, 5ghz, bilik, experimental-setup]
status: rancangan-aktif — menunggu verifikasi boot RX1 & RX2
terkait:
  - "[[202611291525_Keenan 2020 - Experimental Setup dan Pipeline CSI Fall Detection]]"
  - "[[202611251000_Setup CSI Bilik - Penempatan Sensor, 3D, dan Skenario Uji]]"
  - "[[202611260723_Catatan Bimbingan Kiki - Target Nov 2026 - Jun 2027]]"
---

# Rancangan Setup Raspi RX1 & RX2 — 5 GHz (20 MHz) `nexmon_csi` + Webcam GT

Dokumen ini merangkum konfigurasi perangkat keras, sistem operasi, topologi jaringan, penempatan bilik (`2 × 2 × 3 m`), serta pipeline pengolahan untuk mereplikasi metode **Keenan & Tran (2020)** pada frekuensi **5 GHz, bandwidth 20 MHz** menggunakan **2× Raspberry Pi** (`1 TX + 2 RX`) dan **Webcam USB** sebagai *ground truth* video.

---

## 1. Peran & Spesifikasi Perangkat Keras

| Peran | Perangkat | Chip Wi-Fi / Sensor | OS & Kernel Target | Posisi di Bilik $(x;\, y;\, z)\text{ m}$ | Catatan Penting |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **TX (AP)** | **TP-Link Archer C54** | Dual-band Router | Firmware bawaan | $(1{,}50;\, 1{,}95;\, 0{,}70)$ *(Dinding Selatan)* | Kunci **5 GHz**, Channel tetap (mis. Ch 36 / 44 / 149), **Bandwidth 20 MHz**, laju paket **100 pkt/s**. |
| **RX1 (Rendah)** | **Raspberry Pi 4B** | `BCM43455c0` | **RPi OS Bullseye** (kernel **5.10 / 5.15**) + `nexmon_csi` | $(0{,}50;\, 0{,}05;\, 0{,}30)$ *(Dinding Utara)* | Menangkap tubuh terbaring di lantai. Wajib `apt-mark hold` pada paket kernel agar tidak naik ke 6.x. |
| **RX2 (Sedang)** | **Raspberry Pi 5 (Baru)** | `CYW43455` | **RPi OS Bookworm 64-bit** (`kernel=kernel8.img`, 4K page) + `nexmon_csi` | $(1{,}70;\, 0{,}05;\, 1{,}10)$ *(Dinding Utara)* | Gunakan MicroSD khusus. Butuh patch komunitas kernel 6.6 (`Makefile.rpi`, `armhf`, Python 2.7). |
| **Kamera GT** | **Webcam USB** *(+ Kinect opsional)* | RGB Video *(Depth opsional)* | — | $(0{,}00;\, 0{,}00;\, 2{,}40)$ *(Sudut Barat Laut)* | Ditarik memakai **Active USB Hub berdaya eksternal** agar sinyal video stabil (> 3 m). |
| **Host Perekam** | **Raspi 5 (Lama)** *(atau Laptop/PC)* | — | **Ubuntu 24.04 + ROS 2 Jazzy** | Di luar/sudut bilik | Mencatat video GT, jam NTP/Chrony pusat, dan menampung file `.pcap` dari RX1 & RX2 via LAN. |

> [!WARNING]
> **Raspi 5 Lama (Ubuntu 24.04 + ROS 2 Jazzy) jangan diubah/ditimpa** — tetap jaga sebagai Host ROS 2 & Kamera GT. Eksperimen `nexmon_csi` RX2 dijalankan terpisah di **Raspi 5 Baru**.

---

## 2. Arsitektur Koneksi & Jaringan

Saat `nexmon_csi` mengaktifkan *monitor mode*, Wi-Fi onboard RX1 dan RX2 **tidak dapat dipakai untuk SSH/internet biasa**. Oleh karena itu, koneksi kontrol dan transfer data wajib memakai **kabel LAN Ethernet**.

```mermaid
flowchart LR
  TX["TX: Archer C54<br/>5 GHz, 20 MHz, Ch tetap"] -. "Sinyal Wi-Fi 5 GHz<br/>(100 pkt/s)" .-> RX1["RX1: Raspi 4<br/>(nexmon_csi, z=0.30m)"]
  TX -. "Sinyal Wi-Fi 5 GHz<br/>(100 pkt/s)" .-> RX2["RX2: Raspi 5 Baru<br/>(nexmon_csi, z=1.10m)"]

  RX1 -- "Kabel LAN (SSH / NTP / .pcap)" --> SW["Switch / Port LAN Router"]
  RX2 -- "Kabel LAN (SSH / NTP / .pcap)" --> SW
  SW -- "Kabel LAN" --> HOST["Host Perekam<br/>(Raspi 5 Lama / Laptop)"]

  CAM["Webcam GT<br/>(Sudut Barat Laut)"] -- "Active USB Hub Berdaya" --> HOST
```

---

## 3. Langkah Setup Awal OS & Kernel

### A. RX1 — Raspberry Pi 4B (RPi OS Bullseye)
1. Flash **Raspberry Pi OS Bullseye (64-bit / Legacy)** dengan kernel **5.10** atau **5.15**.
2. Aktifkan SSH dan sambungkan kabel LAN.
3. Kunci versi kernel sebelum meng-install `nexmon_csi`:
   ```bash
   sudo apt-mark hold raspberrypi-kernel raspberrypi-kernel-headers
   ```
4. Build & install `nexmon_csi` sesuai panduan `seemoo-lab/nexmon_csi` untuk `bcm43455c0`, lalu uji capture `.pcap` menggunakan `nexutil` + `tcpdump` pada kanal 5 GHz / 20 MHz.

### B. RX2 — Raspberry Pi 5 Baru (RPi OS Bookworm 64-bit)
1. Flash **Raspberry Pi OS Bookworm (64-bit)** *(Lite disarankan)* ke MicroSD baru.
2. Sebelum booting pertama, edit `config.txt` di partisi `bootfs` (`/boot/firmware/config.txt`), tambahkan di baris paling bawah:
   ```ini
   kernel=kernel8.img
   ```
3. Aktifkan SSH, hubungkan **kabel LAN Ethernet**, lalu boot dan verifikasi page size:
   ```bash
   uname -r && getconf PAGESIZE
   ```
   *(Pastikan `getconf PAGESIZE` menghasilkan **`4096`**, bukan `16384`).*
4. Install dependensi build multi-arch (`armhf`, `libisl`, `mpfr`, Python 2.7, kernel headers) dan terapkan patch komunitas `nexmon_csi` untuk kernel 6.6+.

### C. Sinkronisasi Waktu (Wajib untuk Ground Truth)
Pasang `chrony` di Host, RX1, dan RX2 melalui jaringan LAN agar timestamp paket `.pcap` dan timestamp rekaman video Webcam sejajar saat anotasi `t_onset_s` dan `t_end_s`.

---

## 4. Penyesuaian Pipeline Keenan 2020 (5 GHz, 20 MHz, 2 Raspi Terpisah)

| Tahap | Parameter / Metode | Catatan Penting |
| :--- | :--- | :--- |
| **Fisika Sinyal** | $f \approx 5{,}2\text{ GHz}$, $\lambda \approx 5{,}8\text{ cm}$, BW $20\text{ MHz}$ | Lebar zona Fresnel di bilik lebih ramping ($\pm 17\text{ cm}$) dibanding 2.4 GHz; pastikan jalur RX1 melintasi area jatuh `P5 → P6`. |
| **Pre-processing** | Amplitudo (Eq. 3) + Sanitasi Fase PhaseU (Eq. 6) | Karena RX1 & RX2 berbeda board (clock terpisah), **Eq. 7 antar-device tidak berlaku**. Gunakan **amplitudo**, **sanitasi fase per-RX**, dan **beda fase antar-subcarrier**. |
| **Filter & Grid** | Interpolasi 1-D ke **100 Hz** $\rightarrow$ **Band-pass 5–10 Hz** + cabang tanpa filter | Sama persis dengan Keenan 2020. |
| **Segmentasi** | Sliding std **3 s** $\rightarrow$ threshold $\mu + 6\sigma$ (dari `B0` 60 s) $\rightarrow$ jendela $[t_1-2\text{ s},\, t_1+1\text{ s}]$ | 300 sampel per kejadian. |
| **Benchmark ML** | **Baseline:** Bagged Tree & SVM (11 fitur Keenan)<br>**Kandidat:** XGBoost / LightGBM / RF / 1D-CNN | Evaluasi dengan *session-wise split* (bukan *random split*) menggunakan **Balanced Accuracy, Sensitivity, Specificity, F1, dan False Alarm Rate**. |

---

## 5. Checklist Eksekusi & Target Terdekat

- [ ] **29–30 Nov:** Boot RX1 (Raspi 4) & RX2 (Raspi 5 Baru `kernel8.img`), verifikasi `nexmon_csi` menangkap paket 5 GHz / 20 MHz.
- [ ] **1 Des:** Uji **Active USB Hub + Webcam** di Host (Raspi 5 Lama / Laptop) + sinkronisasi `chrony` LAN.
- [ ] **2–4 Des:** Rekam baseline `B0` (60 s) + dataset `Fall` (*walking, standing, sitting fall*) & `Fall-like` (*Hard Negative*) secara paralel.
- [ ] **5–6 Des:** Jalankan pipeline Keenan + hasil awal (mirip Fig. 2 & Fig. 6).
- [ ] **7 Des 2026:** **Laporan 1 Wi-Fi CSI.**
- [ ] **8–11 Des 2026:** **Laporan 2 Kamera.**
- [ ] **17 Des 2026:** Komparasi ML + **Draft Paper Wi-Fi.**
