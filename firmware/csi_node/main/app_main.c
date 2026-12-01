/*
 * csi_node — firmware RX CSI untuk bilik (turunan esp-csi csi_recv_router).
 *
 * Tambahan dibanding contoh asli:
 *  - Nama node (rx1/rx2) + konfigurasi di NVS, bisa diubah tanpa flash ulang.
 *  - OTA lewat WiFi: POST firmware .bin ke http://<ip>/ota (dua slot + rollback).
 *  - Endpoint /info, /set, /reset_gain, /reboot.
 *  - Keluaran CSI ke serial (default) dan/atau UDP (untuk node tanpa kabel data).
 *  - Baris CSI_NODE berkala supaya perekam tahu port mana = node mana.
 *  - Restart otomatis bila WiFi putus > 30 s.
 *
 * Format baris CSI_DATA sama persis dengan contoh asli → csi_record.py / csi_plot.py tetap jalan.
 */
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"

#include "nvs_flash.h"
#include "nvs.h"
#include "esp_mac.h"
#include "rom/ets_sys.h"
#include "esp_log.h"
#include "esp_wifi.h"
#include "esp_netif.h"
#include "esp_timer.h"
#include "esp_system.h"
#include "esp_http_server.h"
#include "esp_ota_ops.h"
#include "esp_app_desc.h"

#include "lwip/inet.h"
#include "lwip/sockets.h"
#include "ping/ping_sock.h"

#include "protocol_examples_common.h"
#include "esp_csi_gain_ctrl.h"

#define FW_VERSION      "1.0.1"
#define LINE_MAX_LEN    1100
#define NODE_EVERY      500          /* baris CSI_NODE tiap N paket (~5 s di 100 Hz) */
#define UDP_QUEUE_LEN   16

static const char *TAG = "csi_node";

/* ---------------- konfigurasi (NVS namespace "csi") ---------------- */
typedef struct {
    char     name[16];      /* rx1 / rx2 / ... */
    uint16_t rate;          /* Hz ping ke router = laju paket CSI */
    char     udp_host[32];  /* kosong = UDP mati */
    uint16_t udp_port;
    uint8_t  serial_out;    /* 1 = kirim CSI ke serial */
} cfg_t;

static cfg_t g_cfg;
static uint8_t g_mac[6];
static char g_ip[16] = "0.0.0.0";
static volatile uint32_t g_count, g_udp_drop;
static volatile uint32_t g_gain_samples;
static uint8_t g_agc_base;
static int8_t  g_fft_base;
static volatile bool g_ota_busy;
static QueueHandle_t g_udp_q;

typedef struct { uint16_t len; char data[LINE_MAX_LEN]; } udp_item_t;

static void refresh_ip(void)
{
    esp_netif_t *netif = esp_netif_get_handle_from_ifkey("WIFI_STA_DEF");
    esp_netif_ip_info_t ip;
    if (netif && esp_netif_get_ip_info(netif, &ip) == ESP_OK && ip.ip.addr != 0) {
        snprintf(g_ip, sizeof(g_ip), IPSTR, IP2STR(&ip.ip));
    }
}

static void cfg_defaults(void)
{
    memset(&g_cfg, 0, sizeof(g_cfg));
    snprintf(g_cfg.name, sizeof(g_cfg.name), "rx-%02x%02x", g_mac[4], g_mac[5]);
    g_cfg.rate = 100;
    g_cfg.serial_out = 1;
}

static void cfg_load(void)
{
    cfg_defaults();
    nvs_handle_t h;
    if (nvs_open("csi", NVS_READONLY, &h) != ESP_OK) return;
    size_t n = sizeof(g_cfg.name);   nvs_get_str(h, "name", g_cfg.name, &n);
    n = sizeof(g_cfg.udp_host);      nvs_get_str(h, "udp_host", g_cfg.udp_host, &n);
    nvs_get_u16(h, "rate", &g_cfg.rate);
    nvs_get_u16(h, "udp_port", &g_cfg.udp_port);
    nvs_get_u8(h, "serial", &g_cfg.serial_out);
    nvs_close(h);
    if (g_cfg.rate < 1 || g_cfg.rate > 1000) g_cfg.rate = 100;
}

