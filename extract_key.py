#!/usr/bin/env python3
"""
Trae CN 数据库密钥提取工具

自动从 Trae 进程内存中提取 SQLCipher 加密密钥，
保存到 key.json 供 trae-monitor.py 使用。

用法：
  python extract_key.py              # 提取密钥
  python extract_key.py --force      # 强制重新扫描内存

依赖：
  pip install pycryptodome
"""

import hashlib
import hmac as hmac_mod
import json
import os
import struct
import sys
import time
from pathlib import Path

# ==================== 配置 ====================
APPDATA = os.environ.get("APPDATA", "C:/Users/Public")
DB_PATH = Path(APPDATA) / "Trae CN" / "ModularData" / "ai-agent" / "database.db"
KEY_FILE = Path(__file__).parent / "key.json"
PAGE_SZ = 4096
SALT_SZ = 16
HMAC_SZ = 64
RESERVE_SZ = 80
KEY_SZ = 32

# 已知密钥（Trae CN 当前版本）
KNOWN_KEYS = [
    bytes.fromhex("3605f6691095a993f03d5009c918352ef5be31ae31e8f000212b81ff058da773"),
]


def verify_key(enc_key: bytes, db_path: Path) -> bool:
    """HMAC-SHA512 验证密钥是否正确"""
    try:
        with open(db_path, "rb") as f:
            page1 = f.read(PAGE_SZ)
        salt = page1[:SALT_SZ]
        mac_salt = bytes(b ^ 0x3A for b in salt)
        mac_key = hashlib.pbkdf2_hmac("sha512", enc_key, mac_salt, 2, dklen=KEY_SZ)
        hmac_data = page1[SALT_SZ : PAGE_SZ - RESERVE_SZ + 16]
        stored_hmac = page1[PAGE_SZ - HMAC_SZ : PAGE_SZ]
        hm = hmac_mod.new(mac_key, hmac_data, hashlib.sha512)
        hm.update(struct.pack("<I", 1))
        return hm.digest() == stored_hmac
    except Exception:
        return False


