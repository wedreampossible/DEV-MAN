/*
 * esp32c5-multiprotocol-scout v3.0 — Dedicated Zero-Blind-Spot Dual-Board Role Split (ESP-IDF v5.5, esp32c5)
 *
 * Automatically assigns each physical ESP32-C5 board at boot (before initializing any RF modem!)
 * so the shared 2.4 GHz RF front-end NEVER time-slices between Wi-Fi and IEEE 802.15.4:
 *
 *   Role A — Waveshare ESP32-C5-WIFI6-KIT (>4 MB Flash, External Dual-Band Antenna):
 *     100% Dedicated Dual-Band (2.4 GHz + 5 GHz) Wi-Fi 6 (802.11ax HE) + Passive BLE 5 Observer.
 *     IEEE 802.15.4 is NOT initialized on this board.
 *
 *   Role B — Waveshare ESP32-C5-Zero (4 MB Flash, Compact 802.15.4 Scout):
 *     100% Dedicated IEEE 802.15.4 Zigbee 3.0 / Thread / Matter (Ch 11-26, 2405-2480 MHz)
 *     continuous energy-detect + promiscuous frame/PAN-ID/LQI sniffer.
 *     Wi-Fi and BLE are NOT initialized on this board -> zero coexistence blind spots!
 */

#include <stdio.h>
#include <string.h>
#include <inttypes.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "nvs_flash.h"
#include "esp_event.h"
#include "esp_netif.h"
#include "esp_wifi.h"
#include "esp_timer.h"
#include "esp_log.h"
#include "esp_mac.h"
#include "esp_flash.h"
#include "esp_ieee802154.h"
#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"
#include "host/ble_hs.h"

/* ---------------- Role A: Dedicated Dual-Band Wi-Fi 6 + BLE 5 ---------------- */

#define MAX_BLE_SEEN 96
static uint8_t s_ble_macs[MAX_BLE_SEEN][6];
static volatile int s_ble_unique = 0;
static volatile int s_ble_pkts = 0;
static volatile bool s_ble_ready = false;

static int ble_gap_event_cb(struct ble_gap_event *event, void *arg)
{
    (void)arg;
    if (event->type == BLE_GAP_EVENT_DISC) {
        s_ble_pkts++;
        bool known = false;
        for (int i = 0; i < s_ble_unique; i++) {
            if (memcmp(s_ble_macs[i], event->disc.addr.val, 6) == 0) {
                known = true;
                break;
            }
        }
        if (!known && s_ble_unique < MAX_BLE_SEEN) {
            memcpy(s_ble_macs[s_ble_unique], event->disc.addr.val, 6);
            s_ble_unique++;
        }
    }
    return 0;
}

static void ble_on_sync(void)
{
    s_ble_ready = true;
}

static void ble_host_task(void *param)
{
    (void)param;
    nimble_port_run();
    nimble_port_freertos_deinit();
}

static void run_passive_ble_window(uint32_t duration_ms)
{
    if (!s_ble_ready) return;
    s_ble_unique = 0;
    s_ble_pkts = 0;

    uint8_t own_addr_type = BLE_OWN_ADDR_PUBLIC;
    ble_hs_id_infer_auto(0, &own_addr_type);

    struct ble_gap_disc_params params;
    memset(&params, 0, sizeof(params));
    params.passive = 1; /* STRICTLY PASSIVE */
    params.filter_duplicates = 0;
    params.itvl = 0x30;
    params.window = 0x20;

    if (ble_gap_disc(own_addr_type, (int32_t)duration_ms, &params, ble_gap_event_cb, NULL) == 0) {
        vTaskDelay(pdMS_TO_TICKS(duration_ms + 80));
    }
    ble_gap_disc_cancel();
}

