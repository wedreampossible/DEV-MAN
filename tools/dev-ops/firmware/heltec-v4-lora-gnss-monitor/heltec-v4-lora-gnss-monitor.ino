/*
 * heltec-v4-lora-gnss-monitor
 * Target: Heltec WiFi LoRa 32 V4 (HTIT-WB32LAF V4.2, ESP32-S3R2, 16MB Flash, 2MB PSRAM)
 *
 * STRICT HARDWARE PA SAFETY:
 *   - GC1109 27/28dBm TX PA control pin (GPIO 46 / CPS) is HARD-DRIVEN LOW at boot and every loop!
 *   - Only the GC1109 RX LNA path (VFEM=GPIO 7 HIGH, CSD=GPIO 2 HIGH, CPS=GPIO 46 LOW) is enabled.
 *   - SX1262 operates exclusively in continuous receive mode (radio.startReceive()); ZERO transmit calls.
 *   - Reads GNSS UART on SH1.25-8P port (RX=38, TX=39, VGNSS=34), updates SSD1315 OLED (Vext=36 LOW,
 *     SDA=17, SCL=18, RST=21), and streams NDJSON telemetry over USB CDC Serial.
 */

#include <Arduino.h>
#include <Wire.h>
#include <SPI.h>
#include <RadioLib.h>
#include <U8g2lib.h>
#include <TinyGPS++.h>
#include <ArduinoJson.h>

/* Heltec V4.2 Verified Pinout */
static const int PIN_LORA_NSS   = 8;
static const int PIN_LORA_SCK   = 9;
static const int PIN_LORA_MOSI  = 10;
static const int PIN_LORA_MISO  = 11;
static const int PIN_LORA_RST   = 12;
static const int PIN_LORA_BUSY  = 13;
static const int PIN_LORA_DIO1  = 14;

/* GC1109 Front-End Module (RX LNA enabled, 28dBm TX PA physically locked OFF) */
static const int PIN_FEM_VFEM   = 7;
static const int PIN_FEM_CSD    = 2;
static const int PIN_FEM_PA_TX  = 46; /* MUST STAY LOW FOR PASSIVE RX ONLY */

/* OLED & Power */
static const int PIN_VEXT_CTRL  = 36; /* Active LOW enables 3.3V OLED rail */
static const int PIN_OLED_SDA   = 17;
static const int PIN_OLED_SCL   = 18;
static const int PIN_OLED_RST   = 21;

/* Optional L76K / GNSS Header */
static const int PIN_VGNSS_CTRL = 34;
static const int PIN_GNSS_RX    = 38; /* MCU RX <- GPS TX */
static const int PIN_GNSS_TX    = 39; /* MCU TX -> GPS RX */

SPIClass loraSPI(FSPI);
SX1262 radio = new Module(PIN_LORA_NSS, PIN_LORA_DIO1, PIN_LORA_RST, PIN_LORA_BUSY, loraSPI);
U8G2_SSD1306_128X64_NONAME_F_HW_I2C oled(U8G2_R0, PIN_OLED_RST, PIN_OLED_SCL, PIN_OLED_SDA);
TinyGPSPlus gps;

static volatile bool g_rxFlag = false;
static uint32_t g_rxCount = 0;
static float g_lastRssi = 0.0f;
static float g_lastSnr = 0.0f;
static size_t g_lastLen = 0;
static bool g_radioOk = false;
static uint32_t g_lastReportMs = 0;

#if defined(ESP8266) || defined(ESP32)
ICACHE_RAM_ATTR
#endif
void onLoraDio1(void) {
  g_rxFlag = true;
}

static void enforcePassiveFemRxOnly() {
  pinMode(PIN_FEM_PA_TX, OUTPUT);
  digitalWrite(PIN_FEM_PA_TX, LOW);   /* Hard-lock 28dBm PA TX OFF */
  pinMode(PIN_FEM_VFEM, OUTPUT);
  digitalWrite(PIN_FEM_VFEM, HIGH);   /* Power RX LNA rail */
  pinMode(PIN_FEM_CSD, OUTPUT);
  digitalWrite(PIN_FEM_CSD, HIGH);    /* Enable FEM in RX LNA mode (CSD=1, CPS=0) */
}

