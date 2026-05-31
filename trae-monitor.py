#!/usr/bin/env python3
"""
Trae CN 状态监控 — 完整版
监听 0.0.0.0:8321

数据来源：
  1. renderer.log → 实时事件（工具调用、模型、会话状态）
  2. 解密 DB    → 历史统计（Token、项目、模型频率）

端点：
  /status     → 实时状态（给 ESP32 用）
  /stats      → 历史统计数据
  /dashboard  → 网页仪表盘
"""

import argparse
import json
import os
import re
import sqlite3
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from Crypto.Cipher import AES

# ==================== 配置 ====================
DEFAULT_PORT = 8321
IDLE_TIMEOUT = 3

APPDATA = os.environ.get("APPDATA", "C:/Users/Public")
TRAE_ROOT = Path(APPDATA) / "Trae CN"
LOG_DIR = TRAE_ROOT / "logs"
DB_PATH = TRAE_ROOT / "ModularData" / "ai-agent" / "database.db"
DECRYPTED_PATH = DB_PATH.parent / "database_decrypted.db"
TZ_BEIJING = timezone(timedelta(hours=8), "Asia/Shanghai")

# 数据库密钥（优先从 key.json 读取）
def load_key() -> bytes:
    key_file = Path(__file__).parent / "key.json"
    if key_file.exists():
        try:
            with open(key_file) as f:
                data = json.load(f)
            return bytes.fromhex(data["enc_key"])
        except Exception:
            pass
    # 默认已知密钥
    return bytes.fromhex("3605f6691095a993f03d5009c918352ef5be31ae31e8f000212b81ff058da773")

SQLCIPHER_KEY = load_key()

# =====================================================
#  数据库工具
# =====================================================


def decrypt_db():
    """解密数据库"""
    if not DB_PATH.exists() or DECRYPTED_PATH.exists():
        return DECRYPTED_PATH.exists()
    try:
        PAGE_SZ, SALT_SZ, RESERVE_SZ, IV_SZ = 4096, 16, 80, 16
        SQLITE_HDR = b"SQLite format 3\0"
        with open(DB_PATH, "rb") as fin, open(DECRYPTED_PATH, "wb") as fout:
            file_size = DB_PATH.stat().st_size
            total = file_size // PAGE_SZ
            for pg in range(1, total + 1):
                page = fin.read(PAGE_SZ)
                if len(page) < PAGE_SZ: page += b"\x00" * (PAGE_SZ - len(page))
                iv = page[PAGE_SZ - RESERVE_SZ: PAGE_SZ - RESERVE_SZ + IV_SZ]
                cipher = AES.new(SQLCIPHER_KEY, AES.MODE_CBC, iv)
                if pg == 1:
                    enc = page[SALT_SZ: PAGE_SZ - RESERVE_SZ]
                    fout.write(bytes(bytearray(SQLITE_HDR + cipher.decrypt(enc) + b"\x00" * RESERVE_SZ)))
                else:
                    fout.write(cipher.decrypt(page[:PAGE_SZ - RESERVE_SZ]) + b"\x00" * RESERVE_SZ)
        return True
    except Exception as e:
        print(f"⚠️  解密失败: {e}")
        return False