typedef struct {
    uint16_t total_aps;
    uint16_t aps_24g;
    uint16_t aps_5g;
    uint16_t aps_wifi6_he;
    uint16_t aps_wpa3;
    uint16_t aps_open;
    int8_t strongest_rssi;
    uint8_t strongest_ch;
    char strongest_ssid[33];
} wifi_summary_t;

static void sanitize_json_str(char *dst, size_t dst_sz, const char *src)
{
    size_t j = 0;
    for (size_t i = 0; src[i] != '\0' && j + 1 < dst_sz; i++) {
        unsigned char c = (unsigned char)src[i];
        if (c >= 32 && c < 127 && c != '"' && c != '\\') {
            dst[j++] = (char)c;
        }
    }
    dst[j] = '\0';
    if (j == 0 && dst_sz > 6) {
        snprintf(dst, dst_sz, "hidden");
    }
}

static void run_passive_dualband_wifi_sweep(wifi_summary_t *out)
{
    memset(out, 0, sizeof(*out));
    out->strongest_rssi = -127;
    snprintf(out->strongest_ssid, sizeof(out->strongest_ssid), "none");

    wifi_scan_config_t scan_cfg;
    memset(&scan_cfg, 0, sizeof(scan_cfg));
    scan_cfg.show_hidden = true;
    scan_cfg.scan_type = WIFI_SCAN_TYPE_PASSIVE;
    /* Use default passive scan time (0 -> ESP-IDF optimal coexistence dwell) so Wi-Fi + BLE never warn */
    scan_cfg.scan_time.passive = 0;

    if (esp_wifi_scan_start(&scan_cfg, true) == ESP_OK) {
        uint16_t ap_num = 0;
        esp_wifi_scan_get_ap_num(&ap_num);
        out->total_aps = ap_num;
        if (ap_num > 128) ap_num = 128;
        if (ap_num > 0) {
            wifi_ap_record_t *recs = calloc(ap_num, sizeof(wifi_ap_record_t));
            if (recs && esp_wifi_scan_get_ap_records(&ap_num, recs) == ESP_OK) {
                for (uint16_t i = 0; i < ap_num; i++) {
                    if (recs[i].primary <= 14) out->aps_24g++;
                    else out->aps_5g++;
                    if (recs[i].phy_11ax) out->aps_wifi6_he++;
                    if (recs[i].authmode == WIFI_AUTH_WPA3_PSK ||
                        recs[i].authmode == WIFI_AUTH_WPA2_WPA3_PSK ||
                        recs[i].authmode == WIFI_AUTH_WPA3_ENT_192) {
                        out->aps_wpa3++;
                    }
                    if (recs[i].authmode == WIFI_AUTH_OPEN) out->aps_open++;
                    if (recs[i].rssi > out->strongest_rssi) {
                        out->strongest_rssi = recs[i].rssi;
                        out->strongest_ch = recs[i].primary;
                        sanitize_json_str(out->strongest_ssid, sizeof(out->strongest_ssid),
                                          recs[i].ssid[0] ? (const char *)recs[i].ssid : "hidden");
                    }
                }
            } else {
                esp_wifi_clear_ap_list();
            }
            free(recs);
        } else {
            esp_wifi_clear_ap_list();
        }
    }
}

