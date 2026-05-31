/**
 * TFT_eSPI User_Setup.h — Waveshare ESP32-S3-LCD-1.47B
 *
 * 将此文件复制到 Arduino 的 libraries/TFT_eSPI/User_Setups/ 目录，
 * 然后在 libraries/TFT_eSPI/User_Setup_Select.h 中取消注释以下行：
 *   #include <User_Setups/User_Setup.h>
 *
 * 引脚定义来自 Waveshare 官方 wiki:
 *   https://www.waveshare.net/wiki/ESP32-S3-LCD-1.47B
 */

#define USER_SETUP_INFO "Waveshare ESP32-S3-LCD-1.47B"

// ST7789 驱动
#define ST7789_DRIVER
#define TFT_WIDTH  172
#define TFT_HEIGHT 320

// SPI 引脚
#define TFT_MOSI  45
#define TFT_SCLK  40
#define TFT_CS    42
#define TFT_DC    41
#define TFT_RST   39
#define TFT_BL    46

// SPI 频率
#define SPI_FREQUENCY  80000000
#define SPI_READ_FREQUENCY  20000000

// 使用 ESP32 的 VSPI
#define TFT_SPI_PORT 1

// 背光控制
#define TFT_BACKLIGHT_ON HIGH