def query_db_stats():
    """从解密 DB 查询统计数据"""
    if not DECRYPTED_PATH.exists() and not decrypt_db():
        return None
    try:
        conn = sqlite3.connect(str(DECRYPTED_PATH), timeout=2)
        cur = conn.cursor()

        # 1. 模型使用统计
        model_stats = defaultdict(lambda: {"turns": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0})
        rows = cur.execute("SELECT context FROM chat_turn WHERE context IS NOT NULL").fetchall()
        for (ctx_str,) in rows:
            try:
                ctx = json.loads(ctx_str)
                tu = ctx.get("token_usage", {})
                mi = ctx.get("persist_user_message_context", {}).get("model_info", {})
                mn = mi.get("config_name", mi.get("model_name", "unknown")).split("//")[-1]
                model_stats[mn]["turns"] += 1
                model_stats[mn]["total_tokens"] += tu.get("total_tokens", 0) or 0
                model_stats[mn]["prompt_tokens"] += tu.get("prompt_tokens", 0) or 0
                model_stats[mn]["completion_tokens"] += tu.get("completion_tokens", 0) or 0
            except: pass

        # 2. 项目统计
        proj_stats = defaultdict(lambda: {"turns": 0, "tokens": 0, "sessions": set()})
        rows2 = cur.execute("""
            SELECT p.absolute_path, ct.context
            FROM chat_turn ct
            JOIN session_project sp ON sp.session_id = ct.session_id
            JOIN project p ON p.project_id = sp.project_id
            WHERE ct.context IS NOT NULL
        """).fetchall()
        for path, ctx_str in rows2:
            try:
                pname = os.path.basename(os.path.normpath(path)) if path else "unknown"
                ctx = json.loads(ctx_str)
                proj_stats[pname]["turns"] += 1
                proj_stats[pname]["tokens"] += ctx.get("token_usage", {}).get("total_tokens", 0) or 0
            except: pass

        # 3. 会话列表
        sessions = []
        rows3 = cur.execute("""
            SELECT cs.session_title, cs.created_at, cs.updated_at, cs.session_type,
                   (SELECT count(*) FROM chat_turn ct WHERE ct.session_id = cs.session_id) as turn_count
            FROM chat_session cs
            ORDER BY cs.updated_at DESC LIMIT 20
        """).fetchall()
        for s in rows3:
            sessions.append({
                "title": s[0] or "(无标题)",
                "created": datetime.fromtimestamp(s[1], TZ_BEIJING).isoformat() if s[1] else "",
                "updated": datetime.fromtimestamp(s[2], TZ_BEIJING).isoformat() if s[2] else "",
                "type": s[3],
                "turns": s[4],
            })

        # 4. 总体统计
        total_turns = sum(s["turns"] for s in model_stats.values())
        total_tokens = sum(s["total_tokens"] for s in model_stats.values())

        # 5. 每日 Token 趋势
        daily = defaultdict(lambda: {"tokens": 0, "turns": 0})
        rows4 = cur.execute("SELECT created_at, context FROM chat_turn WHERE context IS NOT NULL").fetchall()
        for ts, ctx_str in rows4:
            try:
                day = datetime.fromtimestamp(ts, TZ_BEIJING).strftime("%Y-%m-%d")
                ctx = json.loads(ctx_str)
                daily[day]["tokens"] += ctx.get("token_usage", {}).get("total_tokens", 0) or 0
                daily[day]["turns"] += 1
            except: pass

        conn.close()

        return {
            "total_sessions": len(sessions),
            "total_turns": total_turns,
            "total_tokens": total_tokens,
            "models": [{"name": k, **v} for k, v in sorted(model_stats.items(), key=lambda x: -x[1]["turns"])],
            "projects": [{"name": k, "turns": v["turns"], "tokens": v["tokens"], "sessions": len(v["sessions"])}
                        for k, v in sorted(proj_stats.items(), key=lambda x: -x[1]["turns"])],
            "sessions": sessions,
            "daily": [{"date": k, **v} for k, v in sorted(daily.items())],
        }
    except Exception as e:
        print(f"⚠️  DB 查询失败: {e}")
        return None


# =====================================================
#  Renderer 日志解析器（实时事件）
# =====================================================


