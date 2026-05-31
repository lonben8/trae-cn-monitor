/**
 * Trae CN Status Dashboard — ESP32-S3-LCD-1.47B
 *
 * 精简显示：状态 / Model / Tool / Activity + 右上角时间
 * 中文支持：SPIFFS 加载 cn.vlw 字库，无字库时回退英文
 * 横竖屏：QMI8658 6轴传感器自动旋转
 *
 * === 设置 ===
 * 1. 改下方 WIFI_SSID / WIFI_PASS / STATUS_HOST
 * 2. 编译烧录
 * 3. (可选) 上传 cn.vlw 到 SPIFFS 启用中文
 */

#include <WiFi.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>
#include <TFT_eSPI.h>
#include <SPIFFS.h>
#include <Wire.h>

// ==================== 配置 ====================
const char* WIFI_SSID   = "your-wifi-name";
const char* WIFI_PASS   = "your-wifi-password";
const char* STATUS_HOST = "192.168.x.x";
const int   STATUS_PORT = 8321;
const int   POLL_INTV   = 2000;
// =================================================

TFT_eSPI tft = TFT_eSPI();
#define LED_PIN  38

// ==================== 字库 ====================
// 将 cn.vlw 放入 data/cn.vlw，用 ArduinoESP32 的 SPIFFS 上传工具
// 生成工具: TFT_eSPI/Tools/FontConvert/FontConvert.pde
// 选择字符: 空闲忙碌等待模型工具活动状态时分
bool fontCN = false;

void loadFont() {
    if (SPIFFS.begin(true) && SPIFFS.exists("/cn.vlw")) {
        tft.loadFont("/cn.vlw", SPIFFS);
        fontCN = true;
        Serial.println("[Font] cn.vlw OK");
    } else {
        Serial.println("[Font] no cn.vlw, use EN");
    }
}

String label(const String& en, const char* cn) {
    return fontCN ? String(cn) : en;
}

// ==================== 6轴IMU ====================
#define IMU_ADDR 0x6B
#define IMU_SDA  8
#define IMU_SCL  9
bool imuOK = false;
int lastOrient = -1;

void initIMU() {
    Wire.begin(IMU_SDA, IMU_SCL);
    Wire.beginTransmission(IMU_ADDR);
    if (Wire.endTransmission()) { Serial.println("[IMU] none"); return; }
    Wire.beginTransmission(IMU_ADDR);
    Wire.write(0x00); Wire.endTransmission();
    Wire.requestFrom(IMU_ADDR, 1);
    if (!Wire.available() || Wire.read() != 0x6C) return;
    Wire.beginTransmission(IMU_ADDR);
    Wire.write(0x02); Wire.write(0b00000011);
    Wire.write(0x03); Wire.write(0x00);
    Wire.write(0x08); Wire.write(0x00);
    Wire.endTransmission();
    imuOK = true;
    Serial.println("[IMU] QMI8658 ready");
}

int readOrient() {
    if (!imuOK) return lastOrient;
    Wire.beginTransmission(IMU_ADDR);
    Wire.write(0x35); Wire.endTransmission();
    Wire.requestFrom(IMU_ADDR, 6);
    if (Wire.available() < 6) return lastOrient;
    short ax = (int16_t)(Wire.read() | (Wire.read() << 8));
    short ay = (int16_t)(Wire.read() | (Wire.read() << 8));
    Wire.read(); Wire.read(); // az
    return (abs(ax) > abs(ay)) ? ((ax > 0) ? 1 : 2) : 0;
}

// ==================== 颜色 ====================
#define C_GREEN  0x05A0
#define C_ORANGE 0xFD20
#define C_RED    0xA800
#define C_WHITE  0xFFFF
#define C_BLACK  0x0000
#define C_DIM    0x8410
#define C_YELLOW 0xFFE0
#define C_GRAY   0x4208

uint16_t bgCol(const String& s) {
    if (s == "idle")       return C_GREEN;
    if (s == "processing") return C_ORANGE;
    if (s == "waiting")    return C_RED;
    return C_GRAY;
}

String stLabel(const String& s) {
    if (s == "idle")       return label("FREE", "空闲");
    if (s == "processing") return label("WORK", "忙碌");
    if (s == "waiting")    return label("HOLD", "等待");
    return "???";
}

String nfld(const String& s, int n) {
    if (s.length() <= (unsigned)n) return s;
    return s.substring(0, n-1) + ".";
}

String hm(const String& iso) {
    if (iso.length() < 16) return "--:--";
    return iso.substring(11, 16);
}