static void run_dedicated_wifi6_ble_role(const char *mac_str)
{
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());

    wifi_init_config_t wcfg = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&wcfg));
    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_start());
    esp_wifi_set_band_mode(WIFI_BAND_MODE_AUTO);
    esp_wifi_set_ps(WIFI_PS_MIN_MODEM);

    nimble_port_init();
    ble_hs_cfg.sync_cb = ble_on_sync;
    nimble_port_freertos_init(ble_host_task);

    uint32_t seq = 0;
    while (1) {
        seq++;
        wifi_summary_t wsum;
        run_passive_dualband_wifi_sweep(&wsum);
        run_passive_ble_window(1400);

        uint64_t up_ms = (uint64_t)(esp_timer_get_time() / 1000ULL);
        printf("{\"device\":\"esp32c5-multiprotocol-scout\",\"role\":\"dedicated-wifi6-ble5\","
               "\"mac\":\"%s\",\"mode\":\"passive-rx-only\",\"seq\":%" PRIu32 ",\"uptime_ms\":%" PRIu64 ","
               "\"wifi\":{\"total\":%u,\"band_24g\":%u,\"band_5g\":%u,\"wifi6_he\":%u,\"wpa3\":%u,\"open\":%u,"
               "\"peak_rssi\":%d,\"peak_ch\":%u,\"top_ssid\":\"%s\"},"
               "\"ble\":{\"unique\":%d,\"adv_pkts\":%d}}\n",
               mac_str, seq, up_ms,
               wsum.total_aps, wsum.aps_24g, wsum.aps_5g, wsum.aps_wifi6_he, wsum.aps_wpa3, wsum.aps_open,
               (int)wsum.strongest_rssi, (unsigned)wsum.strongest_ch, wsum.strongest_ssid,
               (int)s_ble_unique, (int)s_ble_pkts);
        fflush(stdout);
        vTaskDelay(pdMS_TO_TICKS(300));
    }
}

/* ---------------- Role B: Dedicated 100% IEEE 802.15.4 Zigbee / Thread (Ch 11-26) ---------------- */

static volatile uint32_t s_zgb_total_frames = 0;
static volatile uint32_t s_zgb_window_frames = 0;
static volatile int8_t s_zgb_last_rssi = -127;
static volatile uint8_t s_zgb_last_lqi = 0;
static volatile uint8_t s_zgb_last_ch = 11;
static volatile uint16_t s_zgb_last_panid = 0;
static volatile int8_t s_zgb_last_ed = -127;
static volatile bool s_zgb_ed_done = false;
static uint32_t s_zgb_ch_frames[16] = {0};

void esp_ieee802154_receive_done(uint8_t *frame, esp_ieee802154_frame_info_t *frame_info)
{
    s_zgb_total_frames++;
    s_zgb_window_frames++;
    uint8_t ch = esp_ieee802154_get_channel();
    if (ch >= 11 && ch <= 26) {
        s_zgb_ch_frames[ch - 11]++;
        s_zgb_last_ch = ch;
    }
    if (frame_info) {
        s_zgb_last_rssi = frame_info->rssi;
        s_zgb_last_lqi = frame_info->lqi;
    }
    /* Extract Destination PAN ID from 802.15.4 MAC header if present (frame[0]=len, frame[1..2]=FCF, frame[3]=Seq, frame[4..5]=PAN) */
    if (frame && frame[0] >= 7) {
        s_zgb_last_panid = (uint16_t)frame[4] | ((uint16_t)frame[5] << 8);
    }
    esp_ieee802154_receive_handle_done(frame);
}

void esp_ieee802154_energy_detect_done(int8_t power)
{
    s_zgb_last_ed = power;
    s_zgb_ed_done = true;
}