class RendererLogParser:
    """解析 Trae renderer.log 中的所有 JSON 事件"""

    EVENT_PATTERNS = {
        "task_monitor": re.compile(r'event:\s+icube_task_monitor\s*;\s*params:\s*(\{.*\})'),
        "tool_call": re.compile(r'event:\s+tool_call_show\s*;\s*params:\s*(\{.*\})'),
        "tool_success": re.compile(r'event:\s+tool_call_success\s*;\s*params:\s*(\{.*\})'),
        "tool_fail": re.compile(r'event:\s+tool_call_fail\s*;\s*params:\s*(\{.*\})'),
        "run_script": re.compile(r'event:\s+run_script_show\s*;\s*params:\s*(\{.*\})'),
        "script_success": re.compile(r'event:\s+run_script_success\s*;\s*params:\s*(\{.*\})'),
        "file_tool": re.compile(r'event:\s+file_tool_show\s*;\s*params:\s*(\{.*\})'),
        "code_block": re.compile(r'event:\s+code_block\s*;\s*params:\s*(\{.*\})'),
        "confirm_info": re.compile(r'\[PlanItemStreamParser\]\s+confirm_info\s+received\s+(\{.*\})'),
        "chat_scroll": re.compile(r'chat_scroll\s+start\s+(\{.*\})'),
        "code_comp": re.compile(r'event:\s+code_comp_(\w+)\s*;\s*params:\s*(\{.*\})'),
    }

    # 思考中状态的事件名
    REASONING_START_EVENTS = {"shown"}
    REASONING_END_EVENTS = {"complete_shown"}

    def __init__(self):
        self._renderer_log: Path | None = None
        self._last_position = 0

        # 实时状态
        self.running_sessions = 0
        self.waiting_sessions = 0
        self.completed_sessions = 0
        self.unread_count = 0
        self.current_model = ""
        self.current_agent = ""
        self.current_tool = ""
        self.last_tools = []      # 最近的工具调用
        self.last_event_time = 0.0
        self.is_busy = False
        self.session_id = ""

        # 用户交互状态
        self.waiting_for_user = False        # AI 在等你操作
        self.waiting_since = 0.0             # 从何时开始等
        self.last_confirm_status = ""        # unconfirmed / confirmed
        self.last_message_finished = True    # 最后一条消息是否完成

        # （思考中状态已移除）

        # 实时统计（从日志事件累积）
        self.tool_counts = defaultdict(int)         # 各工具调用次数
        self.model_counts = defaultdict(int)        # 各模型使用次数
        self.tool_timeline = []                     # 最近工具调用时间线

    def find_latest_renderer_log(self):
        """找到最新的 renderer.log（遍历所有目录和 window 子目录）"""
        if not LOG_DIR.exists(): return None
        dirs = sorted(LOG_DIR.iterdir(), key=lambda p: p.name, reverse=True)
        for d in dirs:
            if not (d.is_dir() and d.name.startswith("20")):
                continue
            # 检查所有 window 目录
            for wd in sorted(d.iterdir(), reverse=True):
                if wd.is_dir() and wd.name.startswith("window"):
                    candidate = wd / "renderer.log"
                    if candidate.exists():
                        return candidate
        return None

    def poll(self):
        now = time.time()

        # 每次 poll 都检查是否有更新的日志目录
        latest = self.find_latest_renderer_log()
        if latest is None:
            self._renderer_log = None
            return self._build_status()

        # 如果发现了新日志（新窗口），切换过去
        if latest != self._renderer_log:
            self._renderer_log = latest
            self._last_position = latest.stat().st_size
            # 重置用户等待状态（新窗口 = 新会话）
            self.waiting_for_user = False
            self.last_confirm_status = ""
            print(f"[log] switched to: {latest}")

        if not self._renderer_log or not self._renderer_log.exists():
            return self._build_status()

        try:
            current_size = self._renderer_log.stat().st_size
            if current_size < self._last_position:
                self._last_position = 0
            if current_size > self._last_position:
                with open(self._renderer_log, "r", encoding="utf-8", errors="replace") as f:
                    f.seek(self._last_position)
                    for line in f:
                        self._parse_line(line.strip(), now)
                self._last_position = current_size
        except (OSError, PermissionError):
            pass

        if self.last_event_time > 0:
            self.is_busy = (time.time() - self.last_event_time) < IDLE_TIMEOUT
        else:
            self.is_busy = False

        return self._build_status()

    def _parse_line(self, line: str, now: float):
        for ev_type, pattern in self.EVENT_PATTERNS.items():
            m = pattern.search(line)
            if not m:
                continue
            try:
                data = json.loads(m.group(1))
            except (json.JSONDecodeError, TypeError):
                continue

            # --- 会话状态监控（有运行中会话 = 忙碌）---
            if ev_type == "task_monitor":
                self.running_sessions = int(data.get("runining_session_cnt", 0))
                self.waiting_sessions = int(data.get("waiting_session_cnt", 0))
                self.completed_sessions = int(data.get("completed_session_cnt", 0))
                self.unread_count = int(data.get("unread_message_count", 0))
                self.session_id = data.get("session_ids", "").split(",")[0] if "session_ids" in data else ""
                if self.running_sessions > 0:
                    self.last_event_time = now

            # --- 工具调用（AI 在干活 = 忙碌）---
            elif ev_type == "tool_call":
                tool = data.get("tool_type", "")
                model = data.get("chat_model", "").split("//")[-1]
                self.last_event_time = now
                if tool:
                    self.current_tool = tool
                    self.tool_counts[tool] += 1
                    now_str = datetime.now(TZ_BEIJING).strftime("%H:%M:%S")
                    self.tool_timeline.append({"time": now_str, "tool": tool, "event": "start"})
                    if len(self.tool_timeline) > 20:
                        self.tool_timeline = self.tool_timeline[-20:]
                if model:
                    self.current_model = model
                    self.model_counts[model] += 1
                self.current_agent = data.get("agent_name", "")
                self.session_id = data.get("session_id", self.session_id)

            # --- 脚本执行（AI 在跑命令 = 忙碌）---
            elif ev_type in ("run_script", "script_success"):
                self.last_event_time = now
                tool = "run_command"
                self.current_tool = tool
                self.tool_counts[tool] += 1
                now_str = datetime.now(TZ_BEIJING).strftime("%H:%M:%S")
                status = "running" if ev_type == "run_script" else "success"
                self.tool_timeline.append({"time": now_str, "tool": "run_command", "event": status})
                if len(self.tool_timeline) > 20:
                    self.tool_timeline = self.tool_timeline[-20:]

            # --- 文件工具 ---
            elif ev_type == "file_tool":
                tool = data.get("tool_type", "")
                if tool:
                    self.current_tool = tool
                    self.tool_counts[tool] += 1

            # --- 代码块生成 ---
            elif ev_type == "code_block":
                line_count = data.get("code_line_count", 0)
                char_count = data.get("code_char_length", 0)

            # --- 确认信息（含用户等待状态） ---
            elif ev_type == "confirm_info":
                self.current_tool = data.get("toolName", self.current_tool)
                status = data.get("confirmStatus", "")
                self.last_confirm_status = status
                if status == "unconfirmed":
                    self.waiting_for_user = True
                    self.waiting_since = now
                else:
                    # 用户点了确认，AI 继续干活
                    self.waiting_for_user = False
                    self.last_event_time = now

            # --- 思考中状态 ---
            elif ev_type == "code_comp":
                # data 在 m.group(2) 里
                suffix = m.group(1)  # "shown" 或 "complete_shown"
                try:
                    d2 = json.loads(m.group(2))
                except (json.JSONDecodeError, TypeError):
                    d2 = {}
                if suffix in self.REASONING_START_EVENTS:
                    self.is_reasoning = True
                    self.reasoning_since = time.time()
                elif suffix in self.REASONING_END_EVENTS:
                    self.is_reasoning = False
                    self.reasoning_duration = d2.get("duration", 0)
                # 思考阶段 = AI 在干活
                self.last_event_time = now

            # --- 聊天滚动 ---
            elif ev_type == "chat_scroll":
                finish = data.get("last_message_is_finish", "1")
                self.last_message_finished = (finish == "1")

            break  # 一行只匹配一次

    def _build_status(self) -> dict:
        now_dt = datetime.now(TZ_BEIJING)

        if not self._renderer_log:
            return {
                "state": "idle", "mode": "auto", "current_tool": "",
                "activity": "Trae 未运行",
                "session_started_at": "", "last_activity_at": now_dt.isoformat(),
                "turn_count": 0, "project": "", "os": sys.platform,
                "_model": "", "_tokens": 0, "_session": "",
                "_debug": {},
            }

        # 状态判定
        now_ts = time.time()
        waiting = self.waiting_for_user and (now_ts - self.waiting_since) < 300

        if waiting:
            state = "waiting"
            activity = "等待你确认操作"
        elif self.running_sessions > 0:
            state = "processing"
            activity = f"处理中 ({self.running_sessions}个会话)"
        elif self.is_busy:
            state = "processing"
            activity = "活跃中"
        else:
            state = "idle"
            if self.last_event_time > 0:
                secs = int(time.time() - self.last_event_time)
                activity = f"{secs}秒前处理完" if secs < 60 else f"{secs//60}分钟前处理完"
            else:
                activity = "等待输入..."

        # 工具名简化
        tool_display = self.current_tool.replace("_", " ").title() if self.current_tool else ""

        if self.current_model and state in ("processing", "waiting"):
            activity += f" [{self.current_model}]"

        return {
            "state": state,
            "mode": "auto",
            "current_tool": tool_display,
            "activity": activity,
            "session_started_at": "",
            "last_activity_at": now_dt.isoformat(),
            "turn_count": sum(self.tool_counts.values()),
            "project": "",
            "os": sys.platform,
            "_model": self.current_model,
            "_tokens": 0,
            "_session": "",
            "_debug": {
                "running_sessions": self.running_sessions,
                "waiting_sessions": self.waiting_sessions,
                "completed_sessions": self.completed_sessions,
                "unread_count": self.unread_count,
                "current_tool_raw": self.current_tool,
                "current_agent": self.current_agent,
                "waiting_for_user": self.waiting_for_user,
                "last_confirm_status": self.last_confirm_status,
                "message_finished": self.last_message_finished,
                "thinking_enabled": False,
                "model_counts": dict(self.model_counts),
                "tool_counts": dict(self.tool_counts),
                "tool_timeline": self.tool_timeline[-10:],
                "last_event_ago": round(time.time() - self.last_event_time, 1) if self.last_event_time > 0 else -1,
            },
        }


