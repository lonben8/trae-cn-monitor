# Trae CN 状态监控

实时监控 **Trae CN** IDE 的工作状态，通过网页仪表盘或 ESP32 硬件屏幕显示。

[![Python](https://img.shields.io/badge/Python-3.8%2B-blue)](https://python.org)
[![ESP32](https://img.shields.io/badge/ESP32-S3-orange)](https://www.waveshare.net/wiki/ESP32-S3-LCD-1.47B)
[![License](https://img.shields.io/badge/License-MIT-green)](LICENSE)

---

## 效果一览

### 网页仪表盘

![dashboard](https://img.shields.io/badge/status-running-brightgreen)

实时显示：
- 🟢🟠🔴 红绿灯三态状态指示
- 当前 AI 模型名和工具调用
- 按模型、项目、日期的 Token 消耗统计
- 最近的会话列表和工具调用时间线

### ESP32 硬件屏

| 🟢 空闲 | 🟠 忙碌 | 🔴 等待操作 |
|---------|---------|-----------|
| 绿色背景 + FREE | 橙色背景 + WORK | 红色背景 + HOLD |
| 等待用户输入 | AI 正在生成/执行 | 需要用户确认操作 |

- 172×320 LCD，竖屏横屏自动切换（6 轴 IMU）
- WS2812 RGB LED 同步颜色指示
- 支持 SPIFFS 加载中文字库（可选）

---

## 快速开始

### 依赖

- Python 3.8+
- 可选: `pycryptodome`（用于数据库统计功能）

### 一键启动（Windows）

```bash
# 双击 start.bat，或命令行：
start.bat
```

### 手动启动

```bash
# 1. 安装依赖
pip install pycryptodome

# 2. 提取数据库密钥
python extract_key.py

# 3. 启动服务器
python trae-monitor.py

# 4. 打开网页
# http://localhost:8321/dashboard
```

---

## API 端点

| 端点 | 说明 | 用途 |
|------|------|------|
| `GET /status` | 实时状态 JSON | ESP32 / 网页轮询 |
| `GET /stats` | 完整统计数据 | 仪表盘 |
| `GET /stats/models` | 模型使用排行 | 图表 |
| `GET /stats/projects` | 项目使用排行 | 图表 |
| `GET /stats/daily` | 每日 Token 趋势 | 柱状图 |
| `GET /dashboard` | 网页仪表盘 | 浏览器 |
| `GET /sim` | ESP32 屏幕模拟器 | 预览硬件效果 |

### /status 响应格式

```json
{
  "state": "idle | processing | waiting",
  "mode": "auto",
  "current_tool": "Write | Run Command | ...",
  "activity": "等待输入... | 处理中 [model] | ...",
  "turn_count": 882,
  "project": "ESP32_2",
  "_model": "deepseek-v4-flash",
  "_tokens": 87486,
  "_session": "会话标题"
}
```

### 状态说明

| 状态 | JSON 值 | 含义 |
|------|---------|------|
| 🟢 空闲 | `idle` | 等待用户输入 |
| 🟠 忙碌 | `processing` | AI 正在生成/执行工具 |
| 🔴 等待操作 | `waiting` | AI 需要用户确认 |

---

## 检测原理

Trae CN 基于 VS Code（Electron），AI 聊天面板的所有操作都会输出结构化 JSON 到日志文件。

### 实时状态（renderer.log）

| 日志事件 | 捕获的信息 |
|---------|-----------|
| `icube_task_monitor` | 运行中 / 等待 / 已完成会话数 |
| `tool_call_show` | 当前调用的工具类型、模型名 |
| `confirm_info` | 是否需要用户确认操作 |
| `code_comp_shown` | AI 开始生成响应 |

程序实时解析这些事件，无需侵入式 Hook。

### 历史统计（SQLCipher DB）

Trae CN 使用 SQLCipher 4 加密本地 SQLite 数据库。脚本通过进程内存扫描提取密钥后解密，读取：

| 表 | 数据 |
|----|------|
| `chat_turn` | 每轮对话的模型、Token 消耗 |
| `chat_session` | 会话标题、创建时间 |
| `project` | 项目路径映射 |

---

## 项目结构

```
├── trae-monitor.py         主程序（日志解析 + HTTP 服务器）
├── dashboard.html          网页仪表盘
├── extract_key.py          数据库密钥提取工具
├── key.json                提取到的密钥（自动生成）
├── start.bat               Windows 一键启动脚本
├── esp32-sim.html          ESP32 屏幕模拟器
├── README.md               ← 你正在看
└── esp32-status-dashboard/
    ├── esp32-status-dashboard.ino   ESP32 固件
    ├── User_Setup.h                 TFT_eSPI 引脚配置
    └── data/                       中文字库目录（可选）
        └── cn.vlw                  由你生成
```

---

## ESP32 硬件指南

### 硬件需求

| 组件 | 说明 |
|------|------|
| 主控 | [Waveshare ESP32-S3-LCD-1.47B](https://www.waveshare.net/wiki/ESP32-S3-LCD-1.47B) |
| 屏幕 | 1.47寸 172×320 RGB LCD（ST7789） |
| 传感器 | 板载 QMI8658 6 轴 IMU（加速度计+陀螺仪） |
| LED | 板载 WS2812 RGB LED |

### 烧录步骤

#### 1. 安装 Arduino 依赖库

| 库名 | 作者 | 用途 |
|------|------|------|
| [TFT_eSPI](https://github.com/Bodmer/TFT_eSPI) | Bodmer | LCD 驱动 |
| [ArduinoJson](https://arduinojson.org) | Benoit Blanchon | JSON 解析 |

#### 2. 配置 LCD 引脚

将 `esp32-status-dashboard/User_Setup.h` **复制替换**到：

```
Arduino/libraries/TFT_eSPI/User_Setups/User_Setup.h
```

然后在 `Arduino/libraries/TFT_eSPI/User_Setup_Select.h` 中确保引用此文件。

#### 3. 修改 Wi-Fi 配置

打开 `esp32-status-dashboard/esp32-status-dashboard.ino`，修改：

```cpp
const char* WIFI_SSID   = "你的WiFi名称";
const char* WIFI_PASS   = "你的WiFi密码";
const char* STATUS_HOST = "192.168.x.x";  // 运行 trae-monitor.py 的电脑 IP
```

#### 4. 烧录

选择开发板: `ESP32S3 Dev Module`，Flash Size: `16MB`，烧录。

### 中文字库（可选）

固件默认显示英文，如需中文：

1. 下载 [Processing](https://processing.org/download)
2. 打开字体转换工具：
   ```
   Arduino/libraries/TFT_eSPI/Tools/FontConvert/FontConvert.pde
   ```
3. 在 Processing 中运行，点 `Select font` 选择中文字体（如 微软雅黑）
4. 在 `Characters` 框输入：
   ```
   空闲忙碌等待模型工具活动状态时分
   ```
5. 点 `Save`，保存为 `cn.vlw`
6. 放入 `esp32-status-dashboard/data/cn.vlw`
7. 用 Arduino 的 `工具 → ESP32 数据上传` 烧录 SPIFFS

上传成功后，屏幕自动显示中文，无需修改代码。

### 效果预览

| 无字库 | 有字库 |
|--------|--------|
| `FREE` (绿) | `空闲` (绿) |
| `WORK` (橙) | `忙碌` (橙) |
| `HOLD` (红) | `等待` (红) |

---

## 密钥管理

Trae CN 的本地数据库使用 SQLCipher 4 加密。

`extract_key.py` 会自动从 Trae 进程内存中提取密钥：

```bash
# 提取密钥（首次）
python extract_key.py

# 强制重新扫描内存
python extract_key.py --force
```

提取成功后会生成 `key.json`，服务器自动读取。

**需要重新提取的情况：**
- Trae CN 更新版本后
- 删除 `key.json` 后
- 提示 "HMAC 验证失败" 时

---

## 技术栈

| 层 | 技术 |
|----|------|
| 后端 | Python 3 + http.server（无框架依赖） |
| 前端 | 纯 HTML/CSS/JS（无框架依赖） |
| 硬件 | Arduino C++（TFT_eSPI + ArduinoJson） |
| 数据库 | SQLCipher 4 → AES-256-CBC 解密 |
| 传感器 | QMI8658 I2C 驱动（加速度计） |

---

## 致谢

- [Oh-My-Trae/trae-db-decrypt](https://github.com/Oh-My-Trae/trae-db-decrypt) — 数据库解密方案参考，提供了 SQLCipher 4 页面级解密和进程内存扫描的实现思路
- [Bodmer/TFT_eSPI](https://github.com/Bodmer/TFT_eSPI) — ESP32 LCD 驱动库
- [Benoit Blanchon/ArduinoJson](https://arduinojson.org) — ESP32 JSON 解析库

---

## License

MIT