static esp_err_t cfg_save(void)
{
    nvs_handle_t h;
    esp_err_t e = nvs_open("csi", NVS_READWRITE, &h);
    if (e != ESP_OK) return e;
    nvs_set_str(h, "name", g_cfg.name);
    nvs_set_str(h, "udp_host", g_cfg.udp_host);
    nvs_set_u16(h, "rate", g_cfg.rate);
    nvs_set_u16(h, "udp_port", g_cfg.udp_port);
    nvs_set_u8(h, "serial", g_cfg.serial_out);
    e = nvs_commit(h);
    nvs_close(h);
    return e;
}

static int node_line(char *b, size_t sz)
{
    refresh_ip();
    return snprintf(b, sz, "CSI_NODE,%s," MACSTR ",%s,%s,%u,%s:%u,%lu\n",
                    g_cfg.name, MAC2STR(g_mac), g_ip, FW_VERSION, g_cfg.rate,
                    g_cfg.udp_host[0] ? g_cfg.udp_host : "-", g_cfg.udp_port,
                    (unsigned long)g_count);
}

/* ---------------- keluaran: serial + UDP ---------------- */
static void emit(const char *line, int len)
{
    if (g_cfg.serial_out) ets_printf("%s", line);
    if (g_udp_q) {
        static udp_item_t it;          /* hanya dipanggil dari task WiFi → aman statis */
        it.len = len;
        memcpy(it.data, line, len);
        if (xQueueSend(g_udp_q, &it, 0) != pdTRUE) g_udp_drop++;
    }
}

static void udp_task(void *arg)
{
    struct sockaddr_in dst = { .sin_family = AF_INET, .sin_port = htons(g_cfg.udp_port) };
    inet_pton(AF_INET, g_cfg.udp_host, &dst.sin_addr);
    int s = socket(AF_INET, SOCK_DGRAM, IPPROTO_IP);
    static udp_item_t it;
    for (;;) {
        if (xQueueReceive(g_udp_q, &it, portMAX_DELAY) == pdTRUE && s >= 0)
            sendto(s, it.data, it.len, 0, (struct sockaddr *)&dst, sizeof(dst));
    }
}

/* ---------------- CSI ---------------- */
static void wifi_csi_rx_cb(void *ctx, wifi_csi_info_t *info)
{
    if (!info || !info->buf || g_ota_busy) return;
    if (memcmp(info->mac, ctx, 6)) return;

    const wifi_pkt_rx_ctrl_t *rx = &info->rx_ctrl;
    static char line[LINE_MAX_LEN];
    float g = 1.0f;
    uint8_t agc_gain = 0; int8_t fft_gain = 0;

    esp_csi_gain_ctrl_get_rx_gain(rx, &agc_gain, &fft_gain);
    uint32_t gs = g_gain_samples;
    if (gs < 100) {
        esp_csi_gain_ctrl_record_rx_gain(agc_gain, fft_gain);
        g_gain_samples = gs + 1;
        if (gs + 1 == 100) {
            esp_csi_gain_ctrl_get_rx_gain_baseline(&g_agc_base, &g_fft_base);
        }
    }
    esp_csi_gain_ctrl_get_gain_compensation(&g, agc_gain, fft_gain);

    int n;
    if (g_count == 0) {
        n = node_line(line, sizeof(line));
        emit(line, n);
        n = snprintf(line, sizeof(line), "type,id,mac,rssi,rate,sig_mode,mcs,bandwidth,smoothing,"
                     "not_sounding,aggregation,stbc,fec_coding,sgi,noise_floor,ampdu_cnt,channel,"
                     "secondary_channel,local_timestamp,ant,sig_len,rx_format,len,first_word,data\n");
        emit(line, n);
    } else if (g_count % NODE_EVERY == 0) {
        n = node_line(line, sizeof(line));
        emit(line, n);
    }

    n = snprintf(line, sizeof(line),
                 "CSI_DATA,%lu," MACSTR ",%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%lu,%d,%d,%d,%d,%d,\"[%d",
                 (unsigned long)g_count, MAC2STR(info->mac), rx->rssi, rx->rate, rx->sig_mode,
                 rx->mcs, rx->cwb, rx->smoothing, rx->not_sounding, rx->aggregation, rx->stbc,
                 rx->fec_coding, rx->sgi, rx->noise_floor, rx->ampdu_cnt, rx->channel,
                 rx->secondary_channel, (unsigned long)rx->timestamp, rx->ant, rx->sig_len,
                 rx->sig_mode, info->len, info->first_word_invalid, (int16_t)(g * info->buf[0]));
    for (int i = 1; i < info->len && n < LINE_MAX_LEN - 12; i++)
        n += snprintf(line + n, sizeof(line) - n, ",%d", (int16_t)(g * info->buf[i]));
    n += snprintf(line + n, sizeof(line) - n, "]\"\n");
    emit(line, n);
    g_count++;
}

