# DEV-NODE RF Lab — Verified Hardware Inventory & Pinout Reference

All boards below were fingerprinted **non-destructively** (`esptool v5.7.0` + passive serial sniff) on **`DEV-NODE`** (`aarch64` Debian 13 `trixie`). Always run `devnode-mcu-backup <port>` before flashing any board!

---

## 1. Plugged-In Port & Silicon Map

| Port (`/dev/serial/by-id/...`) | Board Model | Chip & Rev | Flash / PSRAM | Base MAC | Live Factory State |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `/dev/ttyACM0` (`1a86:55d3` CH343 `<ch343-serial>`, `3-1.3`) | **Waveshare `ESP32-C5-WIFI6-KIT` (`N32R8`)** | `ESP32-C5HR8` (`v1.2`, 240 MHz RISC-V) | **32 MB** / **8 MB PSRAM** | `<device-mac>` (EUI-64 `<device-mac>:A9:EC`) | Waveshare `ESP32-C5-WIFI6-KIT-N32R8-DemoTe` (`ESP-IDF v5.5.1`) |
| `/dev/ttyACM1` (`303a:1001`, `1-2`) | **Heltec `WiFi LoRa 32 V4` (`HTIT-WB32LAF V4.2`)** | `ESP32-S3R2` (`v0.2`, Dual-Core 240 MHz) | **16 MB** / **2 MB PSRAM** | `<device-mac>` | Heltec Factory Test (`ESP32ChipID=AC65A11B5BF8` / `IO Output test...`) |
| `/dev/ttyACM2` (`303a:1001`, `1-1.1`) | **LILYGO `T-Dongle-S3`** | `ESP32-S3` (`v0.2`, Dual-Core 240 MHz) | **16 MB** / No PSRAM | `<device-mac>` | LILYGO Factory Demo (`Hello T-Dongle-S3`) |
| `/dev/ttyACM3` / `/dev/ttyACM4` (`303a:1001`, `1-1.3.4`) | **Waveshare `ESP32-C5-Zero`** | `ESP32-C5HF4` (`v1.0`, 240 MHz RISC-V) | **4 MB** (XMC) / No PSRAM | `<device-mac>` (EUI-64 `<device-mac>:28:60`) | Factory-Blank Flash (`invalid header: 0xffffffff`) |
| `/dev/ttyUSB0` (`1a86:7523` CH340, `1-1.3.1`) | **ESP32 CYD (`ESP32-2432S028R` 2.8" 320x240 Touch TFT)** | `ESP32-D0WD-V3` (`v3.1`, Dual-Core 240 MHz) | **4 MB** (`c4:6016`) / No PSRAM | `<device-mac>` | **`ESP32 Marauder v1.21.1`** (`ESP-IDF v4.4.5` — live passive scanning wired via `devnode-marauder` & Field Ops GUI!) |
| `wlan1` (`0cf3:9271`, `3-1.1`) | **Qualcomm Atheros `AR9271` (`UB91`)** | `AR9271` (`ath9k_htc` FW `1.4.0`) | External 2 dBi 2.4 GHz | `<device-mac>` | Dedicated Unmanaged Passive 2.4 GHz Monitor Radio |
| `hci1` (`2357:0604`, `3-1.2`) | **TP-Link Bluetooth USB Adapter** | `btusb` USB BLE 5.x | — | `<device-mac>` | Secondary USB BLE Controller alongside onboard `hci0` |

---

## 2. Board Pinouts & RF Safety Rules

### A. Heltec `WiFi LoRa 32 V4` (`HTIT-WB32LAF V4.2` — `ESP32-S3R2` + `SX1262` + `GC1109` 27/28 dBm FEM)
> **CRITICAL PA SAFETY:** Never power or transmit into the `GC1109` 27/28 dBm front-end without a 915 MHz antenna attached to the IPEX/SMA connector! In passive scanner firmware, **`GPIO 46` (`LORA_PA_TX_EN / CPS`) is hard-driven `LOW`** so the high-power transmit PA stage remains physically disabled while the LNA receive path operates passively.

- **SX1262 SPI Bus:** `NSS (CS) = GPIO 8`, `SCK = GPIO 9`, `MOSI = GPIO 10`, `MISO = GPIO 11`, `RST = GPIO 12`, `BUSY = GPIO 13`, `DIO1 = GPIO 14`
- **GC1109 Front-End Module (FEM):** `VFEM_PWR = GPIO 7` (`HIGH` = power FEM), `FEM_CSD (EN) = GPIO 2` (`HIGH` = active), `FEM_CPS (PA_TX_EN) = GPIO 46` (**`LOW` = RX LNA ONLY / TX DISABLED**)
- **0.96" SSD1315 I2C OLED (128x64):** `Vext_Ctrl = GPIO 36` (`LOW` = OLED 3.3V ON), `SDA = GPIO 17`, `SCL = GPIO 18`, `OLED_RST = GPIO 21`
- **SH1.25-8P GNSS / L76K Port:** `VGNSS_CTRL = GPIO 34`, `MCU_RX (from GPS TX) = GPIO 38`, `MCU_TX (to GPS RX) = GPIO 39`, `GNSS_WAKE = GPIO 40`, `GNSS_RST = GPIO 42`
- **Controls & Battery:** `PRG Button = GPIO 0`, `White LED = GPIO 35`, `VBAT_ADC = GPIO 1`, `ADC_CTRL = GPIO 37`

### B. Waveshare `ESP32-C5-WIFI6-KIT` (`N32R8`) & `ESP32-C5-Zero` (`HF4`)
- **Architecture:** 240 MHz 32-bit RISC-V + 40 MHz LP Core (`esp32c5` target in `ESP-IDF v5.5.6` and `arduino-esp32 3.x`)
- **Tri-Radio Capabilities:** Dual-Band Wi-Fi 6 (`2.4 GHz` Ch 1–14 + `5 GHz` Ch 36–165), BLE 5.0, IEEE 802.15.4 (`2405–2480 MHz` Ch 11–26 Zigbee 3.0 / Thread / Matter)
- **Boot / Strapping Button:** `BOOT = GPIO 28` (Note: ESP32-C5 uses `GPIO 28`, NOT `GPIO 0`!)
- **USB & UART:** Native USB Serial/JTAG (`D- = GPIO 13`, `D+ = GPIO 14`); UART0 (`TX = GPIO 11`, `RX = GPIO 12` -> CH343 on `WIFI6-KIT`)
- **Onboard WS2812 RGB LED:** `GPIO 27`

### C. LILYGO `T-Dongle-S3` (`ESP32-S3`, 16 MB Flash)
- **0.96" ST7735 IPS LCD (160x80 SPI):** `CS = GPIO 4`, `SDA (MOSI) = GPIO 3`, `SCL (SCLK) = GPIO 5`, `DC = GPIO 2`, `RST = GPIO 1`, `Backlight (LEDA, Active LOW) = GPIO 38`
- **APA102 RGB LED:** `DATA = GPIO 40`, `CLK = GPIO 39`
- **Hidden TF / microSD (`SD_MMC` 4-bit):** `CLK = GPIO 12`, `CMD = GPIO 16`, `D0 = GPIO 14`, `D1 = GPIO 17`, `D2 = GPIO 21`, `D3 = GPIO 18`
- **User / Boot Button:** `GPIO 0`