static void drawOled() {
  oled.clearBuffer();
  oled.setFont(u8g2_font_6x10_tf);
  oled.drawStr(0, 10, "HELTEC V4 LORA RX-ONLY");
  oled.drawHLine(0, 13, 128);

  char line[32];
  snprintf(line, sizeof(line), "915.0MHz PA_TX:LOCKED");
  oled.drawStr(0, 25, line);

  snprintf(line, sizeof(line), "RX Pkts: %lu (%uB)", (unsigned long)g_rxCount, (unsigned)g_lastLen);
  oled.drawStr(0, 37, line);

  if (g_rxCount > 0) {
    snprintf(line, sizeof(line), "RSSI:%.1f SNR:%.1f", g_lastRssi, g_lastSnr);
  } else {
    snprintf(line, sizeof(line), "Listening SF11/BW250...");
  }
  oled.drawStr(0, 49, line);

  if (gps.location.isValid()) {
    snprintf(line, sizeof(line), "GPS:%.4f,%.4f", gps.location.lat(), gps.location.lng());
  } else {
    snprintf(line, sizeof(line), "GPS: Sats=%lu (wait)", (unsigned long)gps.satellites.value());
  }
  oled.drawStr(0, 61, line);
  oled.sendBuffer();
}

void setup() {
  enforcePassiveFemRxOnly();

  /* Power on OLED & GNSS rails */
  pinMode(PIN_VEXT_CTRL, OUTPUT);
  digitalWrite(PIN_VEXT_CTRL, LOW);
  pinMode(PIN_VGNSS_CTRL, OUTPUT);
  digitalWrite(PIN_VGNSS_CTRL, HIGH);
  delay(60);

  Serial.begin(115200);
  Serial1.begin(9600, SERIAL_8N1, PIN_GNSS_RX, PIN_GNSS_TX);

  Wire.begin(PIN_OLED_SDA, PIN_OLED_SCL);
  oled.begin();
  drawOled();

  loraSPI.begin(PIN_LORA_SCK, PIN_LORA_MISO, PIN_LORA_MOSI, PIN_LORA_NSS);
  /* RadioLib 8.0: US915 Meshtastic LongFast params (906.875 MHz, BW 250 kHz, SF11, CR 4/5) */
  radio.tcxoVoltage = Voltage1V8;
  radio.useRegulatorLDO = false;
  ConfigLoRa_t cfg;
  cfg.frequency = 906875000UL;
  cfg.bandwidth = 250000UL;
  cfg.spreadingFactor = 11;
  cfg.codingRate = 5;
  cfg.syncWord = 0x2B;
  cfg.power = -9;
  cfg.preambleLength = 16;

  int state = radio.begin(cfg);
  if (state == RADIOLIB_ERR_NONE) {
    radio.setDio2AsRfSwitch(true);
    radio.setDio1Action(onLoraDio1);
    radio.startReceive();
    g_radioOk = true;
  }
  drawOled();
}

void loop() {
  enforcePassiveFemRxOnly();

  while (Serial1.available() > 0) {
    gps.encode((char)Serial1.read());
  }

  if (g_radioOk && g_rxFlag) {
    g_rxFlag = false;
    uint8_t buf[256];
    size_t len = radio.getPacketLength();
    if (len > sizeof(buf)) {
      len = sizeof(buf);
    }
    int st = radio.readData(buf, len);
    if (st == RADIOLIB_ERR_NONE || st == RADIOLIB_ERR_CRC_MISMATCH) {
      g_rxCount++;
      g_lastLen = len;
      g_lastRssi = radio.getRSSI();
      g_lastSnr = radio.getSNR();
    }
    radio.startReceive();
    drawOled();
  }

  uint32_t now = millis();
  if (now - g_lastReportMs >= 3000) {
    g_lastReportMs = now;
    drawOled();

    JsonDocument doc;
    doc["device"] = "heltec-v4-lora-gnss-monitor";
    doc["mode"] = "passive-rx-only";
    doc["pa_tx_gpio46_locked_low"] = (digitalRead(PIN_FEM_PA_TX) == LOW);
    doc["sx1262_ready"] = g_radioOk;
    doc["freq_mhz"] = 906.875;
    doc["lora_rx_packets"] = g_rxCount;
    doc["last_rssi_dbm"] = g_lastRssi;
    doc["last_snr_db"] = g_lastSnr;
    doc["gps_valid"] = gps.location.isValid();
    doc["gps_sats"] = gps.satellites.value();
    if (gps.location.isValid()) {
      doc["lat"] = gps.location.lat();
      doc["lon"] = gps.location.lng();
    }
    serializeJson(doc, Serial);
    Serial.println();
  }
}
