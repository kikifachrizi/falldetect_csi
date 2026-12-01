/*
 * traffic_gen — ESP32-S3 sebagai "pemancing" frame router untuk nexmon CSI.
 *
 * Masalah: RX (Raspi + nexmon) hanya mendapat 1 sampel CSI per frame yang DIPANCARKAN
 * router di 5 GHz kanal 36. Tanpa trafik, router hanya kirim beacon (~10/s).
 * ESP32-S3 hanya bisa 2.4 GHz, jadi ping ke router dibalas di 2.4 GHz (tidak terlihat RX).
 *
 * Solusi: ESP32 (di radio 2.4 GHz router) mengirim UDP BROADCAST 100x/detik.
 * Router adalah bridge: broadcast dari sisi 2.4 GHz diteruskan ke SEMUA radio,
 * termasuk 5 GHz -> router memancarkan frame broadcast dari BSSID 5 GHz-nya
 * -> nexmon di kedua RX menangkap 100 sampel CSI/detik (filter MAC router tetap lolos).
 *
 * Payload: "TG,<seq>,<t_us>" — seq naik terus, berguna untuk cek paket hilang.
 * Log status tiap 5 s di serial USB (115200).
 */
#include <stdio.h>
#include <string.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_log.h"
#include "esp_wifi.h"
#include "esp_netif.h"
#include "esp_event.h"
#include "esp_timer.h"
#include "nvs_flash.h"
#include "protocol_examples_common.h"
#include "lwip/sockets.h"

static const char *TAG = "traffic_gen";

static void tx_task(void *arg)
{
    /* Tentukan tujuan: IP dari menuconfig, atau broadcast subnet (ip | ~netmask) */
    esp_netif_ip_info_t ip;
    esp_netif_get_ip_info(get_example_netif(), &ip);
    struct sockaddr_in dst = { .sin_family = AF_INET, .sin_port = htons(CONFIG_TG_PORT) };
    if (strlen(CONFIG_TG_DEST_IP) > 0) {
        inet_pton(AF_INET, CONFIG_TG_DEST_IP, &dst.sin_addr);
    } else {
        dst.sin_addr.s_addr = ip.ip.addr | ~ip.netmask.addr;
    }
    char dst_s[16];
    inet_ntop(AF_INET, &dst.sin_addr, dst_s, sizeof(dst_s));

    int s = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    int one = 1;
    setsockopt(s, SOL_SOCKET, SO_BROADCAST, &one, sizeof(one));

    ESP_LOGI(TAG, "ip " IPSTR " -> kirim ke %s:%d @ %d Hz", IP2STR(&ip.ip), dst_s, CONFIG_TG_PORT, CONFIG_TG_RATE_HZ);

    const TickType_t period = pdMS_TO_TICKS(1000 / CONFIG_TG_RATE_HZ);
    TickType_t last = xTaskGetTickCount();
    uint32_t seq = 0, sent = 0, err = 0;
    int64_t t_report = esp_timer_get_time();
    char buf[48];

    while (1) {
        vTaskDelayUntil(&last, period);           /* jadwal tetap, tidak "melar" */
        int64_t now = esp_timer_get_time();
        int n = snprintf(buf, sizeof(buf), "TG,%lu,%lld", (unsigned long)seq++, now);
        if (sendto(s, buf, n, 0, (struct sockaddr *)&dst, sizeof(dst)) == n) sent++; else err++;

        if (now - t_report >= 5000000) {          /* status tiap 5 detik */
            wifi_ap_record_t ap = {0};
            esp_wifi_sta_get_ap_info(&ap);
            ESP_LOGI(TAG, "STAT seq=%lu rate=%.1f/s err=%lu rssi=%d ch=%d",
                     (unsigned long)seq, sent * 1e6 / (now - t_report), (unsigned long)err, ap.rssi, ap.primary);
            sent = err = 0;
            t_report = now;
        }
    }
}

void app_main(void)
{
    ESP_ERROR_CHECK(nvs_flash_init());
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    ESP_ERROR_CHECK(example_connect());          /* SSID/password dari sdkconfig.secrets; auto-reconnect */
    esp_wifi_set_ps(WIFI_PS_NONE);              /* power-save mati: tanpa ini paket menumpuk per beacon */
    xTaskCreate(tx_task, "tx", 4096, NULL, 10, NULL);
}