static void wifi_csi_init(void)
{
    wifi_csi_config_t csi_config = {
        .lltf_en           = true,
        .htltf_en          = false,
        .stbc_htltf2_en    = false,
        .ltf_merge_en      = true,
        .channel_filter_en = true,
        .manu_scale        = true,
        .shift             = true,
    };
    static wifi_ap_record_t ap = {0};
    ESP_ERROR_CHECK(esp_wifi_sta_get_ap_info(&ap));
    ESP_ERROR_CHECK(esp_wifi_set_csi_config(&csi_config));
    ESP_ERROR_CHECK(esp_wifi_set_csi_rx_cb(wifi_csi_rx_cb, ap.bssid));
    ESP_ERROR_CHECK(esp_wifi_set_csi(true));
}

static void ping_router_start(void)
{
    static esp_ping_handle_t ph = NULL;
    esp_ping_config_t pc = ESP_PING_DEFAULT_CONFIG();
    pc.count = 0;
    pc.interval_ms = 1000 / g_cfg.rate;
    pc.task_stack_size = 3072;
    pc.data_size = 1;

    esp_netif_ip_info_t ip;
    esp_netif_get_ip_info(esp_netif_get_handle_from_ifkey("WIFI_STA_DEF"), &ip);
    snprintf(g_ip, sizeof(g_ip), IPSTR, IP2STR(&ip.ip));
    ESP_LOGI(TAG, "node %s ip %s gw " IPSTR " rate %u Hz", g_cfg.name, g_ip, IP2STR(&ip.gw), g_cfg.rate);
    pc.target_addr.u_addr.ip4.addr = ip4_addr_get_u32(&ip.gw);
    pc.target_addr.type = ESP_IPADDR_TYPE_V4;

    esp_ping_callbacks_t cbs = {0};
    esp_ping_new_session(&pc, &cbs, &ph);
    esp_ping_start(ph);
}

/* ---------------- HTTP: /info /set /reset_gain /ota /reboot ---------------- */
static void restart_cb(void *arg) { esp_restart(); }

static void restart_later(void)
{
    static esp_timer_handle_t t;
    const esp_timer_create_args_t a = { .callback = restart_cb, .name = "rst" };
    if (!t) esp_timer_create(&a, &t);
    esp_timer_start_once(t, 800 * 1000);
}