# =====================================================
#  HTTP
# =====================================================


class Handler(BaseHTTPRequestHandler):
    parser: "RendererLogParser | None" = None

    def do_GET(self):
        if self.path == "/":
            self._send_json({"service": "trae-monitor", "status": "ok"})
        elif self.path == "/dashboard":
            self._serve_file("dashboard.html")
        elif self.path == "/sim":
            self._serve_file("esp32-sim.html")
        elif self.path in ("/status", "/status.json"):
            data = self.parser.poll() if self.parser else {"error": "not ready"}
            self._send_json(data)
        elif self.path == "/stats":
            stats = query_db_stats()
            if stats:
                self._send_json(stats)
            else:
                self._send_json({"error": "DB not available", "hint": "pip install pycryptodome"}, 503)
        elif self.path == "/stats/models":
            s = query_db_stats()
            self._send_json(s["models"] if s and "models" in s else [])
        elif self.path == "/stats/projects":
            s = query_db_stats()
            self._send_json(s["projects"] if s and "projects" in s else [])
        elif self.path == "/stats/daily":
            s = query_db_stats()
            self._send_json(s["daily"] if s and "daily" in s else [])
        else:
            self.send_error(404)

    def _serve_file(self, filename):
        script_dir = os.path.dirname(os.path.abspath(__file__))
        fpath = os.path.join(script_dir, filename)
        if os.path.exists(fpath):
            with open(fpath, "rb") as f:
                body = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self._send_json({"error": f"{filename} not found"}, 404)

    def _send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        if args[0] != "200":
            super().log_message(fmt, *args)