static void run_dedicated_ieee802154_role(const char *mac_str)
{
    /* Wi-Fi and NimBLE are intentionally NOT initialized so 802.15.4 owns 100% of the 2.4 GHz RF front-end! */
    ESP_ERROR_CHECK(esp_ieee802154_enable());
    esp_ieee802154_set_promiscuous(true);
    esp_ieee802154_set_rx_when_idle(false);

    uint32_t seq = 0;
    while (1) {
        seq++;
        s_zgb_window_frames = 0;
        uint8_t peak_ch = 11;
        int8_t peak_ed = -127;
        int8_t ed_map[16];

        for (uint8_t ch = 11; ch <= 26; ch++) {
            ed_map[ch - 11] = -127;
            esp_ieee802154_sleep();
            esp_ieee802154_set_channel(ch);

            s_zgb_ed_done = false;
            s_zgb_last_ed = -127;
            if (esp_ieee802154_energy_detect(128) == ESP_OK) {
                int wait_ticks = 0;
                while (!s_zgb_ed_done && wait_ticks++ < 12) {
                    vTaskDelay(pdMS_TO_TICKS(4));
                }
                ed_map[ch - 11] = s_zgb_last_ed;
                if (s_zgb_last_ed > peak_ed) {
                    peak_ed = s_zgb_last_ed;
                    peak_ch = ch;
                }
            }

            /* Continuous 110 ms promiscuous Zigbee/Thread/Matter listen window per channel */
            esp_ieee802154_sleep();
            if (esp_ieee802154_receive() == ESP_OK) {
                vTaskDelay(pdMS_TO_TICKS(110));
            }
            esp_ieee802154_sleep();
        }

        uint64_t up_ms = (uint64_t)(esp_timer_get_time() / 1000ULL);
        printf("{\"device\":\"esp32c5-multiprotocol-scout\",\"role\":\"dedicated-ieee802154-zigbee-thread\","
               "\"mac\":\"%s\",\"mode\":\"passive-rx-only\",\"seq\":%" PRIu32 ",\"uptime_ms\":%" PRIu64 ","
               "\"ieee802154\":{\"rx_frames\":%" PRIu32 ",\"total_frames\":%" PRIu32 ","
               "\"peak_channel\":%u,\"peak_ed_dbm\":%d,"
               "\"last_frame_ch\":%u,\"last_rssi_dbm\":%d,\"last_lqi\":%u,\"last_pan_id\":\"0x%04X\","
               "\"ed_ch11_26\":[%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d]}}\n",
               mac_str, seq, up_ms,
               s_zgb_window_frames, s_zgb_total_frames,
               (unsigned)peak_ch, (int)peak_ed,
               (unsigned)s_zgb_last_ch, (int)s_zgb_last_rssi, (unsigned)s_zgb_last_lqi, (unsigned)s_zgb_last_panid,
               ed_map[0], ed_map[1], ed_map[2], ed_map[3], ed_map[4], ed_map[5], ed_map[6], ed_map[7],
               ed_map[8], ed_map[9], ed_map[10], ed_map[11], ed_map[12], ed_map[13], ed_map[14], ed_map[15]);
        fflush(stdout);
        vTaskDelay(pdMS_TO_TICKS(150));
    }
}

void app_main(void)
{
    esp_log_level_set("wifi", ESP_LOG_ERROR);
    esp_log_level_set("NimBLE", ESP_LOG_ERROR);
    esp_log_level_set("phy", ESP_LOG_ERROR);

    esp_err_t ret = nvs_flash_init();
    if (ret == ESP_ERR_NVS_NO_FREE_PAGES || ret == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        ret = nvs_flash_init();
    }
    ESP_ERROR_CHECK(ret);

    uint8_t base_mac[6] = {0};
    esp_read_mac(base_mac, ESP_MAC_WIFI_STA);
    char mac_str[18];
    snprintf(mac_str, sizeof(mac_str), "%02X:%02X:%02X:%02X:%02X:%02X",
             base_mac[0], base_mac[1], base_mac[2], base_mac[3], base_mac[4], base_mac[5]);

    /*
     * Auto-detect board role by flash capacity:
     *   Waveshare ESP32-C5-Zero (4 MB flash)       -> Dedicated 100% IEEE 802.15.4 Zigbee / Thread (Ch 11-26)
     *   Waveshare ESP32-C5-WIFI6-KIT (16-32 MB)    -> Dedicated 100% Dual-Band 2.4/5 GHz Wi-Fi 6 + BLE 5
     */
    uint32_t flash_size = 0;
    esp_flash_get_size(NULL, &flash_size);
    if (flash_size > 0 && flash_size <= (4 * 1024 * 1024)) {
        run_dedicated_ieee802154_role(mac_str);
    } else {
        run_dedicated_wifi6_ble_role(mac_str);
    }
}