static esp_err_t info_get(httpd_req_t *r)
{
    wifi_ap_record_t ap = {0};
    esp_wifi_sta_get_ap_info(&ap);
    refresh_ip();
    const esp_partition_t *run = esp_ota_get_running_partition();
    char b[560];
    snprintf(b, sizeof(b),
             "{\"name\":\"%s\",\"fw\":\"%s\",\"build\":\"%s %s\",\"mac\":\"" MACSTR "\",\"ip\":\"%s\","
             "\"rssi\":%d,\"channel\":%d,\"rate\":%u,\"serial\":%u,\"udp\":\"%s:%u\",\"packets\":%lu,"
             "\"udp_drop\":%lu,\"agc_base\":%u,\"fft_base\":%d,\"uptime_s\":%llu,\"partition\":\"%s\",\"heap\":%lu}\n",
             g_cfg.name, FW_VERSION, esp_app_get_description()->date, esp_app_get_description()->time,
             MAC2STR(g_mac), g_ip, ap.rssi, ap.primary, g_cfg.rate, g_cfg.serial_out,
             g_cfg.udp_host[0] ? g_cfg.udp_host : "-", g_cfg.udp_port, (unsigned long)g_count,
             (unsigned long)g_udp_drop, (unsigned)g_agc_base, (int)g_fft_base,
             esp_timer_get_time() / 1000000ULL, run ? run->label : "?",
             (unsigned long)esp_get_free_heap_size());
    httpd_resp_set_type(r, "application/json");
    return httpd_resp_sendstr(r, b);
}

/* /set?name=rx1&rate=100&udp=192.168.0.10:5005&serial=1   (udp=off untuk mematikan) */
static esp_err_t set_get(httpd_req_t *r)
{
    char q[160], v[48];
    if (httpd_req_get_url_query_str(r, q, sizeof(q)) != ESP_OK)
        return httpd_resp_sendstr(r, "pakai: /set?name=rx1&rate=100&udp=IP:PORT|off&serial=0|1\n");
    if (httpd_query_key_value(q, "name", v, sizeof(v)) == ESP_OK && v[0])
        strlcpy(g_cfg.name, v, sizeof(g_cfg.name));
    if (httpd_query_key_value(q, "rate", v, sizeof(v)) == ESP_OK) {
        int x = atoi(v);
        if (x >= 1 && x <= 1000) g_cfg.rate = x;
    }
    if (httpd_query_key_value(q, "serial", v, sizeof(v)) == ESP_OK)
        g_cfg.serial_out = atoi(v) ? 1 : 0;
    if (httpd_query_key_value(q, "udp", v, sizeof(v)) == ESP_OK) {
        char *c = strchr(v, ':');
        if (!strcmp(v, "off") || !strcmp(v, "0") || !c) { g_cfg.udp_host[0] = 0; g_cfg.udp_port = 0; }
        else { *c = 0; strlcpy(g_cfg.udp_host, v, sizeof(g_cfg.udp_host)); g_cfg.udp_port = atoi(c + 1); }
    }
    if (cfg_save() != ESP_OK) { httpd_resp_send_500(r); return ESP_FAIL; }
    httpd_resp_sendstr(r, "tersimpan, restart...\n");
    restart_later();
    return ESP_OK;
}

static esp_err_t reset_gain_get(httpd_req_t *r)
{
    esp_csi_gain_ctrl_reset_rx_gain_baseline();
    g_agc_base = 0;
    g_fft_base = 0;
    g_gain_samples = 0;
    httpd_resp_sendstr(r, "gain baseline di-reset, merekam 100 paket baru (~1 dtk)...\n");
    return ESP_OK;
}

static esp_err_t reboot_get(httpd_req_t *r)
{
    httpd_resp_sendstr(r, "restart...\n");
    restart_later();
    return ESP_OK;
}