// ==================== 绘制 ====================
void drawDash(const String& state, const String& model,
              const String& tool, const String& activity,
              const String& tstr) {
    uint16_t bg = bgCol(state);
    tft.fillScreen(bg);

    if (fontCN) tft.setTextDatum(MC_DATUM);
    bool wide = tft.width() > tft.height();
    int x = fontCN ? tft.width()/2 : 6;
    int w = tft.width(), h = tft.height();

    // 状态 + 时间
    if (fontCN) {
        tft.setTextSize(1);
        tft.setTextColor(C_WHITE, bg);
        tft.drawString(stLabel(state), w/2, 14);
    } else {
        tft.setTextSize(2);
        tft.setTextColor(C_WHITE, bg);
        tft.setCursor(6, 4);
        tft.print(stLabel(state));
    }

    tft.setTextDatum(TL_DATUM);
    tft.setTextSize(1);
    tft.setTextColor(C_YELLOW, bg);
    tft.setCursor(w - hm("00:00").length()*7 - 6, 6);
    tft.print(tstr);

    // 分隔线
    int y = fontCN ? 30 : 30;
    tft.drawLine(0, y, w, y, C_WHITE);
    y += 8;

    // 字段
    struct { const char* en; const char* cn; String val; int n; } rows[] = {
        {"Model","模型", model, wide ? 22 : 10},
        {"Tool", "工具", tool,  wide ? 22 : 10},
        {"Doing","活动", activity, wide ? 34 : 18},
    };
    for (auto& r : rows) {
        if (fontCN) {
            tft.setTextColor(C_DIM, bg);
            tft.drawString(r.cn, w/2, y);
            y += 16;
            tft.setTextColor(C_WHITE, bg);
            tft.drawString(nfld(r.val.length()>0?r.val:"--", r.n), w/2, y);
            y += 20;
        } else {
            tft.setTextSize(1);
            tft.setTextColor(C_DIM, bg);
            tft.setCursor(6, y);
            tft.print(r.en);
            tft.setTextSize(2);
            tft.setTextColor(C_WHITE, bg);
            tft.setCursor(50, y);
            tft.print(nfld(r.val.length()>0?r.val:"--", r.n));
            y += 24;
        }
    }

    tft.setTextSize(1);
    tft.setTextColor(C_DIM, bg);
    tft.setCursor(6, h-12);
    tft.print("trae monitor");
    tft.setTextDatum(TL_DATUM);
}

// ==================== LED ====================
#ifdef USE_NEOPIXEL
#include <Adafruit_NeoPixel.h>
Adafruit_NeoPixel rgb(1, LED_PIN, NEO_GRB+NEO_KHZ800);
void setLED(const String& s) {
    if (s=="idle")       rgb.setPixelColor(0, rgb.Color(0,40,0));
    else if (s=="processing") rgb.setPixelColor(0, rgb.Color(50,40,0));
    else if (s=="waiting")  rgb.setPixelColor(0, rgb.Color(60,0,0));
    else                  rgb.setPixelColor(0, rgb.Color(20,0,20));
    rgb.show();
}
#else
void setLED(const String& s) { (void)s; }
#endif

// ==================== HTTP ====================
bool fetchStat(JsonDocument& d) {
    HTTPClient h;
    String u = "http://"; u += STATUS_HOST; u += ":"; u += STATUS_PORT; u += "/status";
    h.begin(u); h.setTimeout(3000);
    int c = h.GET();
    if (c != 200) { h.end(); return false; }
    auto e = deserializeJson(d, h.getString());
    h.end(); return e == DeserializationError::Ok;
}

// ==================== WiFi ====================
void connectWiFi() {
    tft.fillScreen(C_BLACK);
    tft.setTextColor(C_WHITE, C_BLACK);
    tft.setTextSize(1);
    tft.setCursor(8,60); tft.print("WiFi");
    tft.setCursor(8,78); tft.print(WIFI_SSID);
    WiFi.mode(WIFI_STA);
    WiFi.begin(WIFI_SSID, WIFI_PASS);
    int d=0;
    while (WiFi.status() != WL_CONNECTED) {
        delay(400);
        tft.setCursor(8+(++d)*6,96); tft.print(".");
        if (d>35) { tft.setCursor(8,114); tft.setTextColor(C_RED,C_BLACK); tft.print("Timeout"); delay(3000); ESP.restart(); }
    }
    tft.setCursor(8,114);
    tft.setTextColor(C_GREEN,C_BLACK); tft.print("OK "); tft.print(WiFi.localIP());
    delay(1500);
}

// ==================== 主循环 ====================
String gs,gm,gt,ga;
int ferr=0;

void setup() {
    Serial.begin(115200);
    tft.begin(); tft.setRotation(0); tft.fillScreen(C_BLACK);
    pinMode(LED_PIN,OUTPUT); setLED("unknown");
    loadFont(); initIMU(); connectWiFi();
}

void loop() {
    if (imuOK) {
        int o=readOrient();
        if (o>=0 && o!=lastOrient) {
            tft.setRotation(((int[]){0,1,3,2})[o%4]);
            lastOrient=o; gs="";
            Serial.printf("[IMU] %d\n",o);
        }
    }

    JsonDocument d;
    if (fetchStat(d)) {
        ferr=0;
        String s=d["state"]|"unknown", m=d["_model"]|"", t=d["current_tool"]|"", a=d["activity"]|"", ts=hm(d["last_activity_at"]|"");
        if (s!=gs||m!=gm||t!=gt||a!=ga) { drawDash(s,m,t,a,ts); setLED(s); gs=s; gm=m; gt=t; ga=a; }
    } else {
        if (++ferr>=5) {
            int w=tft.width(),h=tft.height();
            tft.fillScreen(C_RED); tft.setTextColor(C_WHITE,C_RED); tft.setTextSize(1);
            tft.setCursor(w/2-50,h/2-10); tft.print("OFFLINE");
            tft.setCursor(w/2-50,h/2+6); tft.print(STATUS_HOST); tft.print(":"); tft.print(STATUS_PORT);
            setLED("waiting");
        }
    }
    delay(POLL_INTV);
}