def scan_memory_for_key(db_path: Path) -> bytes | None:
    """
    从 Trae 进程内存扫描 SQLCipher 密钥（Windows 仅限）
    参考：trae-db-decrypt 的 scan_memory.py
    """
    if sys.platform != "win32":
        print("[!] 内存扫描仅支持 Windows")
        return None

    import ctypes
    import ctypes.wintypes as wt
    import re
    import subprocess

    kernel32 = ctypes.windll.kernel32
    MEM_COMMIT = 0x1000
    READABLE = {0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80}

    class MBI(ctypes.Structure):
        _fields_ = [
            ("BaseAddress", ctypes.c_uint64),
            ("AllocationBase", ctypes.c_uint64),
            ("AllocationProtect", wt.DWORD),
            ("_pad1", wt.DWORD),
            ("RegionSize", ctypes.c_uint64),
            ("State", wt.DWORD),
            ("Protect", wt.DWORD),
            ("Type", wt.DWORD),
            ("_pad2", wt.DWORD),
        ]

    def get_ai_agent_pid():
        """找到加载了 ai_agent.dll 的 Trae 进程"""
        try:
            out = subprocess.check_output(
                'tasklist /FI "IMAGENAME eq Trae CN.exe" /FO CSV /NH',
                shell=True, text=True, errors='replace', timeout=5
            )
        except Exception:
            return None

        pids = []
        for line in out.strip().split('\n'):
            if not line.strip():
                continue
            parts = line.strip('"').split('","')
            if len(parts) >= 5:
                try:
                    pid = int(parts[1])
                    mem = int(parts[4].replace(',', '').replace(' K', '').strip() or '0')
                    pids.append((pid, mem))
                except Exception:
                    pass

        if not pids:
            return None

        pids.sort(key=lambda x: x[1], reverse=True)
        for pid, _ in pids:
            try:
                out = subprocess.check_output(
                    f'tasklist /FI "PID eq {pid}" /M /FO CSV /NH',
                    shell=True, text=True, errors='replace', timeout=5
                )
                if 'ai_agent' in out.lower():
                    print(f"  [+] 找到 ai_agent.dll 进程 PID={pid}")
                    return pid
            except Exception:
                pass
        return None

    def read_mem(h, addr, sz):
        buf = ctypes.create_string_buffer(sz)
        n = ctypes.c_size_t(0)
        if kernel32.ReadProcessMemory(h, ctypes.c_uint64(addr), buf, sz, ctypes.byref(n)):
            return buf.raw[:n.value]
        return None

    def enum_regions(h):
        regs = []
        addr = 0
        mbi = MBI()
        max_addr = 0x7FFFFFFFFFFF
        while addr < max_addr:
            if kernel32.VirtualQueryEx(h, ctypes.c_uint64(addr), ctypes.byref(mbi), ctypes.sizeof(mbi)) == 0:
                break
            if mbi.State == MEM_COMMIT and mbi.Protect in READABLE and 0 < mbi.RegionSize < 500 * 1024 * 1024:
                regs.append((mbi.BaseAddress, mbi.RegionSize))
            nxt = mbi.BaseAddress + mbi.RegionSize
            if nxt <= addr:
                break
            addr = nxt
        return regs

    # 读取 DB 第一页用于验证
    with open(db_path, "rb") as f:
        page1 = f.read(PAGE_SZ)
    salt = page1[:SALT_SZ]
    salt_hex = salt.hex()

    pid = get_ai_agent_pid()
    if not pid:
        print("[!] 未找到 Trae 进程，请确保 Trae CN 正在运行")
        return None

    h = kernel32.OpenProcess(0x0010 | 0x0400, False, pid)
    if not h:
        print("[!] 无法打开进程")
        return None

    try:
        regions = enum_regions(h)
        total_mb = sum(s for _, s in regions) / 1024 / 1024
        print(f"  [+] 扫描 {len(regions)} 个内存区域 ({total_mb:.0f}MB)...")

        patterns = [
            re.compile(rb"x'([0-9a-fA-F]{64,192})'"),
            re.compile(rb"'([0-9a-fA-F]{64})'"),
            re.compile(rb"([0-9a-fA-F]{64})"),
        ]

        scanned = 0
        total_bytes = sum(s for _, s in regions)
        found = []

        for base, size in regions:
            data = read_mem(h, base, size)
            scanned += size
            if not data:
                continue

            for pat in patterns:
                for m in pat.finditer(data):
                    hex_str = m.group(1).decode() if m.lastindex else m.group(0).decode()
                    hex_len = len(hex_str)

                    enc_key_hex = None
                    matched_salt = None

                    if hex_len == 96:
                        enc_key_hex = hex_str[:64]
                        matched_salt = hex_str[64:]
                    elif hex_len == 64:
                        enc_key_hex = hex_str
                        matched_salt = salt_hex
                    elif hex_len > 96 and hex_len % 2 == 0:
                        enc_key_hex = hex_str[:64]
                        matched_salt = hex_str[-32:]
                    else:
                        continue

                    if matched_salt == salt_hex:
                        enc_key = bytes.fromhex(enc_key_hex)
                        if verify_key(enc_key, db_path):
                            print(f"  [✓] 从内存中找到有效密钥！")
                            return enc_key

        print(f"  [!] 内存扫描完成，未找到有效密钥")
        return None

    finally:
        kernel32.CloseHandle(h)


def main():
    force = "--force" in sys.argv

    print("=" * 50)
    print("  Trae CN 数据库密钥提取工具")
    print("=" * 50)

    # 检查数据库
    if not DB_PATH.exists():
        print(f"[!] 数据库不存在: {DB_PATH}")
        print("    请确保 Trae CN 已安装并运行过")
        sys.exit(1)

    db_size = DB_PATH.stat().st_size / 1024 / 1024
    print(f"  DB: {DB_PATH} ({db_size:.0f}MB)")

    # 1. 尝试已知密钥
    if not force:
        for key in KNOWN_KEYS:
            if verify_key(key, DB_PATH):
                print(f"  [✓] 已知密钥有效！")
                with open(KEY_FILE, "w") as f:
                    json.dump({"enc_key": key.hex(), "source": "known", "db_path": str(DB_PATH)}, f, indent=2)
                print(f"  [✓] 密钥已保存到: {KEY_FILE}")
                return

        print("  [i] 已知密钥无效，尝试内存扫描...")
    else:
        print("  [i] 强制模式，直接扫描内存...")

    # 2. 内存扫描
    key = scan_memory_for_key(DB_PATH)
    if key:
        with open(KEY_FILE, "w") as f:
            json.dump({"enc_key": key.hex(), "source": "memory_scan", "db_path": str(DB_PATH)}, f, indent=2)
        print(f"  [✓] 密钥已保存到: {KEY_FILE}")
        return

    print("[!] 无法获取密钥")
    print("   请尝试从 trae-db-decrypt 项目获取密钥后手动写入 key.json")
    print("   格式: {\"enc_key\": \"64位hex密钥\"}")
    sys.exit(1)


if __name__ == "__main__":
    main()
