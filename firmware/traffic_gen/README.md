# traffic_gen — ESP32-S3 pengirim trafik 100 Hz untuk nexmon CSI

**Kenapa perlu:** nexmon di RX mencatat 1 sampel CSI per frame yang dipancarkan router di 5 GHz ch36.
Tanpa trafik hanya ada beacon (~12 Hz). ESP32-S3 hanya 2.4 GHz → ping ke router dibalas di 2.4 GHz (tak terlihat RX).
Jadi ESP32 mengirim **UDP broadcast 100x/s** di 2.4 GHz → router (bridge) meneruskannya ke radio 5 GHz
→ router memancarkan 100 frame/s dari BSSID 5 GHz → kedua RX dapat ~100+12 sampel CSI/s.

```
ESP32-S3 --(2.4 GHz, UDP broadcast 100/s)--> Router C54 --(5 GHz ch36, broadcast)--> RX1 + RX2 (nexmon)
```

## Syarat router
- Radio 2.4 GHz **ON**, SSID & password sama dengan yang dipakai csi_node dulu (`kiki_CSI_Thesis`) — ESP32 tak perlu diubah.
- Radio 5 GHz tetap ch36 / 20 MHz. Jangan aktifkan "AP isolation" / "broadcast filtering".

## Build & flash (PC aiserver, ESP32 dicolok USB PC)
    . ~/csi_ws/src/esp-idf/export.sh
    cd ~/csi_ws/firmware/traffic_gen
    idf.py build
    idf.py -p /dev/ttyACM0 flash monitor     # Ctrl-] keluar

`sdkconfig.secrets` (SSID/password, tidak masuk git) berisi 2 baris `CONFIG_EXAMPLE_WIFI_SSID=` / `CONFIG_EXAMPLE_WIFI_PASSWORD=`.
Ubah laju/port/tujuan: `idf.py menuconfig` → menu **traffic_gen** (default 100 Hz, port 5600, broadcast subnet).

## Log serial (115200)
    I traffic_gen: ip 192.168.0.xxx -> kirim ke 192.168.0.255:5600 @ 100 Hz
    I traffic_gen: STAT seq=500 rate=100.0/s err=0 rssi=-40 ch=6

## Verifikasi di sisi RX
`csi-record uji_100hz 15` di host → jumlah paket per RX harus ≈ 15 × 112 ≈ 1700 (bukan ~180).