def main():
    # Windows GBK 兼容
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(description="Trae CN 完整状态监控")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT, help="监听端口")
    ap.add_argument("--key", type=str, default=None, help="SQLCipher 密钥 hex（覆盖 key.json）")
    args = ap.parse_args()

    if args.key:
        global SQLCIPHER_KEY
        SQLCIPHER_KEY = bytes.fromhex(args.key)

    rlp = RendererLogParser()
    # 先执行一次 poll 以找到日志文件
    rlp.poll()

    Handler.parser = rlp
    server = HTTPServer(("0.0.0.0", args.port), Handler)

    print(f"\n{'='*52}")
    print(f"  Trae CN 完整状态监控")
    print(f"{'='*52}")
    print(f"  日志: {rlp._renderer_log}")
    print(f"  实时: http://localhost:{args.port}/status")
    print(f"  统计: http://localhost:{args.port}/stats")
    print(f"  模型: http://localhost:{args.port}/stats/models")
    print(f"  项目: http://localhost:{args.port}/stats/projects")
    print(f"  日报: http://localhost:{args.port}/stats/daily")
    print(f"  网页: http://localhost:{args.port}/dashboard")
    print(f"{'='*52}")
    print(f"  正在监听 renderer.log 实时事件 + DB 统计...")
    print(f"  按 Ctrl+C 停止\n")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")


if __name__ == "__main__":
    main()