static esp_err_t ota_post(httpd_req_t *r)
{
    const esp_partition_t *p = esp_ota_get_next_update_partition(NULL);
    if (!p || r->content_len <= 0 || r->content_len > p->size) {
        httpd_resp_send_err(r, HTTPD_400_BAD_REQUEST, "ukuran firmware tidak valid");
        return ESP_FAIL;
    }
    g_ota_busy = true;                     /* hentikan keluaran CSI selama OTA */
    esp_wifi_set_csi(false);
    ESP_LOGW(TAG, "OTA mulai: %d byte -> %s", r->content_len, p->label);

    esp_ota_handle_t h;
    esp_err_t e = esp_ota_begin(p, OTA_WITH_SEQUENTIAL_WRITES, &h);
    static char buf[4096];
    int left = r->content_len, tries = 0;
    while (e == ESP_OK && left > 0) {
        int n = httpd_req_recv(r, buf, left < (int)sizeof(buf) ? left : (int)sizeof(buf));
        if (n == HTTPD_SOCK_ERR_TIMEOUT && ++tries < 5) continue;
        if (n <= 0) { e = ESP_FAIL; break; }
        tries = 0;
        e = esp_ota_write(h, buf, n);
        left -= n;
    }
    if (e == ESP_OK) e = esp_ota_end(h); else esp_ota_abort(h);
    if (e == ESP_OK) e = esp_ota_set_boot_partition(p);

    if (e != ESP_OK) {
        ESP_LOGE(TAG, "OTA gagal: %s", esp_err_to_name(e));
        g_ota_busy = false;
        esp_wifi_set_csi(true);
        httpd_resp_send_err(r, HTTPD_500_INTERNAL_SERVER_ERROR, esp_err_to_name(e));
        return ESP_FAIL;
    }
    httpd_resp_sendstr(r, "OTA ok, restart ke firmware baru...\n");
    restart_later();
    return ESP_OK;
}

static void http_start(void)
{
    httpd_config_t c = HTTPD_DEFAULT_CONFIG();
    c.stack_size = 8192;
    c.recv_wait_timeout = 10;
    c.max_uri_handlers = 8;
    httpd_handle_t s = NULL;
    if (httpd_start(&s, &c) != ESP_OK) { ESP_LOGE(TAG, "http gagal"); return; }
    const httpd_uri_t u[] = {
        { .uri = "/info",       .method = HTTP_GET,  .handler = info_get },
        { .uri = "/",           .method = HTTP_GET,  .handler = info_get },
        { .uri = "/set",        .method = HTTP_GET,  .handler = set_get },
        { .uri = "/reset_gain", .method = HTTP_GET,  .handler = reset_gain_get },
        { .uri = "/reboot",     .method = HTTP_GET,  .handler = reboot_get },
        { .uri = "/ota",        .method = HTTP_POST, .handler = ota_post },
    };
    for (int i = 0; i < sizeof(u) / sizeof(u[0]); i++) httpd_register_uri_handler(s, &u[i]);
}

/* ---------------- penjaga: restart bila WiFi putus > 30 s ---------------- */
static void watchdog_task(void *arg)
{
    int down = 0;
    for (;;) {
        vTaskDelay(pdMS_TO_TICKS(5000));
        wifi_ap_record_t ap;
        down = (esp_wifi_sta_get_ap_info(&ap) == ESP_OK) ? 0 : down + 5;
        if (down >= 30 && !g_ota_busy) { ESP_LOGE(TAG, "WiFi putus %d s, restart", down); esp_restart(); }
    }
}

void app_main(void)
{
    esp_err_t e = nvs_flash_init();
    if (e == ESP_ERR_NVS_NO_FREE_PAGES || e == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        e = nvs_flash_init();
    }
    ESP_ERROR_CHECK(e);
    esp_read_mac(g_mac, ESP_MAC_WIFI_STA);
    cfg_load();
    ESP_LOGI(TAG, "csi_node %s, nama %s", FW_VERSION, g_cfg.name);

    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    ESP_ERROR_CHECK(example_connect());     /* SSID/password dari menuconfig */
    esp_wifi_set_ps(WIFI_PS_NONE);          /* laju paket stabil */

    if (g_cfg.udp_host[0] && g_cfg.udp_port) {
        g_udp_q = xQueueCreate(UDP_QUEUE_LEN, sizeof(udp_item_t));
        xTaskCreate(udp_task, "udp_out", 4096, NULL, 5, NULL);
    }
    wifi_csi_init();
    ping_router_start();
    http_start();
    xTaskCreate(watchdog_task, "csi_wd", 3072, NULL, 3, NULL);

    /* firmware baru dari OTA dianggap sehat setelah WiFi + CSI + HTTP jalan;
       kalau crash sebelum titik ini, bootloader kembali ke firmware lama */
    esp_ota_mark_app_valid_cancel_rollback();
}
