#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
局域网多3D打印机管理系统（Bambu Thermo）
---------------------------------------------
通过局域网 MQTT（8883 / TLS）读取拓竹打印机上报的完整状态，支持同时管理多台打印机：
  * /         总览：打印机状态、温度曲线（叠加打印时段）、打印任务、运行统计、告警
  * /thermo   温度计：只关注温度（实时大字 + 历史折线 + 统计 + 室温模式）
  * /control  控制台：暂停/继续/停止、速度档位、机箱灯、打印机选项、温度、风扇、回零与移动轴
  * /files    存储卡：仅局域网模式下经 FTPS（990）只读浏览 / 下载 microSD 卡里的文件
  * /login    登录页：默认首次登录无需密码；登录后到 /account 设置 / 修改访问密码、退出登录
所有页面与接口都需要登录（登录态为 HMAC 签名 Cookie，密码以 PBKDF2 哈希存在 config.json）。
多台打印机在网页上直接添加 / 重命名 / 删除（自动写入 config.json，无需手动改配置），
添加弹窗还能扫描局域网里的拓竹打印机；启动时没有打印机也能正常运行。
采集内容：喷头 / 热床 / 腔体温度与目标、打印状态、进度、层数、剩余时间、阶段、
          风扇转速、速度档位、喷头灯、喷嘴直径、Wi-Fi 信号、错误码 / HMS、AMS 温湿度。
所有数据存本机 SQLite（data/temperatures.db），默认每 30 秒一条。
默认只读：只发送 pushall / get_version 两条查询；只有到「控制」页手动开启控制后，
才会向打印机下发控制指令（需打印机处于「仅局域网模式」）。

运行：
  python app.py --demo     # 不接打印机，用两台模拟打印机预览页面
  python app.py            # 读取同目录 config.json 连接已添加的打印机
  python app.py --check    # 只读连接诊断（默认第一台，可用 --printer 指定）
"""

from __future__ import annotations

import argparse
import contextlib
import copy
import csv
import ftplib
import hashlib
import hmac
import http.client
import io
import json
import math
import os
import random
import re
import secrets
import select
import shutil
import signal
import smtplib
import socket
import sqlite3
import ssl
import sys
import threading
import time
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from email.message import EmailMessage
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
CONFIG_PATH = BASE_DIR / "config.json"

DEFAULT_ALERT_CONFIG = {
    "enabled": True,
    "nozzle_max": 285.0,       # 喷头温度超过该值告警（℃）
    "idle_nozzle_max": 70.0,   # 待机（未加热、未降温）时喷头超过该值视为异常升温（℃）
    "idle_confirm": 3,         # 连续多少次状态上报确认后触发
    "heater_drop": 50.0,       # 打印中喷头温度比目标低超过该值（℃）
    "heater_confirm": 3,
    "hms": True,               # 打印机 HMS / print_error 报错提醒
    "link_lost_seconds": 90,   # 打印机断连超过该秒数告警
    "stale_seconds": 0,        # 已连接但无数据超过该秒数告警；0 = 自动
    "webhook_url": "",         # 企业微信 / 钉钉 / 飞书 / 通用 Webhook，留空则不发
    "webhook_type": "auto",    # auto | wecom | dingtalk | feishu | generic
    "notify_recovery": True,   # 恢复时也推送一条
    "smtp": {"host": "", "port": 465, "ssl": True, "user": "", "password": "", "to": ""},
}

DEFAULT_THERMO_CONFIG = {
    "room_ceiling": 45.0,   # 室温模式：超过该温度（℃）视为非室温（打印高温 / 异常高温）
    "jump_up": 5.0,         # 室温模式下相邻采样上升超过该值（℃）视为异常升温
}

DEFAULT_CONTROL_CONFIG = {
    "enabled": False,       # 控制总开关：默认关闭；到网页「控制」页手动开启后才允许下发指令
    "max_nozzle": 300.0,    # 手动设定喷嘴目标温度的上限（℃）
    "max_bed": 100.0,       # 手动设定热床目标温度的上限（℃）
}

DEFAULT_AUTH_CONFIG = {
    "password": "",   # PBKDF2 哈希：pbkdf2_sha256$迭代次数$salt$hash；空字符串 = 尚未设置密码（首次登录免密）
    "secret": "",     # 登录 Cookie 的 HMAC 签名密钥（十六进制）；首次启动自动生成
    "updated": 0,     # 密码最近修改时间（Unix 秒），0 = 从未设置
}

# 登录 / 会话参数
AUTH_COOKIE = "bambu_auth"          # 登录 Cookie 名
AUTH_TTL_DAYS = 7                   # 登录状态保留天数
AUTH_TTL = AUTH_TTL_DAYS * 86400
AUTH_PBKDF2_ITER = 150000           # PBKDF2-SHA256 迭代次数（兼顾安全与 OpenWrt 路由器登录耗时）
AUTH_PBKDF2_MIN_ITER = 50000        # 读取哈希时允许的最小迭代次数（防配置被改成弱哈希）
AUTH_MIN_PASSWORD = 6               # 密码最少字符数
AUTH_MAX_PASSWORD = 128             # 密码最多字符数
AUTH_MAX_FAILS = 5                  # 同一来源在窗口内允许的失败次数
AUTH_FAIL_WINDOW = 300              # 失败次数统计窗口（秒）
AUTH_LOCK_SECONDS = 60              # 达到失败上限后锁定的秒数

DEFAULT_CONFIG = {
    "printers": [],          # [{id, name, ip, serial, access_code, model, poll_interval}]
    "poll_interval": 15,
    "store_interval": 30,
    "retention_days": 0,     # 历史数据保留天数：0 = 永久保留；OpenWrt 等闪存较小的设备可设为 30
    "port": 8080,
    "host": "0.0.0.0",
    "alerts": DEFAULT_ALERT_CONFIG,
    "thermo": DEFAULT_THERMO_CONFIG,
    "control": DEFAULT_CONTROL_CONFIG,
    "auth": DEFAULT_AUTH_CONFIG,
}

# ----------------------------------------------------------------------------
# 型号识别：固件 get_version 的 project_name（如 A1 = N2S）→ 可读型号名
# 未列出的型号原样显示代码；只有拿不到 project_name 时才用序列号前缀兜底
# ----------------------------------------------------------------------------
MACHINE_NAMES = {
    "N1": "A1 mini",
    "N2": "A1", "N2S": "A1",
    "C11": "P1P",
    "C12": "P1S",
    "C13": "X1E",
    "N7": "P2S",
    "BL-P001": "X1 Carbon", "BL-P002": "X1",
    "O1D": "H2D", "O1E": "H2D Pro", "O1S": "H2S", "O1C2": "H2C",
    "N6": "X2D",
}
SERIAL_PREFIX_MODEL = {"039": "A1", "030": "A1 mini"}

# 打印机 report 字段 -> 内部字段
FIELD_MAP = {
    "nozzle_temper": "nozzle",
    "nozzle_target_temper": "nozzle_target",
    "bed_temper": "bed",
    "bed_target_temper": "bed_target",
    "chamber_temper": "chamber",
    "layer_num": "layer_num",
    "total_layer_num": "total_layer",
    "mc_remaining_time": "remaining_min",
    "stg_cur": "stg_cur",
    "cooling_fan_speed": "cooling_fan",
    "heatbreak_fan_speed": "heatbreak_fan",
    "spd_lvl": "spd_lvl",
    "nozzle_diameter": "nozzle_diameter",
    "print_error": "print_error",
}
INT_FIELDS = {"layer_num", "total_layer", "remaining_min", "stg_cur", "spd_lvl", "print_error"}

# 内部字段 -> 演示模式回放的 report 字段
DEMO_PAYLOAD_KEYS = {
    "nozzle": "nozzle_temper",
    "nozzle_target": "nozzle_target_temper",
    "bed": "bed_temper",
    "bed_target": "bed_target_temper",
    "layer_num": "layer_num",
    "total_layer": "total_layer_num",
    "remaining_min": "mc_remaining_time",
    "stg_cur": "stg_cur",
    "cooling_fan": "cooling_fan_speed",
    "heatbreak_fan": "heatbreak_fan_speed",
    "spd_lvl": "spd_lvl",
    "wifi_signal": "wifi_signal",
}

# 采样字段（表结构新增字段会自动迁移；多打印机共用一张表，按 printer_id 隔离）
READING_FIELDS = [
    ("nozzle", "REAL"), ("nozzle_target", "REAL"), ("bed", "REAL"), ("bed_target", "REAL"), ("chamber", "REAL"),
    ("gcode_state", "TEXT"), ("mc_percent", "INTEGER"), ("subtask_name", "TEXT"),
    ("layer_num", "INTEGER"), ("total_layer", "INTEGER"), ("remaining_min", "INTEGER"),
    ("stg_cur", "INTEGER"), ("cooling_fan", "REAL"), ("heatbreak_fan", "REAL"),
    ("spd_lvl", "INTEGER"), ("nozzle_diameter", "REAL"), ("print_error", "INTEGER"),
    ("wifi_signal", "INTEGER"), ("ams_temp", "REAL"), ("ams_humidity", "REAL"),
]
READING_KEYS = [c for c, _ in READING_FIELDS]

GCODE_STATE_ZH = {
    "IDLE": "待机",
    "PREPARE": "准备中",
    "RUNNING": "打印中",
    "PAUSE": "已暂停",
    "FINISH": "已完成",
    "FAILED": "失败",
    "SLICING": "切片中",
    "UNKNOWN": "未知",
}
ACTIVE_STATES = ("RUNNING", "PREPARE", "PAUSE", "SLICING")
IDLE_STATES = ("IDLE", "FINISH", "FAILED")      # 空闲（没有在打印）：可手动设温、调风扇、回零、移动轴

# 控制功能（默认关闭，在网页「控制」页开启）----------------------------------------
CONTROL_OPTION_KEYS = ("sound_enable", "auto_recovery", "filament_tangle_detect", "air_print_detect", "nozzle_blob_detect")
CONTROL_OPTION_ZH = {
    "sound_enable": "提示音", "auto_recovery": "丢步自动恢复", "filament_tangle_detect": "缠料检测",
    "air_print_detect": "空气打印检测", "nozzle_blob_detect": "喷嘴异物检测",
}
CONTROL_SPEED_ZH = {1: "静音", 2: "标准", 3: "运动", 4: "狂暴"}
CONTROL_FAN_PINS = {"part": ("P1", "模型冷却风扇"), "aux": ("P2", "辅助风扇"), "chamber": ("P3", "腔体风扇")}
CONTROL_ACTION_ZH = {
    "pause": "暂停打印", "resume": "继续打印", "stop": "停止打印", "speed": "切换速度档位",
    "light": "开关机箱灯", "option": "修改打印选项", "temp": "设定温度", "fan": "调节风扇",
    "home": "回零", "move": "移动轴",
}
OPS_MAX_PER_PRINTER = 2000          # 每台打印机在 SQLite 中保留的操作日志条数上限
OPS_JOG_MERGE_GAP = 20              # 连续点动（按住移动）合并为一条日志的时间窗口（秒）
EXTRUDE_MIN_TEMP = 170.0          # 挤出/回抽要求的最低喷头温度（℃），低于此温度禁止挤出以免损坏喷头


def control_action_label(action: str, data: dict | None = None) -> str:
    """把控制动作代码转成写进操作日志的中文摘要（失败时使用；成功时用后端生成的详细描述）。"""
    if action == "move":
        ax = str((data or {}).get("axis") or "").strip().lower()
        if ax == "e":
            return "挤出 / 回抽"
        if ax in ("x", "y", "z"):
            return f"{ax.upper()} 轴移动"
    return CONTROL_ACTION_ZH.get(action, action or "控制指令")


def jog_summary(axis: str, moved: float, steps: int, clamped: bool) -> str:
    """按住连续移动的合并摘要：按轴与方向累计实际移动距离与步数。"""
    d = "正转" if moved > 0 else "反转"
    s = f"{axis.upper()} 轴{d}，按住移动 {abs(moved):g} mm（{steps} 步）"
    if clamped:
        s += "，到软限位自动截断"
    return s


class ControlError(Exception):
    """控制指令被拒绝或无法执行；message 直接展示给用户，http 为建议的 HTTP 状态码。"""

    def __init__(self, code: str, message: str, http: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http = http


def control_fans(model_code: str = "", serial: str = "") -> list[str]:
    """该机型支持手动调速的风扇：part 模型冷却（M106 P1）、aux 辅助（P2）、chamber 腔体（P3）。"""
    return ["part"] if model_name(model_code, serial) in ("A1", "A1 mini") else ["part", "aux", "chamber"]


# 各机型成型尺寸（X 宽 × Y 深 × Z 高，mm）；未列出的机型按 256³ 保守处理
AXIS_VOLUME = {
    "A1 mini": (180.0, 180.0, 180.0),
    "A1": (256.0, 256.0, 256.0),
    "P1P": (256.0, 256.0, 250.0), "P1S": (256.0, 256.0, 250.0), "P2S": (256.0, 256.0, 256.0),
    "X1": (256.0, 256.0, 250.0), "X1 Carbon": (256.0, 256.0, 250.0), "X1E": (256.0, 256.0, 250.0),
    "H2D": (350.0, 320.0, 325.0), "H2D Pro": (350.0, 320.0, 325.0),
}
AXIS_PARK_Z = 20.0        # 回零后停靠高度（热床上方 20 mm），让 X / Y 有足够净空
AXIS_EDGE_MARGIN = 4.0    # X / Y 距成型边界的内缩量（mm）
AXIS_Z_TOP_MARGIN = 8.0   # Z 顶部内缩量（mm）
AXIS_Z_MIN = 2.0          # 喷嘴距热床的最小高度（mm），防止压到热床


def axis_limits(model_code: str = "", serial: str = "") -> dict:
    """移动轴的软限位（机器绝对坐标，mm；Z 为喷嘴距热床高度）与回零后的停靠点。

    依据：拓竹 G-code 坐标系原点在成型区域左前角，X+ 向右、Y+ 向后、Z+ 向上，
    回零（G28）后 Z=0 为喷嘴接触热床处、Z 最大约为成型高度。
    这里取成型范围各向内缩几毫米作为软限位，任何单步移动在越界前会被截断 / 拒绝，
    避免轴顶到机械限位后电机继续堵转（会发出很大声响并伤电机 / 同步带）。
    """
    vol = AXIS_VOLUME.get(model_name(model_code, serial), (256.0, 256.0, 256.0))
    vx, vy, vz = vol
    return {
        "x": [AXIS_EDGE_MARGIN, round(vx - AXIS_EDGE_MARGIN, 1)],
        "y": [AXIS_EDGE_MARGIN, round(vy - AXIS_EDGE_MARGIN, 1)],
        "z": [AXIS_Z_MIN, round(vz - AXIS_Z_TOP_MARGIN, 1)],
        "park": [round(vx / 2.0, 1), round(vy / 2.0, 1), AXIS_PARK_Z],
    }


MAX_PRINTER_NAME = 24


def log(msg: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def _route_ipv4() -> str:
    """默认路由出口的源地址（UDP connect 不发包）；没有默认路由时返回空串。"""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0] or ""
        finally:
            s.close()
    except OSError:
        return ""


def lan_ip() -> str:
    """尽力获取本机局域网 IP（不发包，不依赖外部命令）。
    PC 上通常是默认路由出口地址；路由器（OpenWrt 等）默认路由走 WAN，
    如果出口是公网地址而本机还有私有网卡地址，则优先返回私有网卡（如 br-lan）的地址。"""
    route = _route_ipv4()
    ifaces = _iface_ipv4()
    route_name = next((name for name, ip in ifaces if ip == route), "")
    cands = [(n, ip) for n, ip in ifaces
             if _is_private_ipv4(ip) and not _is_virtual_iface(n) and not ip.startswith("127.")]
    cands.sort(key=lambda item: (0 if item[0].lower().startswith(("br-lan", "lan")) else 1, item[0]))
    # OpenWrt / 软路由：存在 br-lan / lan* 网桥时，它就是给局域网设备访问用的地址
    # （即使 WAN 口拿到了 192.168.x 这类私有地址也不受影响）
    if cands and cands[0][0].lower().startswith(("br-lan", "lan")):
        return cands[0][1]
    if route and not _is_virtual_iface(route_name):
        # PC / 单网口设备：默认路由出口就是局域网地址（公网直连时也返回它）
        if _is_private_ipv4(route) or not cands:
            return route
    if cands:
        return cands[0][1]
    if route:
        return route
    for name, ip in ifaces:
        if not ip.startswith("127."):
            return ip
    try:
        return socket.gethostbyname(socket.gethostname())
    except OSError:
        return "127.0.0.1"


def _is_private_ipv4(ip: str) -> bool:
    """RFC1918 私有地址（10/8、172.16/12、192.168/16）。"""
    parts = (ip or "").split(".")
    if len(parts) != 4 or not all(p.isdigit() and 0 <= int(p) <= 255 for p in parts):
        return False
    a, b = int(parts[0]), int(parts[1])
    return a == 10 or (a == 172 and 16 <= b <= 31) or (a == 192 and b == 168)


def _is_virtual_iface(name: str) -> bool:
    """容器 / 虚拟网卡 / 隧道 / 回环：不当作局域网出口，也不拿它的 /24 去扫描。"""
    n = (name or "").lower()
    if not n:
        return False
    if n.startswith("br-lan"):        # OpenWrt 的 LAN 网桥不按 br- 虚拟网桥处理
        return False
    return n.startswith((
        "docker", "br-", "veth", "virbr", "vmnet", "vboxnet", "tun", "tap",
        "wg", "tailscale", "zt", "lo",
    ))


def _iface_ipv4() -> list[tuple[str, str]]:
    """本机各网卡的 IPv4 地址 [(网卡名, ip)]（保序去重）。
    Linux 下用 SIOCGIFADDR ioctl 直接查询，不依赖 ip / ifconfig 命令（OpenWrt / 精简系统也可用）；
    其他系统或查询失败时退回 socket.getaddrinfo(hostname)。"""
    out: list[tuple[str, str]] = []
    if sys.platform.startswith("linux"):
        try:
            import fcntl
            import struct
            names = [n for _, n in socket.if_nameindex()]
        except (ImportError, OSError, AttributeError):
            names = []
        for name in names:
            s = None
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                req = struct.pack("256s", name.encode("utf-8", "replace")[:15])
                raw = fcntl.ioctl(s.fileno(), 0x8915, req)   # SIOCGIFADDR
                ip = socket.inet_ntoa(raw[20:24])
                if ip and ip != "0.0.0.0":
                    out.append((name, ip))
            except OSError:
                continue
            finally:
                if s is not None:
                    try:
                        s.close()
                    except OSError:
                        pass
    if not out:
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                ip = info[4][0]
                if ip and ip != "0.0.0.0":
                    out.append(("", ip))
        except OSError:
            pass
    seen: set[str] = set()
    uniq: list[tuple[str, str]] = []
    for name, ip in out:
        if ip not in seen:
            seen.add(ip)
            uniq.append((name, ip))
    return uniq


def _scan_subnets(extra_ips=()) -> list[str]:
    """局域网扫描要覆盖的 /24 网段：
    已配置打印机所在网段、lan_ip() 所在网段，以及 Linux / OpenWrt 多网卡主机上
    其他私有网卡的网段（虚拟网卡 / 隧道 / 回环不扫）；最多 6 个，去重保序。"""
    candidates = [*extra_ips, lan_ip()]
    for name, ip in _iface_ipv4():
        if _is_private_ipv4(ip) and not _is_virtual_iface(name):
            candidates.append(ip)
    subnets: list[str] = []
    for x in candidates:
        if not _valid_ipv4(x) or x.startswith("127.") or x.startswith("169.254."):
            continue
        net = x.rsplit(".", 1)[0] + ".0/24"
        if net not in subnets:
            subnets.append(net)
    return subnets[:6]


# ----------------------------------------------------------------------------
# 型号与名称
# ----------------------------------------------------------------------------
def model_name(code: str = "", serial: str = "") -> str:
    """把固件型号代码转成可读型号；未知代码原样返回；无代码时按序列号前缀兜底。"""
    c = str(code or "").strip().upper()
    if c:
        return MACHINE_NAMES.get(c, c)
    s = str(serial or "").strip()
    for pref, nm in SERIAL_PREFIX_MODEL.items():
        if s.startswith(pref):
            return nm
    return ""


def printer_title(name: str, model_code: str, serial: str = "") -> str:
    """左上角显示的名称：用户命名优先，否则实时识别到的型号，再否则通用称呼。"""
    n = str(name or "").strip()
    if n:
        return n
    return model_name(model_code, serial) or "拓竹打印机"


def _model_code_from_info(info) -> str:
    """从 get_version 的 info 响应里取 project_name 作为型号代码。"""
    mods = info.get("module") if isinstance(info, dict) else None
    if isinstance(mods, list):
        for mo in mods:
            if isinstance(mo, dict):
                pn = str(mo.get("project_name") or "").strip()
                if pn and re.fullmatch(r"[A-Za-z0-9\-]{2,16}", pn):
                    return pn
    return ""


def _model_code_from_report(p) -> str:
    """部分固件在 print 上报里直接带 machine 字段（如 N2S / C12）。"""
    m = p.get("machine") if isinstance(p, dict) else None
    if isinstance(m, str):
        m = m.strip()
        if m and re.fullmatch(r"[A-Za-z0-9\-]{2,16}", m):
            return m
    return ""


def _to_num(v):
    """把 int/float/数字字符串 转成 float，否则 None。"""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.strip())
        except ValueError:
            return None
    return None


def _norm_hms(v) -> list[str]:
    """把 HMS 列表归一成字符串列表（兼容 dict / str / 纯数字形式）。"""
    if not isinstance(v, list):
        return []
    out = []
    for it in v:
        if isinstance(it, dict):
            parts = []
            for key in ("code", "attr", "ecode", "id"):
                if key in it:
                    val = it.get(key)
                    if isinstance(val, int):
                        parts.append(f"{key}:{val}")
                    else:
                        parts.append(str(val))
            if not parts:
                parts = [f"{k}:{val}" for k, val in it.items()]
            out.append(" ".join(parts))
        else:
            s = str(it).strip()
            if s:
                out.append(s)
    return out[:8]


def _rgba_to_hex(s) -> str:
    s = str(s or "").strip()
    if len(s) >= 6 and re.fullmatch(r"[0-9A-Fa-f]{6,8}", s):
        return "#" + s[:6].upper()
    return ""


def _extract_ams(v) -> dict | None:
    """从 report 的 ams 对象提取温湿度与槽位（兼容 AMS lite）。"""
    if not isinstance(v, dict):
        return None
    units = []
    for u in v.get("ams") or []:
        if not isinstance(u, dict):
            continue
        slots = []
        for t in u.get("tray") or []:
            if not isinstance(t, dict):
                continue
            slots.append({
                "id": t.get("id"),
                "type": (t.get("tray_type") or "").strip(),
                "color": _rgba_to_hex(t.get("tray_color")),
                "remain": t.get("remain"),
            })
        units.append({
            "id": u.get("id"),
            "temp": _to_num(u.get("temp")),
            "humidity": _to_num(u.get("humidity")),
            "slots": slots,
        })
    if not units:
        return None
    first = units[0]
    return {
        "temp": first.get("temp"),
        "humidity": first.get("humidity"),
        "units": units,
    }


# ----------------------------------------------------------------------------
# 存储（多打印机：readings / alerts 均带 printer_id）
# ----------------------------------------------------------------------------
class Store:
    """SQLite 采样存储。所有访问都在锁内串行，供 MQTT / HTTP 多线程共享。"""

    def __init__(self, db_path: Path, min_gap: int = 30, legacy_pid: str = ""):
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path = db_path
        self.min_gap = max(1, int(min_gap))
        self.lock = threading.Lock()
        self.conn = sqlite3.connect(str(db_path), check_same_thread=False)
        try:
            self.wal = str(self.conn.execute("PRAGMA journal_mode=WAL").fetchone()[0]).lower() == "wal"
        except sqlite3.Error:
            self.wal = False
        self.conn.execute("PRAGMA synchronous=NORMAL")
        cols_def = ", ".join(
            ["printer_id TEXT NOT NULL", "ts INTEGER NOT NULL"]
            + [f"{c} {t}" for c, t in READING_FIELDS]
        )

        have = bool(self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='readings'").fetchone())
        info = self.conn.execute("PRAGMA table_info(readings)").fetchall() if have else []
        cols = {r[1]: r for r in info}
        composite = bool(
            have and "printer_id" in cols and "ts" in cols
            and int(cols["ts"][5]) >= 1 and int(cols["printer_id"][5]) >= 1
        )
        missing = [c for c, _ in READING_FIELDS if c not in cols] if have else []
        need_rebuild = have and not composite

        if need_rebuild or missing:
            self._backup_db(db_path, "旧版数据库")

        if not have:
            self.conn.execute(f"CREATE TABLE readings ({cols_def}, PRIMARY KEY (printer_id, ts))")
        elif need_rebuild:
            self._rebuild_readings(cols_def, cols, legacy_pid)
        else:
            for col, typ in READING_FIELDS:
                if col not in cols:
                    safe_type = "TEXT" if typ == "TEXT" else ("INTEGER" if typ.startswith("INTEGER") else "REAL")
                    self.conn.execute(f"ALTER TABLE readings ADD COLUMN {col} {safe_type}")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_readings_pid_ts ON readings(printer_id, ts)")

        # 告警表（旧库补 printer_id 列；旧数据归属到由旧配置迁移出的那台打印机）
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS alerts (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                printer_id  TEXT NOT NULL DEFAULT '',
                ts          INTEGER NOT NULL,
                kind        TEXT NOT NULL,
                severity    TEXT NOT NULL,
                message     TEXT NOT NULL,
                value       REAL,
                resolved_ts INTEGER
            )
            """
        )
        acols = {r[1] for r in self.conn.execute("PRAGMA table_info(alerts)")}
        if "printer_id" not in acols:
            self.conn.execute("ALTER TABLE alerts ADD COLUMN printer_id TEXT NOT NULL DEFAULT ''")
        if legacy_pid:
            self.conn.execute("UPDATE alerts SET printer_id = ? WHERE printer_id = ''", (legacy_pid,))
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_alerts_ts ON alerts(ts)")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_alerts_pid_active ON alerts(printer_id, kind, resolved_ts)")

        # 操作日志（每台打印机独立）：控制指令、安全开关、打印机增删改等
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS operations (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                printer_id  TEXT NOT NULL,
                ts          INTEGER NOT NULL,
                category    TEXT NOT NULL DEFAULT 'control',
                action      TEXT NOT NULL DEFAULT '',
                summary     TEXT NOT NULL,
                ok          INTEGER NOT NULL DEFAULT 1,
                detail      TEXT NOT NULL DEFAULT '',
                code        TEXT NOT NULL DEFAULT '',
                count       INTEGER NOT NULL DEFAULT 1,
                agg_key     TEXT NOT NULL DEFAULT '',
                agg_mm      REAL NOT NULL DEFAULT 0,
                steps       INTEGER NOT NULL DEFAULT 1,
                clamped     INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_operations_pid_id ON operations(printer_id, id DESC)")
        self.conn.commit()

        self.last_ts: dict[str, int] = {}
        for pid, mx in self.conn.execute("SELECT printer_id, MAX(ts) FROM readings GROUP BY printer_id"):
            self.last_ts[str(pid)] = int(mx or 0)

    def _backup_db(self, db_path: Path, reason: str) -> None:
        try:
            bak = db_path.with_name(f"{db_path.stem}.bak-{datetime.now().strftime('%Y%m%d-%H%M%S')}{db_path.suffix}")
            bconn = sqlite3.connect(str(bak))
            self.conn.backup(bconn)
            bconn.close()
            log(f"检测到{reason}，已备份到 {bak.name}，再迁移表结构。")
        except Exception as exc:  # noqa: BLE001
            log(f"{reason}备份失败（继续迁移）：{exc}")

    def _rebuild_readings(self, cols_def: str, cols: dict, legacy_pid: str) -> None:
        """把单机旧表（ts 单列主键）重建为 (printer_id, ts) 联合主键，旧数据归到 legacy_pid。"""
        sel_cols = [c for c, _ in READING_FIELDS if c in cols]
        col_list = ", ".join(sel_cols)
        with self.conn:
            self.conn.execute("ALTER TABLE readings RENAME TO readings_legacy_tmp")
            self.conn.execute(f"CREATE TABLE readings ({cols_def}, PRIMARY KEY (printer_id, ts))")
            tail = (", " + col_list) if col_list else ""
            self.conn.execute(
                f"INSERT OR IGNORE INTO readings (printer_id, ts{tail})"
                f" SELECT ?, ts{tail} FROM readings_legacy_tmp",
                (legacy_pid,),
            )
            self.conn.execute("DROP TABLE readings_legacy_tmp")
        log(f"已迁移旧版采样表为多打印机结构（旧数据归属 printer_id={legacy_pid or '（待认领）'}）。")

    # -- 孤儿数据（旧库里尚未归属打印机的数据）--------------------------------
    def has_orphans(self) -> bool:
        with self.lock:
            return bool(
                self.conn.execute("SELECT 1 FROM readings WHERE printer_id = '' LIMIT 1").fetchone()
                or self.conn.execute("SELECT 1 FROM alerts WHERE printer_id = '' LIMIT 1").fetchone()
            )

    def adopt_orphans(self, pid: str) -> None:
        """把旧库中未归属的历史数据交给第一台添加的打印机。"""
        if not pid:
            return
        with self.lock:
            self.conn.execute("UPDATE readings SET printer_id = ? WHERE printer_id = ''", (pid,))
            self.conn.execute("UPDATE alerts SET printer_id = ? WHERE printer_id = ''", (pid,))
            row = self.conn.execute("SELECT MAX(ts) FROM readings WHERE printer_id = ?", (pid,)).fetchone()
            self.last_ts[pid] = int(row[0] or 0) if row else 0
            self.conn.commit()

    def purge_printer(self, pid: str) -> None:
        """彻底删除某台打印机的历史采样、告警与操作日志。"""
        with self.lock:
            self.conn.execute("DELETE FROM readings WHERE printer_id = ?", (pid,))
            self.conn.execute("DELETE FROM alerts WHERE printer_id = ?", (pid,))
            self.conn.execute("DELETE FROM operations WHERE printer_id = ?", (pid,))
            self.conn.commit()
            self.last_ts.pop(pid, None)

    def prune_before(self, cutoff_ts: int) -> dict:
        """清理早于 cutoff_ts 的历史数据（保留期 retention_days > 0 时由后台定期调用）。
        采样与操作日志按时间清理；告警只清理已恢复的，正在告警的保留。"""
        with self.lock:
            n_read = self.conn.execute("DELETE FROM readings WHERE ts < ?", (cutoff_ts,)).rowcount
            n_alert = self.conn.execute(
                "DELETE FROM alerts WHERE ts < ? AND resolved_ts IS NOT NULL", (cutoff_ts,)).rowcount
            n_op = self.conn.execute("DELETE FROM operations WHERE ts < ?", (cutoff_ts,)).rowcount
            self.conn.commit()
            if self.wal:
                try:
                    self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                except sqlite3.Error:
                    pass
            return {"readings": max(0, n_read or 0), "alerts": max(0, n_alert or 0),
                    "operations": max(0, n_op or 0)}

    def close(self) -> None:
        """正常退出：把 WAL 合并回主库（避免 -wal 长期残留占空间）后关闭连接。"""
        with self.lock:
            if getattr(self, "wal", False):
                try:
                    self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                except sqlite3.Error:
                    pass
            try:
                self.conn.close()
            except sqlite3.Error:
                pass

    # -- 写入 ---------------------------------------------------------------
    def add(self, pid: str, ts: int, v: dict) -> bool:
        """按 store_interval 限流写入一条采样。"""
        with self.lock:
            if ts - self.last_ts.get(pid, 0) < self.min_gap:
                return False
            cols = ["printer_id", "ts"] + READING_KEYS
            sql = f"INSERT OR REPLACE INTO readings ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})"
            self.conn.execute(sql, [pid, ts] + [v.get(k) for k in READING_KEYS])
            self.conn.commit()
            self.last_ts[pid] = ts
            return True

    def insert_many(self, pid: str, rows: list[dict]) -> None:
        if not rows:
            return
        cols = ["printer_id", "ts"] + READING_KEYS
        sql = f"INSERT OR REPLACE INTO readings ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})"
        with self.lock:
            self.conn.executemany(sql, [[pid, r.get("ts")] + [r.get(k) for k in READING_KEYS] for r in rows])
            self.conn.commit()
            row = self.conn.execute("SELECT MAX(ts) FROM readings WHERE printer_id = ?", (pid,)).fetchone()
            self.last_ts[pid] = max(self.last_ts.get(pid, 0), int(row[0] or 0) if row else 0)

    # -- 基础查询 -----------------------------------------------------------
    def count(self, pid: str) -> int:
        with self.lock:
            return int(self.conn.execute(
                "SELECT COUNT(*) FROM readings WHERE printer_id = ?", (pid,)).fetchone()[0])

    def range_info(self, pid: str):
        with self.lock:
            return self.conn.execute(
                "SELECT MIN(ts), MAX(ts) FROM readings WHERE printer_id = ?", (pid,)).fetchone()

    def history(self, pid: str, since: int, max_points: int, now: int) -> dict:
        """返回按时间分桶平均后的折线数据，点格式 [ts_ms, nozzle, bed, chamber]。"""
        with self.lock:
            first = self.conn.execute(
                "SELECT MIN(ts) FROM readings WHERE printer_id = ?", (pid,)).fetchone()[0]
            span = max(60, now - since)
            bucket = max(1, int(math.ceil(span / max(1, max_points))))
            rows = self.conn.execute(
                "SELECT (ts / ?) * ? AS t, AVG(nozzle), AVG(bed), AVG(chamber)"
                " FROM readings WHERE printer_id = ? AND ts >= ? AND ts <= ?"
                " GROUP BY t ORDER BY t",
                (bucket, bucket, pid, since, now),
            ).fetchall()
        points = []
        for t, nozzle, bed, chamber in rows:
            points.append([
                int(t) * 1000,
                None if nozzle is None else round(nozzle, 2),
                None if bed is None else round(bed, 2),
                None if chamber is None else round(chamber, 2),
            ])
        return {
            "from": max(since, int(first)) if first else since,
            "to": now,
            "bucket": bucket,
            "points": points,
        }

    def stats(self, pid: str, since: int, now: int) -> dict:
        with self.lock:
            row = self.conn.execute(
                """
                SELECT MIN(nozzle), MAX(nozzle), AVG(nozzle), COUNT(nozzle),
                       MIN(bed),    MAX(bed),    AVG(bed),    COUNT(bed),
                       COUNT(*),    MIN(ts),     MAX(ts)
                FROM readings WHERE printer_id = ? AND ts >= ? AND ts <= ?
                """,
                (pid, since, now),
            ).fetchone()

        def pack(lo, hi, avg, n):
            if not n:
                return None
            return {"min": round(lo, 2), "max": round(hi, 2), "avg": round(avg, 2), "n": int(n)}

        return {
            "nozzle": pack(row[0], row[1], row[2], row[3]),
            "bed": pack(row[4], row[5], row[6], row[7]),
            "count": int(row[8]),
            "first": row[9],
            "last": row[10],
        }

    # -- 室温模式：滤掉打印 / 降温段，并检测非打印时段的异常升温 ------------------
    def ambient_series(self, pid: str, since: int, now: int, max_points: int,
                       ceiling: float = 45.0, jump: float = 5.0) -> dict:
        """返回室温曲线（points）、非打印时段异常升温段（anomalies）与屏蔽统计。"""
        step = self.min_gap
        with self.lock:
            rows = self.conn.execute(
                "SELECT ts, nozzle, bed, gcode_state FROM readings"
                " WHERE printer_id = ? AND ts >= ? AND ts <= ? ORDER BY ts",
                (pid, since, now),
            ).fetchall()
        tol = max(step * 4, 120)

        # 1) 扫描非打印状态下的高温段，区分「打印后降温尾温」与「异常高温」
        high_runs = []
        cur = None
        last_active_ts = None
        last_calm = None            # 最近一次非打印、低于 ceiling 的（喷头, 热床）温度，视为打印前室温基线
        last_calm_bed = None
        baseline_for_next = None
        for idx, (ts, nz, bed, st) in enumerate(rows):
            st = st or ""
            if st in ACTIVE_STATES:
                if cur is not None:
                    high_runs.append(cur)
                    cur = None
                if last_active_ts is None or ts - last_active_ts > tol:
                    baseline_for_next = (last_calm, last_calm_bed) if last_calm is not None else None
                last_active_ts = ts
                continue
            if nz is not None and nz > ceiling:
                if cur is not None and ts - cur["last"] > tol:
                    high_runs.append(cur)
                    cur = None
                if cur is None:
                    active_before = last_active_ts is not None and ts - last_active_ts <= 300
                    cur = {"start": ts, "last": ts, "first_t": nz, "last_t": nz, "max": nz, "n": 0,
                           "last_idx": idx, "last_bed": bed, "active_before": active_before,
                           "baseline": baseline_for_next if active_before else None}
                cur["last"] = ts
                cur["last_idx"] = idx
                cur["last_t"] = nz
                cur["last_bed"] = bed
                cur["max"] = max(cur["max"], nz)
                cur["n"] += 1
            else:
                if cur is not None:
                    high_runs.append(cur)
                    cur = None
                if nz is not None:
                    last_calm = nz
                    if bed is not None:
                        last_calm_bed = bed
        if cur is not None:
            high_runs.append(cur)

        cooling: list[tuple[int, int]] = []
        anomalies: list[dict] = []
        for r in high_runs:
            decay = r["first_t"] - r["last_t"]
            is_cooling = (r["active_before"] or r["n"] >= 3) and decay >= max(4.0, (r["max"] - 25.0) * 0.12)
            if is_cooling:
                end_ts = r["last"]
                base = r.get("baseline")
                if base:
                    base_n, base_b = base
                    # 降温尾温会一路回落到 45 ℃ 以下：继续屏蔽，直到回到打印前基线附近且不再明显下降
                    k = r["last_idx"] + 1
                    while k < len(rows):
                        ts2, nz2, bed2, st2 = rows[k]
                        if (st2 or "") in ACTIVE_STATES or ts2 - end_ts > tol:
                            break
                        if nz2 is None:
                            break
                        ref = rows[max(r["last_idx"], k - 2)]
                        drop_n = (ref[1] - nz2) if ref[1] is not None else 0.0
                        ref_b = ref[2] if ref[2] is not None else (bed2 or 0.0)
                        cur_b = bed2 if bed2 is not None else ref_b
                        drop_b = ref_b - cur_b
                        elevated = (nz2 > base_n + 0.8) or (base_b is not None and bed2 is not None and bed2 > base_b + 1.2)
                        decaying = (drop_n >= 0.2) or (drop_b >= 0.15)
                        if not (elevated or decaying):
                            break
                        end_ts = ts2
                        k += 1
                cooling.append((r["start"], end_ts))
            else:
                anomalies.append({"start": r["start"], "end": r["last"], "peak": r["max"],
                                  "kind": "high", "samples": r["n"]})

        def in_cooling(ts: int) -> bool:
            for a, b in cooling:
                if a <= ts <= b:
                    return True
            return False

        # 2) 在室温样本序列里检测骤升段（相邻采样上升 >= jump 且维持在高位）
        room = [(ts, nz) for ts, nz, bed, st in rows
                if (not st or st not in ACTIVE_STATES) and nz is not None
                and nz <= ceiling and not in_cooling(ts)]
        i = 0
        while i + 1 < len(room):
            ts0, v0 = room[i]
            ts1, v1 = room[i + 1]
            gap_ok = (ts1 - ts0) <= max(step * 4, 180)
            if gap_ok and (v1 - v0) >= jump:
                thr = v0 + max(2.0, jump * 0.5)
                last_ts, last_val, peak, j = ts1, v1, v1, i + 1
                while j + 1 < len(room):
                    tn, vn = room[j + 1]
                    if tn - last_ts > max(step * 4, 300) or vn < thr:
                        break
                    j += 1
                    last_ts, last_val = tn, vn
                    peak = max(peak, vn)
                if (peak - v0) >= jump and (last_ts > ts1 or last_val >= thr):
                    anomalies.append({"start": ts1, "end": last_ts, "peak": peak,
                                      "kind": "jump", "samples": j - i})
                i = j
            i += 1

        anomalies.sort(key=lambda a: a["start"])
        merged: list[dict] = []
        for a in anomalies:
            if merged and a["start"] <= merged[-1]["end"] + tol:
                m = merged[-1]
                m["end"] = max(m["end"], a["end"])
                m["peak"] = max(m["peak"], a["peak"])
                m["samples"] += a["samples"]
                if a["kind"] == "high":
                    m["kind"] = "high"
            else:
                merged.append(dict(a))

        # 3) 组装室温曲线：去掉打印状态与降温尾温，异常段保留（页面用开关单独屏蔽）
        included = []
        for ts, nz, bed, st in rows:
            if nz is None and bed is None:
                continue
            if (st or "") in ACTIVE_STATES:
                continue
            if in_cooling(ts):
                continue
            included.append((ts, nz, bed))

        span = max(60, now - since)
        bucket = max(1, int(math.ceil(span / max(1, max_points))))
        # 被屏蔽的打印/降温时段会在曲线上留下空档：按空档把采样分组，组间插入空点让折线断开
        gap_break = max(step * 3, 90)
        groups: list[list] = []
        cur_group: list = []
        prev_inc_ts = None
        for rec in included:
            if prev_inc_ts is not None and rec[0] - prev_inc_ts > gap_break:
                if cur_group:
                    groups.append(cur_group)
                    cur_group = []
            cur_group.append(rec)
            prev_inc_ts = rec[0]
        if cur_group:
            groups.append(cur_group)

        points = []
        prev_last_ts = None
        for grp in groups:
            if prev_last_ts is not None:
                mid = int((prev_last_ts + grp[0][0]) / 2)
                points.append([mid * 1000, None, None, None])
            agg: dict[int, list] = {}
            for ts, nz, bed in grp:
                bt = (ts // bucket) * bucket
                cell = agg.get(bt)
                if cell is None:
                    cell = [0.0, 0, 0.0, 0]
                    agg[bt] = cell
                if nz is not None:
                    cell[0] += nz
                    cell[1] += 1
                if bed is not None:
                    cell[2] += bed
                    cell[3] += 1
            for bt in sorted(agg):
                cell = agg[bt]
                points.append([
                    int(bt) * 1000,
                    round(cell[0] / cell[1], 2) if cell[1] else None,
                    round(cell[2] / cell[3], 2) if cell[3] else None,
                    None,
                ])
            prev_last_ts = grp[-1][0]

        return {
            "from": int(rows[0][0]) if rows else since,
            "to": now,
            "bucket": bucket,
            "ambient": True,
            "ceiling": ceiling,
            "points": points,
            "anomalies": [{
                "id": f"{a['kind']}-{int(a['start'])}",
                "start": int(a["start"]) * 1000,
                "end": int(a["end"] + step) * 1000,
                "peak": round(float(a["peak"]), 1),
                "kind": a["kind"],
                "samples": int(a["samples"]),
            } for a in merged],
            "excluded": max(0, len(rows) - len(included)),
            "samples": len(included),
        }

    # -- 打印时段 / 任务（由采样里的 gcode_state 推导，重启/断电也不丢）-------
    def segments(self, pid: str, since: int, now: int) -> list[dict]:
        """返回窗口内的打印时段（用于曲线打底标注）。
        输出 [{start, end, name, reason, ongoing}]，时间毫秒。"""
        step = self.min_gap
        with self.lock:
            rows = self.conn.execute(
                "SELECT ts, gcode_state, subtask_name FROM readings"
                " WHERE printer_id = ? AND ts >= ? AND ts <= ?"
                " AND gcode_state IS NOT NULL AND gcode_state != ''"
                " ORDER BY ts",
                (pid, since, now),
            ).fetchall()
        tol = max(step * 4, 90)
        segs: list[dict] = []
        cur = None

        def flush(end_s, reason, ongoing=False):
            nonlocal cur
            if cur is None:
                return
            end_ms = int(now * 1000) if ongoing else int(max(cur["last"], end_s) * 1000)
            segs.append({
                "start": int(cur["start"]) * 1000,
                "end": max(end_ms, int(cur["last"]) * 1000),
                "name": cur["name"] or "未命名任务",
                "reason": reason,
                "ongoing": ongoing,
            })
            cur = None

        for ts, state, name in rows:
            if state in ACTIVE_STATES:
                if cur is not None and ts - cur["last"] > tol:
                    flush(cur["last"] + step, "UNKNOWN")
                if cur is None:
                    cur = {"start": ts, "last": ts, "name": (name or "").strip()}
                else:
                    cur["last"] = ts
                    if name and name.strip():
                        cur["name"] = name.strip()
            elif cur is not None:
                if state in ("FINISH", "FAILED") and ts - cur["last"] <= max(tol, 300):
                    flush(ts, state)
                else:
                    flush(ts, "IDLE" if state == "IDLE" else "INTERRUPTED")
        if cur is not None:
            if now - cur["last"] <= max(tol, 300):
                flush(now, "RUNNING", ongoing=True)
            else:
                flush(cur["last"] + step, "UNKNOWN")
        return segs

    def jobs(self, pid: str, since: int, now: int, limit: int = 40) -> list[dict]:
        """返回最近打印任务列表（按开始时间倒序）。"""
        step = self.min_gap
        with self.lock:
            rows = self.conn.execute(
                "SELECT ts, gcode_state, subtask_name, nozzle, bed, layer_num, total_layer, mc_percent"
                " FROM readings WHERE printer_id = ? AND ts >= ? AND ts <= ?"
                " AND gcode_state IS NOT NULL AND gcode_state != ''"
                " ORDER BY ts",
                (pid, since, now),
            ).fetchall()
        tol = max(step * 4, 90)
        jobs: list[dict] = []
        cur = None

        def new_job(ts, name):
            return {"start": ts, "last": ts, "name": (name or "").strip(), "max_nozzle": None,
                    "max_bed": None, "layers": None, "total_layers": None, "percent": None}

        def acc(j, row):
            ts, state, name, nozzle, bed, layer, total, pct = row
            j["last"] = ts
            if name and name.strip():
                j["name"] = name.strip()
            if nozzle is not None:
                j["max_nozzle"] = nozzle if j["max_nozzle"] is None else max(j["max_nozzle"], nozzle)
            if bed is not None:
                j["max_bed"] = bed if j["max_bed"] is None else max(j["max_bed"], bed)
            if layer is not None:
                j["layers"] = layer if j["layers"] is None else max(j["layers"], layer)
            if total is not None:
                j["total_layers"] = total if j["total_layers"] is None else max(j["total_layers"], total)
            if pct is not None:
                j["percent"] = pct if j["percent"] is None else max(j["percent"], pct)

        def finish(j, reason, end_s, ongoing=False):
            dur = (now - j["start"]) if ongoing else max(step, j["last"] - j["start"] + step)
            jobs.append({
                "name": j["name"] or "未命名任务",
                "start": int(j["start"]),
                "end": int(now) if ongoing else int(end_s),
                "duration_s": int(max(0, dur)),
                "reason": reason,
                "ongoing": bool(ongoing),
                "max_nozzle": None if j["max_nozzle"] is None else round(j["max_nozzle"], 1),
                "max_bed": None if j["max_bed"] is None else round(j["max_bed"], 1),
                "layers": j["layers"],
                "total_layers": j["total_layers"],
                "percent": j["percent"],
            })

        for row in rows:
            ts, state, name = row[0], row[1], row[2]
            if state in ACTIVE_STATES:
                if cur is not None and ts - cur["last"] > tol:
                    finish(cur, "UNKNOWN", cur["last"] + step)
                    cur = None
                if cur is None:
                    cur = new_job(ts, name)
                acc(cur, row)
            elif cur is not None:
                if state in ("FINISH", "FAILED") and ts - cur["last"] <= max(tol, 300):
                    finish(cur, state, ts)
                else:
                    finish(cur, "IDLE" if state == "IDLE" else "INTERRUPTED", ts)
                cur = None
        if cur is not None:
            if now - cur["last"] <= max(tol, 300):
                finish(cur, "RUNNING", now, ongoing=True)
            else:
                finish(cur, "UNKNOWN", cur["last"] + step)
        jobs.sort(key=lambda j: j["start"], reverse=True)
        return jobs[:limit]

    def daily(self, pid: str, days: int, now: int) -> list[dict]:
        """按天汇总：打印/非打印时长、温度均值与极值。"""
        days = max(1, min(int(days), 366))
        step = self.min_gap
        today = datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0)
        start_day = today - timedelta(days=days - 1)
        since = int(start_day.timestamp())
        with self.lock:
            rows = self.conn.execute(
                "SELECT date(ts,'unixepoch','localtime') AS d, COUNT(*),"
                " SUM(CASE WHEN gcode_state IN ('RUNNING','PREPARE','PAUSE','SLICING') THEN 1 ELSE 0 END),"
                " AVG(nozzle), MIN(nozzle), MAX(nozzle), AVG(bed), MAX(bed)"
                " FROM readings WHERE printer_id = ? AND ts >= ? AND ts <= ? GROUP BY d ORDER BY d",
                (pid, since, now),
            ).fetchall()
        by = {r[0]: r for r in rows}
        out = []
        for i in range(days):
            d = (start_day + timedelta(days=i)).strftime("%Y-%m-%d")
            r = by.get(d)
            if not r or not r[1]:
                out.append({"date": d, "samples": 0, "print_s": 0, "idle_s": 0,
                            "avg_nozzle": None, "min_nozzle": None, "max_nozzle": None,
                            "avg_bed": None, "max_bed": None})
                continue
            n = int(r[1] or 0)
            act = int(r[2] or 0)
            out.append({
                "date": d,
                "samples": n,
                "print_s": act * step,
                "idle_s": max(0, n - act) * step,
                "avg_nozzle": None if r[3] is None else round(r[3], 2),
                "min_nozzle": None if r[4] is None else round(r[4], 2),
                "max_nozzle": None if r[5] is None else round(r[5], 2),
                "avg_bed": None if r[6] is None else round(r[6], 2),
                "max_bed": None if r[7] is None else round(r[7], 2),
            })
        return out

    # -- 告警记录 -----------------------------------------------------------
    def add_alert(self, pid: str, kind: str, severity: str, message: str, value, ts: int) -> int:
        with self.lock:
            cur = self.conn.execute(
                "INSERT INTO alerts (printer_id, ts, kind, severity, message, value) VALUES (?, ?, ?, ?, ?, ?)",
                (pid, int(ts), kind, severity, message, value),
            )
            self.conn.commit()
            return int(cur.lastrowid)

    def resolve_alert(self, alert_id: int, ts: int) -> None:
        with self.lock:
            self.conn.execute("UPDATE alerts SET resolved_ts = ? WHERE id = ? AND resolved_ts IS NULL",
                              (int(ts), int(alert_id)))
            self.conn.commit()

    def active_alerts(self, pid: str) -> list[dict]:
        with self.lock:
            rows = self.conn.execute(
                "SELECT id, ts, kind, severity, message, value, resolved_ts FROM alerts"
                " WHERE printer_id = ? AND resolved_ts IS NULL ORDER BY ts DESC", (pid,)
            ).fetchall()
        return [self._alert_dict(r) for r in rows]

    def recent_alerts(self, pid: str, limit: int = 50) -> list[dict]:
        with self.lock:
            rows = self.conn.execute(
                "SELECT id, ts, kind, severity, message, value, resolved_ts FROM alerts"
                " WHERE printer_id = ? ORDER BY ts DESC LIMIT ?", (pid, int(limit))
            ).fetchall()
        return [self._alert_dict(r) for r in rows]

    @staticmethod
    def _alert_dict(r) -> dict:
        return {"id": int(r[0]), "ts": int(r[1]), "kind": r[2], "severity": r[3],
                "message": r[4], "value": r[5], "resolved_ts": None if r[6] is None else int(r[6])}

    # -- 操作日志 -----------------------------------------------------------
    _OP_COLS = "id, ts, category, action, summary, ok, detail, code, count, steps"

    def _trim_operations_locked(self, pid: str) -> None:
        row = self.conn.execute("SELECT COUNT(*) FROM operations WHERE printer_id = ?", (pid,)).fetchone()
        if row and int(row[0]) > OPS_MAX_PER_PRINTER:
            cut = int(row[0]) - OPS_MAX_PER_PRINTER
            self.conn.execute(
                "DELETE FROM operations WHERE id IN ("
                " SELECT id FROM operations WHERE printer_id = ? ORDER BY id ASC LIMIT ?)",
                (pid, cut),
            )

    def add_operation(self, pid: str, ts: int, category: str, action: str, summary: str,
                      ok: bool = True, detail: str = "", code: str = "",
                      merge_window: int = 0) -> int:
        """写入一条操作日志；merge_window>0 时把时间窗内连续相同的失败尝试合并（count+1）。"""
        ts = int(ts)
        with self.lock:
            last = self.conn.execute(
                f"SELECT {self._OP_COLS} FROM operations WHERE printer_id = ? ORDER BY id DESC LIMIT 1",
                (pid,),
            ).fetchone()
            if ((not ok) and merge_window > 0 and last is not None
                    and 0 <= (ts - int(last[1])) <= merge_window):
                same = (int(last[5]) == 0 and last[2] == category and last[3] == action
                        and last[4] == summary and last[6] == (detail or ""))
                if same:
                    self.conn.execute(
                        "UPDATE operations SET ts = ?, count = count + 1, detail = ? WHERE id = ?",
                        (ts, detail or "", int(last[0])),
                    )
                    self.conn.commit()
                    return int(last[0])
            cur = self.conn.execute(
                "INSERT INTO operations (printer_id, ts, category, action, summary, ok, detail, code)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (pid, ts, category, action, summary, 1 if ok else 0, detail or "", code or ""),
            )
            op_id = int(cur.lastrowid)
            self._trim_operations_locked(pid)
            self.conn.commit()
            return op_id

    def add_jog_operation(self, pid: str, ts: int, axis: str, moved: float, clamped: bool = False) -> int:
        """记录按住点动成功；同一轴同方向、间隔不超过 OPS_JOG_MERGE_GAP 的连续步进合并为一条。"""
        ts = int(ts)
        moved = float(moved)
        if not axis or abs(moved) < 1e-9:
            return 0
        agg_key = f"{axis}:{'+' if moved > 0 else '-'}"
        mm = abs(moved)
        with self.lock:
            last = self.conn.execute(
                f"SELECT {self._OP_COLS}, agg_key, agg_mm, steps, clamped FROM operations"
                " WHERE printer_id = ? ORDER BY id DESC LIMIT 1",
                (pid,),
            ).fetchone()
            if (last is not None and last[3] == "jog" and int(last[5]) == 1
                    and last[10] == agg_key and 0 <= (ts - int(last[1])) <= OPS_JOG_MERGE_GAP and int(last[13]) == 0):
                total = round(float(last[11]) + mm, 2)
                steps = int(last[12]) + 1
                cl = 1 if clamped else 0
                summary = jog_summary(axis, total if moved > 0 else -total, steps, bool(cl))
                self.conn.execute(
                    "UPDATE operations SET ts = ?, summary = ?, agg_mm = ?, steps = ?, clamped = ? WHERE id = ?",
                    (ts, summary, total, steps, cl, int(last[0])),
                )
                self.conn.commit()
                return int(last[0])
            summary = jog_summary(axis, moved, 1, clamped)
            cur = self.conn.execute(
                "INSERT INTO operations"
                " (printer_id, ts, category, action, summary, ok, detail, code, agg_key, agg_mm, steps, clamped)"
                " VALUES (?, ?, 'control', 'jog', ?, 1, '', '', ?, ?, 1, ?)",
                (pid, ts, summary, agg_key, round(mm, 2), 1 if clamped else 0),
            )
            op_id = int(cur.lastrowid)
            self._trim_operations_locked(pid)
            self.conn.commit()
            return op_id

    def recent_operations(self, pid: str, limit: int = 20, before: int | None = None) -> dict:
        """按时间倒序返回某台打印机的操作日志（游标分页，before 为上页最小 id）。"""
        limit = max(1, min(int(limit), 100))
        with self.lock:
            if before is not None:
                rows = self.conn.execute(
                    f"SELECT {self._OP_COLS} FROM operations WHERE printer_id = ? AND id < ?"
                    " ORDER BY id DESC LIMIT ?",
                    (pid, int(before), limit + 1),
                ).fetchall()
            else:
                rows = self.conn.execute(
                    f"SELECT {self._OP_COLS} FROM operations WHERE printer_id = ? ORDER BY id DESC LIMIT ?",
                    (pid, limit + 1),
                ).fetchall()
        has_more = len(rows) > limit
        rows = rows[:limit]
        return {
            "operations": [{
                "id": int(r[0]), "ts": int(r[1]), "category": r[2], "action": r[3],
                "summary": r[4], "ok": bool(r[5]), "detail": r[6], "code": r[7],
                "count": int(r[8]), "steps": int(r[9]),
            } for r in rows],
            "has_more": has_more,
        }

    # -- 导出 ---------------------------------------------------------------
    def export_csv(self, pid: str, since: int, now: int) -> bytes:
        cols = ["ts"] + READING_KEYS
        with self.lock:
            rows = self.conn.execute(
                f"SELECT {', '.join(cols)} FROM readings"
                " WHERE printer_id = ? AND ts >= ? AND ts <= ? ORDER BY ts ASC",
                (pid, since, now),
            ).fetchall()
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow([
            "时间", "喷头温度(℃)", "喷头目标(℃)", "热床温度(℃)", "热床目标(℃)", "腔体温度(℃)",
            "状态", "任务名", "进度(%)", "当前层", "总层数", "剩余(分)", "阶段",
            "模型风扇", "喉管风扇", "速度档", "喷嘴直径(mm)", "错误码", "Wi-Fi(dBm)", "AMS温度(℃)", "AMS湿度指数",
        ])

        def num(v, nd=2):
            return "" if v is None else f"{float(v):.{nd}f}"

        for r in rows:
            ts = r[0]
            st = r[6]
            w.writerow([
                datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S"),
                num(r[1]), num(r[2], 1), num(r[3]), num(r[4], 1), num(r[5]),
                GCODE_STATE_ZH.get(st, st or ""), r[8] or "",
                "" if r[7] is None else int(r[7]), "" if r[9] is None else int(r[9]),
                "" if r[10] is None else int(r[10]), "" if r[11] is None else int(r[11]),
                "" if r[12] is None else int(r[12]), num(r[13], 0), num(r[14], 0),
                "" if r[15] is None else int(r[15]), num(r[16], 1),
                "" if r[17] is None else int(r[17]), "" if r[18] is None else int(r[18]),
                num(r[19]), "" if r[20] is None else int(r[20]),
            ])
        # utf-8-sig：Excel 直接打开不乱码
        return buf.getvalue().encode("utf-8-sig")


# ----------------------------------------------------------------------------
# 实时状态（每台打印机一个 Monitor）
# ----------------------------------------------------------------------------
class Monitor:
    def __init__(self, store: Store, cfg: dict, pid: str, name: str = "",
                 model_code: str = "", on_model=None, on_active=None):
        self.store = store
        self.cfg = cfg
        self.pid = pid
        self.lock = threading.Lock()
        self.ip = cfg.get("ip", "")
        self.serial = cfg.get("serial", "")
        self.name = name or ""
        self.model_code = model_code or ""
        self.on_model = on_model
        self.on_active = on_active        # 打印机进入打印 / 准备状态时回调（运动轴位置不再可信）
        self.latest = {
            "nozzle": None, "nozzle_target": None, "bed": None, "bed_target": None, "chamber": None,
            "gcode_state": None, "mc_percent": None, "subtask_name": None,
            "layer_num": None, "total_layer": None, "remaining_min": None,
            "stg_cur": None, "cooling_fan": None, "heatbreak_fan": None,
            "spd_lvl": None, "nozzle_diameter": None, "print_error": None,
            "wifi_signal": None, "gcode_file": None,
            "lights": [], "aux_fan": None, "chamber_fan": None,
            "hms": [], "ams": None, "ams_temp": None, "ams_humidity": None,
        }
        self.status = "starting"      # starting | connecting | connected | auth_failed | refused | error | reconnecting
        self.error = None
        self.last_report_at = None
        self.started_at = int(time.time())
        self.alerts = None            # AlertEngine，由 PrinterRuntime 注入

    # -- 状态变更 -----------------------------------------------------------
    def set_status(self, status: str, error: str | None = None) -> None:
        with self.lock:
            self.status = status
            self.error = error

    def set_name(self, name: str) -> None:
        with self.lock:
            self.name = name or ""

    def display_title(self) -> str:
        with self.lock:
            return printer_title(self.name, self.model_code, self.serial)

    def set_model(self, code: str) -> None:
        """记录实时识别到的型号代码（如 N2S），变化时回调持久化。"""
        code = str(code or "").strip()
        if not code:
            return
        changed = False
        with self.lock:
            if code != self.model_code:
                self.model_code = code
                changed = True
        if changed:
            cb = self.on_model
            if cb:
                try:
                    cb(self.pid, code)
                except Exception as exc:  # noqa: BLE001
                    log(f"保存打印机型号失败：{exc}")

    # -- 收到打印机上报 -----------------------------------------------------
    def ingest(self, payload: dict, now: int | None = None) -> bool:
        """解析 report（可能是全量 push_status，也可能是局部字段更新）。"""
        p = payload.get("print") if isinstance(payload, dict) else None
        if not isinstance(p, dict):
            return False
        now = int(now if now is not None else time.time())
        mcode = None
        with self.lock:
            prev_state = self.latest.get("gcode_state")
            for src, dst in FIELD_MAP.items():
                if src not in p:
                    continue
                num = _to_num(p.get(src))
                if num is None:
                    continue
                self.latest[dst] = int(round(num)) if dst in INT_FIELDS else round(num, 1)
            st = p.get("gcode_state")
            if isinstance(st, str) and st:
                self.latest["gcode_state"] = st
            pct = _to_num(p.get("mc_percent"))
            if pct is not None:
                self.latest["mc_percent"] = int(round(pct))
            name = p.get("subtask_name")
            if isinstance(name, str):
                self.latest["subtask_name"] = name.strip()[:120]
            gf = p.get("gcode_file")
            if isinstance(gf, str) and gf.strip():
                self.latest["gcode_file"] = gf.replace("\\", "/").split("/")[-1][:120]
            ws = p.get("wifi_signal")
            if ws is not None:
                m = re.search(r"-?\d+", str(ws))
                if m:
                    self.latest["wifi_signal"] = int(m.group(0))
            if "hms" in p:
                self.latest["hms"] = _norm_hms(p.get("hms"))
            lr = p.get("lights_report")
            if isinstance(lr, list):
                lights = []
                for it in lr:
                    if isinstance(it, dict) and it.get("node"):
                        lights.append({"node": str(it.get("node"))[:24], "mode": str(it.get("mode") or "")[:12]})
                self.latest["lights"] = lights
            for src, dst in (("big_fan1_speed", "aux_fan"), ("big_fan2_speed", "chamber_fan")):
                if src in p:
                    num = _to_num(p.get(src))
                    if num is not None:
                        self.latest[dst] = int(round(num))
            if "ams" in p:
                ams = _extract_ams(p.get("ams"))
                self.latest["ams"] = ams
                if ams:
                    self.latest["ams_temp"] = None if ams.get("temp") is None else round(float(ams["temp"]), 1)
                    hm = ams.get("humidity")
                    self.latest["ams_humidity"] = None if hm is None else int(round(float(hm)))
            mcode = _model_code_from_report(p)
            self.last_report_at = now
            self.status = "connected"
            self.error = None
            cur_state = self.latest.get("gcode_state")
            snap = copy.deepcopy(self.latest)
        if mcode:
            self.set_model(mcode)
        # 打印机开始打印 / 准备：任务自己会移动各轴，本程序估算的位置作废（需重新回零）
        if cur_state in ACTIVE_STATES and prev_state not in ACTIVE_STATES and self.on_active is not None:
            try:
                self.on_active()
            except Exception:  # noqa: BLE001
                pass
        stored = False
        if snap.get("nozzle") is not None or snap.get("bed") is not None:
            stored = self.store.add(self.pid, now, snap)
        if self.alerts is not None:
            try:
                self.alerts.evaluate(snap, now)
            except Exception as exc:  # noqa: BLE001
                log(f"告警规则异常：{exc}")
        return stored

    # -- 对外快照 -----------------------------------------------------------
    def snapshot(self) -> dict:
        samples = self.store.count(self.pid)
        with self.lock:
            model_code = self.model_code
            name = self.name
            return {
                "server_time": int(time.time()),
                "started_at": self.started_at,
                "status": self.status,
                "error": self.error,
                "connected": self.status == "connected",
                "printer_id": self.pid,
                "name": name,
                "title": printer_title(name, model_code, self.serial),
                "model_code": model_code,
                "model_name": model_name(model_code, self.serial),
                "ip": self.ip,
                "serial": self.serial,
                "last_report_at": self.last_report_at,
                "latest": copy.deepcopy(self.latest),
                "poll_interval": self.cfg.get("poll_interval", 15),
                "store_interval": self.cfg.get("store_interval", 30),
                "samples": samples,
            }


# ----------------------------------------------------------------------------
# 告警规则 + 通知
# ----------------------------------------------------------------------------
ALERT_TITLES = {
    "over_temp": "喷头温度过高",
    "idle_heating": "待机异常升温",
    "heater_drop": "喷头加热异常",
    "hms": "打印机报错",
    "printer_offline": "打印机离线",
    "data_stale": "数据停止更新",
}


class Notifier:
    """把告警发到 Webhook（企业微信 / 钉钉 / 飞书 / 通用）与可选 SMTP 邮箱。全部异步，不阻塞采集。"""

    def __init__(self, acfg: dict, title_fn=None):
        self.url = str(acfg.get("webhook_url") or "").strip()
        self.type = str(acfg.get("webhook_type") or "auto").strip().lower()
        sm = acfg.get("smtp") if isinstance(acfg.get("smtp"), dict) else {}
        self.smtp = sm
        self.recovery = bool(acfg.get("notify_recovery", True))
        self.title_fn = title_fn or (lambda: "拓竹打印机")

    def title(self, kind: str, recovered: bool) -> str:
        base = ALERT_TITLES.get(kind, "提醒")
        return ("已恢复 · " if recovered else "") + base

    def _who(self) -> str:
        try:
            return str(self.title_fn() or "拓竹打印机")
        except Exception:  # noqa: BLE001
            return "拓竹打印机"

    def send(self, kind: str, title: str, message: str, severity: str, recovered: bool) -> None:
        if recovered and not self.recovery:
            return
        who = self._who()
        text = f"【{who}】{title}\n{message}\n时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        if self.url:
            threading.Thread(target=self._post, args=(text, title, message, severity, kind, recovered, who),
                             daemon=True).start()
        if self.smtp.get("host") and self.smtp.get("to"):
            threading.Thread(target=self._mail, args=(who, title, text), daemon=True).start()

    def _post(self, text, title, message, severity, kind, recovered, who) -> None:
        url, t = self.url, self.type
        if t == "auto":
            if "qyapi.weixin.qq.com" in url:
                t = "wecom"
            elif "oapi.dingtalk.com" in url:
                t = "dingtalk"
            elif "open.feishu.cn" in url or "open.larksuite.com" in url:
                t = "feishu"
            else:
                t = "generic"
        if t in ("wecom", "dingtalk"):
            body = {"msgtype": "text", "text": {"content": text}}
        elif t == "feishu":
            body = {"msg_type": "text", "content": {"text": text}}
        else:
            body = {"title": title, "message": message, "severity": severity, "kind": kind,
                    "recovered": recovered, "source": "bambu-thermo", "printer": who, "ts": int(time.time())}
        try:
            req = urllib.request.Request(
                url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json; charset=utf-8"}, method="POST",
            )
            with urllib.request.urlopen(req, timeout=8) as resp:
                resp.read(256)
            log(f"Webhook 已发送：{who} · {title}")
        except Exception as exc:  # noqa: BLE001
            log(f"Webhook 推送失败（{who} · {title}）：{exc}")

    def _mail(self, who: str, title: str, text: str) -> None:
        s = self.smtp
        try:
            msg = EmailMessage()
            msg["Subject"] = f"[{who}] {title}"
            msg["From"] = s.get("user") or s.get("to")
            msg["To"] = s.get("to")
            msg.set_content(text)
            host = str(s.get("host"))
            port = int(s.get("port") or (465 if s.get("ssl", True) else 587))
            use_ssl = bool(s.get("ssl", True))
            if use_ssl:
                server = smtplib.SMTP_SSL(host, port, timeout=10)
            else:
                server = smtplib.SMTP(host, port, timeout=10)
                server.starttls()
            try:
                if s.get("user"):
                    server.login(str(s.get("user")), str(s.get("password") or ""))
                server.send_message(msg)
            finally:
                try:
                    server.quit()
                except Exception:  # noqa: BLE001
                    pass
            log(f"告警邮件已发送：{who} · {title}")
        except Exception as exc:  # noqa: BLE001
            log(f"告警邮件发送失败（{who} · {title}）：{exc}")


class AlertEngine:
    """每台打印机一套温度与连接告警：状态机 + 去重（重启后从库里恢复未恢复的告警）。"""

    def __init__(self, store: Store, cfg: dict, pid: str, title_fn=None):
        self.store = store
        self.pid = pid
        self.cfg = cfg.get("alerts") or {}
        self.enabled = bool(self.cfg.get("enabled", True))
        self.lock = threading.Lock()
        self.active: dict[str, dict] = {}
        self.prev_nozzle = None
        self.idle_streak = 0
        self.drop_streak = 0
        self.link_down_since = None
        self.notifier = Notifier(self.cfg, title_fn)
        poll = max(5, int(cfg.get("poll_interval", 15)))
        stale_cfg = int(self.cfg.get("stale_seconds") or 0)
        self.stale_limit = stale_cfg if stale_cfg > 0 else max(180, poll * 4 + 60)
        try:
            for a in store.active_alerts(pid):
                self.active[a["kind"]] = {"id": a["id"], "ts": a["ts"]}
        except Exception:  # noqa: BLE001
            pass

    def active_list(self) -> list[dict]:
        return self.store.active_alerts(self.pid)

    # -- 触发 / 恢复 ---------------------------------------------------------
    def _trigger(self, kind: str, severity: str, message: str, value, ts: int) -> None:
        with self.lock:
            if kind in self.active:
                return
            aid = self.store.add_alert(self.pid, kind, severity, message, value, ts)
            self.active[kind] = {"id": aid, "ts": ts}
        log(f"告警触发 [{kind}] {message}")
        self.notifier.send(kind, self.notifier.title(kind, False), message, severity, False)

    def _resolve(self, kind: str, ts: int) -> None:
        with self.lock:
            info = self.active.pop(kind, None)
        if not info:
            return
        self.store.resolve_alert(info["id"], ts)
        log(f"告警恢复 [{kind}]")
        msg = f"{ALERT_TITLES.get(kind, '提醒')}已恢复正常。"
        self.notifier.send(kind, self.notifier.title(kind, True), msg, "ok", True)

    # -- 每次打印机上报后评估（温度 / 报错类规则）----------------------------
    def evaluate(self, snap: dict, ts: int) -> None:
        if not self.enabled:
            return
        c = self.cfg
        nz = _to_num(snap.get("nozzle"))
        tgt = _to_num(snap.get("nozzle_target")) or 0.0
        state = snap.get("gcode_state") or ""
        nozzle_max = float(c.get("nozzle_max", 285))
        idle_max = float(c.get("idle_nozzle_max", 70))
        idle_confirm = max(1, int(c.get("idle_confirm", 3)))
        heater_drop = float(c.get("heater_drop", 50))
        heater_confirm = max(1, int(c.get("heater_confirm", 3)))

        # 1) 喷头超温
        if nz is not None:
            if nz >= nozzle_max:
                self._trigger("over_temp", "bad",
                              f"喷头温度 {nz:.1f} ℃ 达到上限 {nozzle_max:.0f} ℃，请立即检查打印机。", nz, ts)
            elif nz <= nozzle_max - 10:
                self._resolve("over_temp", ts)

        # 2) 待机异常升温：没在加热、也没在降温（打印刚结束的冷却不算），温度却持续在阈值以上
        prev = self.prev_nozzle
        self.prev_nozzle = nz
        idle_state = state in ("IDLE", "FINISH", "")
        idle_cond = bool(
            idle_state and tgt <= 0 and nz is not None and nz >= idle_max
            and (prev is None or nz >= prev - 0.3)
        )
        if idle_cond:
            self.idle_streak += 1
        else:
            self.idle_streak = 0
        if self.idle_streak >= idle_confirm:
            self._trigger("idle_heating", "bad",
                          f"待机未加热，喷头温度却升到 {nz:.1f} ℃（阈值 {idle_max:.0f} ℃），可能加热电路异常，请检查打印机。",
                          nz, ts)
        if "idle_heating" in self.active and not idle_cond and (
            nz is None or nz < idle_max - 10 or state in ACTIVE_STATES or tgt > 0
        ):
            self._resolve("idle_heating", ts)

        # 3) 打印中喷头明显低于目标（加热棒异常 / 供电中断）
        running = state == "RUNNING"
        drop_cond = bool(running and tgt >= 150 and nz is not None and nz <= tgt - heater_drop)
        if drop_cond:
            self.drop_streak += 1
        else:
            self.drop_streak = 0
        if self.drop_streak >= heater_confirm:
            self._trigger("heater_drop", "warn",
                          f"打印中喷头温度 {nz:.1f} ℃ 明显低于目标 {tgt:.0f} ℃，可能加热异常或供电中断。", nz, ts)
        if "heater_drop" in self.active and not drop_cond and (
            not running or nz is None or nz >= tgt - heater_drop / 2
        ):
            self._resolve("heater_drop", ts)

        # 4) 打印机报错 / HMS
        if bool(c.get("hms", True)):
            hms = snap.get("hms") or []
            perr = snap.get("print_error")
            has_err = bool(hms) or (isinstance(perr, (int, float)) and not isinstance(perr, bool) and int(perr) != 0)
            if has_err:
                parts = []
                if hms:
                    parts.append("HMS " + ", ".join(str(x) for x in hms[:3]))
                if isinstance(perr, (int, float)) and int(perr) != 0:
                    parts.append(f"错误码 {int(perr)}")
                self._trigger("hms", "warn",
                              "打印机上报错误：" + "；".join(parts) + "。可到打印机屏幕或 Bambu Studio 查看详情。",
                              float(perr or 0), ts)
            elif "hms" in self.active:
                self._resolve("hms", ts)

    # -- 看门狗（每 5 秒由后台线程调用）：断连 / 已连接但无数据 ----------------
    def watchdog(self, monitor: Monitor, now: int) -> None:
        if not self.enabled:
            return
        with monitor.lock:
            status = monitor.status
            last = monitor.last_report_at
            err = monitor.error
            started = monitor.started_at
        connected = status == "connected"
        link_lost = max(15, int(self.cfg.get("link_lost_seconds", 90)))

        if not connected:
            if self.link_down_since is None:
                self.link_down_since = now
            down = now - self.link_down_since
            if down >= link_lost:
                self._trigger("printer_offline", "bad",
                              f"打印机连接已中断 {down} 秒（{err or '连接断开'}）。程序会自动重连，请检查打印机电源与网络。",
                              float(down), now)
        else:
            self.link_down_since = None
            self._resolve("printer_offline", now)

        if connected:
            ref = last if last is not None else started
            age = now - ref
            if age > self.stale_limit:
                self._trigger("data_stale", "warn",
                              f"与打印机保持连接，但已 {age} 秒没有收到状态上报（pushall 无响应或同时连接的客户端过多）。",
                              float(age), now)
            else:
                self._resolve("data_stale", now)
        else:
            self._resolve("data_stale", now)


# ----------------------------------------------------------------------------
# 打印机连接（MQTT over TLS）
# 默认只读（pushall / get_version）；控制开关打开后才通过 send_command 下发指令
# ----------------------------------------------------------------------------
PUSHALL = json.dumps({
    "pushing": {"sequence_id": "0", "command": "pushall", "version": 1, "push_target": 1}
})
GET_VERSION = json.dumps({"info": {"sequence_id": "1", "command": "get_version"}})
CMD_SEQ_START = 10          # 控制指令的 sequence_id 从 10 起递增（0/1 留给 pushall / get_version）
GCODE_REFRESH_AT = 15       # 实测 A1 固件每条本地 MQTT 连接约处理 20 条 gcode_line 后不再回执（重连即恢复）；
                            # 达到 15 条时主动换一条新连接再继续下发，避免第 21 条起超时
GCODE_IDLE_REFRESH = 10     # 空闲（没有指令在途、距上一条指令 ≥ IDLE_GAP 秒）时累计到 10 条就提前换连接，
IDLE_GAP = 0.8              # 把约 0.9 秒的重连停顿藏在两次操作之间；连续按住移动时由 send_command 按需换连接
HOLD_IDLE_GAP = 2.4         # 按住点动的两步之间可能间隔较长（如 Z 轴 30 mm 一步约 2 秒），
                            # 最后一次点动后至少过这么久才算空闲，避免按住期间插入空闲换连接造成停顿


class PrinterLink:
    def __init__(self, cfg: dict, monitor: Monitor, pid: str):
        self.cfg = cfg
        self.monitor = monitor
        self.pid = pid
        self.ip = cfg["ip"]
        self.serial = cfg["serial"]
        self.access_code = cfg["access_code"]
        self.poll_interval = max(5, int(cfg.get("poll_interval", 15)))
        self.report_topic = f"device/{self.serial}/report"
        self.request_topic = f"device/{self.serial}/request"
        self.stop_evt = threading.Event()
        self.thread: threading.Thread | None = None
        self.client = None
        self._last_fail_log = 0.0
        self.on_connected = None            # 每次 MQTT 连上后的回调（运行时用来重置“已回零”）
        self._cmd_seq = 0
        self._cmd_lock = threading.Lock()
        self._pending: dict[str, dict] = {}
        self._gcode_count = 0                   # 本条连接已成功执行的 gcode_line 条数（到阈值换连接）
        self._refresh_req = threading.Event()   # 请求主循环换一条新连接（同时唤醒轮询等待）
        self._connected_evt = threading.Event() # 新连接已连上并订阅
        self._refresh_keep_state = False        # 本次连接是内部刷新：不触发 on_connected（保留“已回零”）
        self._refreshing = False
        self._last_cmd_ts = 0.0                # 上一条控制指令结束的时刻（判断空闲以提前换连接）
        self._last_jog_ts = 0.0                # 上一条“按住点动”步进结束的时刻（按住期间不做空闲换连接）

    def connected(self) -> bool:
        try:
            return bool(self.client is not None and self.client.is_connected())
        except Exception:  # noqa: BLE001
            return False

    def ready_or_refreshing(self) -> bool:
        """现在能否接收控制指令：已连接，或正在内部换连接（send_command 会等新连接就绪后再发，
        实测 A1 固件每条本地连接约 20 条 gcode_line 后不再回执，所以每隔十来条要换一次连接，
        换连接约 0.9 秒，这期间指令应排队等待而不是当作“打印机未连接”直接报错）。"""
        if self.connected():
            return True
        return bool(self._refreshing or self._refresh_req.is_set())

    def _wait_refresh(self, timeout: float = 8.0) -> bool:
        """等待换连接完成（新客户端已连上并订阅）。"""
        ok = self._connected_evt.wait(timeout)
        if not ok:
            self._refreshing = False
            log("刷新与打印机的本地连接超时（8 秒内未重连成功），控制指令可能无响应。")
        return ok

    def send_command(self, block: str, cmd: dict, timeout: float = 5.0, is_jog: bool = False) -> dict | None:
        """下发一条控制指令并等待打印机回执（report 主题里同 sequence_id 且带 result 的块）。
        成功返回回执块（含 result / reason），超时或发送失败返回 None。
        A1 固件对每条本地 MQTT 连接能处理的 gcode_line 有上限（实测约 20 条，之后该连接不再回执、重连即恢复）：
        累计达到 GCODE_REFRESH_AT 或正逢后台换连接时，先等新连接就绪再发下一条。"""
        is_gcode = block == "print" and str(cmd.get("command") or "") == "gcode_line"
        while True:
            with self._cmd_lock:
                if self.stop_evt.is_set():
                    return None
                need_wait = self._refreshing or self._refresh_req.is_set()
                if not need_wait and is_gcode and self._gcode_count >= GCODE_REFRESH_AT:
                    self._connected_evt.clear()
                    self._gcode_count = 0
                    self._refreshing = True
                    self._refresh_req.set()   # 唤醒主循环换连接
                    need_wait = True
                if not need_wait:
                    client = self.client
                    if client is None or not self.connected():
                        return None
                    self._cmd_seq += 1
                    seq = str(CMD_SEQ_START + self._cmd_seq)
                    entry = {"ev": threading.Event(), "echo": None}
                    self._pending[seq] = entry
                    break                    # 已在同一把锁内登记在途指令
            if not self._wait_refresh():
                return None
        payload = {block: {"sequence_id": seq, **cmd}}
        try:
            info = client.publish(self.request_topic, json.dumps(payload, ensure_ascii=False), qos=1)
            if getattr(info, "rc", 0) != 0:
                return None
            if not entry["ev"].wait(timeout):
                return None
            echo = entry["echo"]
            if is_gcode and str((echo or {}).get("result") or "").lower() == "success":
                self._gcode_count += 1
            return echo
        except Exception as exc:  # noqa: BLE001
            log(f"发送控制指令失败：{exc}")
            return None
        finally:
            with self._cmd_lock:
                self._pending.pop(seq, None)
                self._last_cmd_ts = time.monotonic()
                if is_jog:
                    self._last_jog_ts = self._last_cmd_ts

    def _idle_refresh_due(self) -> bool:
        """空闲时提前换连接：距上一条指令已过 IDLE_GAP 秒、没有指令在途、累计 gcode 达到阈值。
        与 send_command 用同一把 _cmd_lock 判断/登记，保证不会与在途指令交叠。"""
        with self._cmd_lock:
            if self._refreshing or self._refresh_req.is_set() or self._pending:
                return False
            if self._gcode_count < GCODE_IDLE_REFRESH:
                return False
            now = time.monotonic()
            if now - self._last_cmd_ts < IDLE_GAP:
                return False
            if now - self._last_jog_ts < HOLD_IDLE_GAP:
                return False   # 可能正按住方向键（如 Z 轴大步长两步间隔接近 2 秒），不打断
            self._connected_evt.clear()
            self._gcode_count = 0
            self._refreshing = True
            self._refresh_req.set()
            return True

    def start(self) -> None:
        self.thread = threading.Thread(target=self._run, name=f"mqtt-{self.pid}", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.stop_evt.set()
        self._refresh_req.set()
        self._connected_evt.set()   # 唤醒可能正在等换连接的调用方（其会因 stop_evt 直接返回）
        self._drop_active()

    @staticmethod
    def _drop_client(client) -> None:
        try:
            client.disconnect()
        except Exception:  # noqa: BLE001
            pass
        try:
            client.loop_stop()
        except Exception:  # noqa: BLE001
            pass

    def _drop_active(self) -> None:
        """丢弃当前连接：先把 self.client 置空再断开，断开回调就不会被当成意外掉线。"""
        with self._cmd_lock:
            self._pending.clear()
            client = self.client
            self.client = None
        if client is not None:
            self._drop_client(client)

    # -- 主循环：连接 + 定时 pushall 轮询（换连接时重建客户端，同一时刻只占打印机 1 条本地连接） ----
    def _make_client(self):
        import paho.mqtt.client as mqtt
        try:
            client = mqtt.Client(
                mqtt.CallbackAPIVersion.VERSION2,
                client_id=f"bambu-thermo-{self.pid[:10]}-{os.getpid()}",
            )
        except AttributeError:
            self.monitor.set_status("error", "paho-mqtt 版本过旧，请执行: pip install -U paho-mqtt")
            log("paho-mqtt 版本过旧（需要 2.x），请执行: pip install -U paho-mqtt")
            return None
        client.username_pw_set("bblp", self.access_code)
        # 拓竹使用私有 CA 签发的证书，本地直连需跳过证书校验
        client.tls_set(cert_reqs=ssl.CERT_NONE)
        client.tls_insecure_set(True)
        client.reconnect_delay_set(min_delay=2, max_delay=20)
        client.on_connect = self._on_connect
        client.on_connect_fail = self._on_connect_fail
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message
        return client

    def _run(self) -> None:
        try:
            import paho.mqtt.client as mqtt  # noqa: F401
        except ImportError:
            self.monitor.set_status("error", "缺少依赖 paho-mqtt，请先执行: pip install -r requirements.txt")
            log("缺少依赖 paho-mqtt，无法连接打印机。")
            return

        self.monitor.set_status("connecting")
        log(f"正在连接打印机 {self.ip}:8883（序列号 {self.serial[:6]}…）…")
        first = True
        polls = 0
        while not self.stop_evt.is_set():
            self._connected_evt.clear()
            self._refresh_req.clear()
            client = self._make_client()
            if client is None:
                return
            self._refresh_keep_state = self._refreshing
            self.client = client
            try:
                client.connect_async(self.ip, 8883, keepalive=60)
                client.loop_start()
            except Exception as exc:  # noqa: BLE001
                self.monitor.set_status("error", f"无法启动 MQTT 连接：{exc}")
                log(f"无法启动 MQTT 连接：{exc}")
                self.client = None
                return

            # 保持当前连接：定时 pushall；空闲时提前换连接，或按需换连接（按住连发达到上限）
            next_poll = time.monotonic() + self.poll_interval
            while not self.stop_evt.is_set() and not self._refresh_req.is_set():
                if self._idle_refresh_due():
                    break
                self._refresh_req.wait(min(0.25, max(0.0, next_poll - time.monotonic())))
                if self.stop_evt.is_set() or self._refresh_req.is_set():
                    break
                if time.monotonic() < next_poll:
                    continue
                next_poll = time.monotonic() + self.poll_interval
                if client.is_connected():
                    if first:
                        log("已连接打印机，开始采集状态。")
                        first = False
                    self._request_pushall()
                    polls += 1
                    # 一直没识别到型号时，隔几次轮询再问一次 get_version
                    if not self.monitor.model_code and polls % 3 == 1:
                        self._request_info()

            # 关闭旧客户端（程序退出或换连接）
            self._drop_active()
            if self.stop_evt.is_set():
                break
            self._refresh_req.clear()

    def _request_pushall(self) -> None:
        try:
            self.client.publish(self.request_topic, PUSHALL, qos=0)
        except Exception as exc:  # noqa: BLE001
            log(f"发送 pushall 失败：{exc}")

    def _request_info(self) -> None:
        try:
            self.client.publish(self.request_topic, GET_VERSION, qos=0)
        except Exception:  # noqa: BLE001
            pass

    # -- paho 回调（paho-mqtt 2.x，CallbackAPIVersion.VERSION2）-------------
    def _on_connect(self, client, userdata, flags, reason_code, properties=None) -> None:
        if client is not self.client:
            return
        code = getattr(reason_code, "value", reason_code)
        try:
            code = int(code)
        except (TypeError, ValueError):
            code = -1
        if code == 0:
            self.monitor.set_status("connected")
            client.subscribe(self.report_topic, qos=0)
            self._request_pushall()
            self._request_info()
            skip_cb = self._refresh_keep_state
            if skip_cb:
                # 内部换连接：打印机/固件没有重启，轴位置不变，不触发 on_connected（保留“已回零”）
                self._refresh_keep_state = False
                self._refreshing = False
                log("控制指令较多，已刷新与打印机的本地连接（保留「已回零」状态）。")
            self._connected_evt.set()
            if skip_cb:
                return
            cb = self.on_connected
            if cb is not None:
                try:
                    cb()
                except Exception:  # noqa: BLE001
                    pass
            return
        if code in (4, 5, 134, 135):
            self._refreshing = False
            self._refresh_keep_state = False
            self._connected_evt.set()   # 唤醒正在等换连接的指令（其会看到未连接并返回失败）
            self.monitor.set_status(
                "auth_failed",
                "MQTT 连接被打印机拒绝：请核对访问码（可在页面「管理」里编辑）；若访问码无误，说明当前固件在云模式（未开仅局域网）下不接受本地连接，"
                "请到打印机开启「仅局域网模式」，或添加打印机时先点「测试连接」诊断。",
            )
            log(f"连接被打印机拒绝（code={code}）：访问码错误，或当前固件云模式下不接受本地 MQTT。")
        else:
            self.monitor.set_status("refused", f"连接被拒绝（code={code}），请检查 IP、端口和网络。")
            log(f"连接被打印机拒绝（code={code}）。")

    def _on_connect_fail(self, client, userdata) -> None:
        """TCP 层连不上（打印机没开机 / IP 不对 / 端口被拦 / 不是同一网段）。"""
        if client is not self.client or self.stop_evt.is_set() or self._refreshing:
            return
        with self.monitor.lock:
            cur = self.monitor.status
        if cur != "auth_failed":
            self.monitor.set_status(
                "refused",
                "无法连接到打印机：请确认打印机已开机且与主机在同一局域网、IP 填写正确，"
                "并在打印机上开启「仅局域网模式」（或当前固件在云模式下未开放本地 8883 端口）。程序会每 20 秒自动重试。",
            )
        now = time.monotonic()
        if now - self._last_fail_log > 30:
            self._last_fail_log = now
            log("无法连接打印机 8883 端口，稍后自动重试…（检查 IP / 仅局域网模式 / 防火墙）")

    def _on_disconnect(self, client, userdata, disconnect_flags, reason_code, properties=None) -> None:
        if client is not self.client or self.stop_evt.is_set():
            return  # 已主动丢弃的旧连接，或程序正在退出
        code = getattr(reason_code, "value", reason_code)
        try:
            code = int(code)
        except (TypeError, ValueError):
            code = -1
        # 保留认证失败提示，避免被“重连中”覆盖
        with self.monitor.lock:
            cur = self.monitor.status
        if cur not in ("auth_failed", "refused"):
            self.monitor.set_status("reconnecting", "连接断开，正在自动重连…")
        if code != 0:
            log(f"MQTT 连接断开（code={code}），将自动重连。")

    def _handle_info(self, info) -> None:
        code = _model_code_from_info(info)
        if code:
            self.monitor.set_model(code)

    def _on_message(self, client, userdata, msg) -> None:
        try:
            data = json.loads(msg.payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return
        if not isinstance(data, dict):
            return
        # 控制指令回执：带 result 且 sequence_id 与待回执指令一致 → 交给等待方，不当成状态上报
        for blk in data.values():
            if isinstance(blk, dict) and "result" in blk and blk.get("sequence_id") is not None:
                seq = str(blk.get("sequence_id"))
                with self._cmd_lock:
                    entry = self._pending.get(seq)
                if entry is not None:
                    entry["echo"] = blk
                    entry["ev"].set()
                    return
        info = data.get("info")
        if isinstance(info, dict):
            self._handle_info(info)
        if isinstance(data.get("print"), dict):
            self.monitor.ingest(data)


# ----------------------------------------------------------------------------
# 演示模式：模拟打印机（固定日程：每天 09:30 与 19:30 各打印一个任务）
# ----------------------------------------------------------------------------
DEMO_JOB_NAMES = ["Benchy 小船", "桌面收纳盒", "手机支架", "齿轮轴承", "键帽套装", "花盆", "线缆夹"]
DEMO_PRINTERS = [
    {"id": "demo-a1", "name": "演示机 · 客厅", "ip": "192.168.1.50", "serial": "03900D000000001", "model": "N2S"},
    {"id": "demo-mini", "name": "", "ip": "192.168.1.51", "serial": "03000D000000002", "model": "N1"},
]


class DemoSimulator:
    def __init__(self, monitor: Monitor, store: Store, pid: str, variant: int = 0):
        self.monitor = monitor
        self.store = store
        self.pid = pid
        self.variant = variant
        self.stop_evt = threading.Event()
        self.force_print = os.environ.get("BAMBU_DEMO_FORCE_PRINT", "") not in ("", "0", "false", "False")
        self._forced_job = {"start": 0, "dur": 3000, "name": "桌面收纳盒",
                            "nozzle_target": 215.0, "bed_target": 60.0, "layers": 124}

    def _ambient(self, t: int) -> float:
        d = datetime.fromtimestamp(t)
        hour = d.hour + d.minute / 60.0
        base = 24.3 + 1.6 * self.variant + 1.6 * math.sin(2 * math.pi * (hour - 9) / 24.0)
        drift = 0.35 * math.sin(t / 5400.0) + 0.15 * math.sin(t / 1370.0)
        return base + drift

    @staticmethod
    def _jobs_on_day(day_ts: int, variant: int = 0) -> list[dict]:
        d = datetime.fromtimestamp(day_ts)
        n = d.weekday() + variant * 2
        shift = variant * 5400
        return [
            {"start": day_ts + 9 * 3600 + 1800 + shift, "dur": 2400 + (n % 3) * 300,
             "name": DEMO_JOB_NAMES[n % len(DEMO_JOB_NAMES)], "nozzle_target": 220.0 - 5 * variant, "bed_target": 60.0,
             "layers": 96 + n * 4},
            {"start": day_ts + 19 * 3600 + 1800 + shift, "dur": 3000 + (n % 4) * 240,
             "name": DEMO_JOB_NAMES[(n + 3) % len(DEMO_JOB_NAMES)], "nozzle_target": 215.0 - 5 * variant, "bed_target": 60.0,
             "layers": 120 + n * 5},
        ]

    @staticmethod
    def _fill_job(rec: dict, best: dict, e: int, amb: float) -> None:
        dur = best["dur"]
        if -120 <= e < 0:
            rec.update({
                "gcode_state": "PREPARE", "subtask_name": best["name"], "layer_num": 0,
                "total_layer": best["layers"], "remaining_min": max(1, int((dur - e) / 60)),
                "spd_lvl": 2, "stg_cur": 2, "nozzle": amb, "bed": amb + 0.8,
            })
        elif 0 <= e < dur:
            ramp_n = min(1.0, e / 150.0)
            ramp_b = min(1.0, e / 120.0)
            nz = amb + (best["nozzle_target"] - 2.4 - amb) * ramp_n + 1.1 * math.sin(e / 23.0) * ramp_n
            bd = amb + (best["bed_target"] - 0.4 - amb) * ramp_b + 0.3 * math.sin(e / 40.0) * ramp_b
            pct = min(99, int(e / dur * 100.0))
            rec.update({
                "gcode_state": "RUNNING", "mc_percent": pct, "subtask_name": best["name"],
                "nozzle": nz, "nozzle_target": best["nozzle_target"], "bed": bd, "bed_target": best["bed_target"],
                "layer_num": max(1, int(pct / 100.0 * best["layers"])), "total_layer": best["layers"],
                "remaining_min": max(1, int((dur - e) / 60.0)), "stg_cur": 15,
                "cooling_fan": 8 + int(round(2 * math.sin(e / 50.0) + 2)), "heatbreak_fan": 10, "spd_lvl": 2,
            })
        elif dur <= e < dur + 1800:
            k = e - dur
            nz = amb + (best["nozzle_target"] - 2.4 - amb) * math.exp(-k / 330.0)
            bd = amb + 0.8 + (best["bed_target"] - 0.4 - amb - 0.8) * math.exp(-k / 500.0)
            rec.update({
                "gcode_state": "FINISH", "mc_percent": 100, "subtask_name": best["name"],
                "nozzle": nz, "nozzle_target": 0.0, "bed": bd, "bed_target": 0.0,
                "layer_num": best["layers"], "total_layer": best["layers"], "remaining_min": 0,
                "spd_lvl": 2,
            })

    def sample(self, t: int, job: dict | None = None) -> dict:
        amb = self._ambient(t)
        rec = {
            "nozzle": amb, "nozzle_target": 0.0, "bed": amb + 0.8, "bed_target": 0.0, "chamber": None,
            "gcode_state": "IDLE", "mc_percent": 0, "subtask_name": "",
            "layer_num": 0, "total_layer": 0, "remaining_min": 0, "stg_cur": None,
            "cooling_fan": 0, "heatbreak_fan": 0, "spd_lvl": None, "nozzle_diameter": 0.4,
            "print_error": 0, "wifi_signal": -52, "ams_temp": None, "ams_humidity": None,
        }
        if job is not None:
            self._fill_job(rec, job, t - job["start"], amb)
        else:
            day0 = int(datetime.fromtimestamp(t).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
            best = None
            for base in (day0 - 86400, day0, day0 + 86400):
                for j in self._jobs_on_day(base, self.variant):
                    if t >= j["start"] - 120 and (best is None or j["start"] > best["start"]):
                        best = j
            if best is not None:
                self._fill_job(rec, best, t - best["start"], amb)
        rnd = random.Random(int(t) * 7919 + 13 + self.variant * 101)
        rec["nozzle"] = round(rec["nozzle"] + rnd.uniform(-0.12, 0.12), 1)
        rec["bed"] = round(rec["bed"] + rnd.uniform(-0.08, 0.08), 1)
        return rec

    def _payload(self, rec: dict) -> dict:
        p = {}
        for src, dst in DEMO_PAYLOAD_KEYS.items():
            if rec.get(src) is not None:
                p[dst] = rec[src]
        p["gcode_state"] = rec["gcode_state"]
        p["mc_percent"] = rec["mc_percent"]
        p["subtask_name"] = rec["subtask_name"]
        p["nozzle_diameter"] = rec["nozzle_diameter"]
        p["print_error"] = rec["print_error"]
        return {"print": p}

    def start(self) -> None:
        threading.Thread(target=self._run, name=f"demo-{self.pid}", daemon=True).start()

    def stop(self) -> None:
        self.stop_evt.set()

    def _seed_alerts(self, now: int) -> None:
        if self.store.recent_alerts(self.pid, 1):
            return
        shift = self.variant * 1800
        samples = [
            (now - 26 * 3600 - shift, "idle_heating", "bad",
             "待机未加热，喷头温度却升到 78.4 ℃（阈值 70 ℃），可能加热电路异常，请检查打印机。", 78.4, 240),
            (now - 21 * 3600 - shift, "heater_drop", "warn",
             "打印中喷头温度 162.3 ℃ 明显低于目标 215 ℃，可能加热异常或供电中断。", 162.3, 90),
            (now - 3 * 86400 - shift, "hms", "warn",
             "打印机上报错误：HMS code:50335744。可到打印机屏幕或 Bambu Studio 查看详情。", 0, 600),
        ]
        for ts, kind, sev, msg, val, dur in samples:
            aid = self.store.add_alert(self.pid, kind, sev, msg, val, ts)
            self.store.resolve_alert(aid, ts + dur)

    def _run(self) -> None:
        now = int(time.time())
        if self.store.count(self.pid) == 0:
            step = self.store.min_gap
            rows = []
            t = now - 7 * 86400
            end = now - 120
            while t < end:
                rec = self.sample(t)
                rec["ts"] = t
                rows.append(rec)
                t += step
            if self.force_print:
                job = dict(self._forced_job)
                job["start"] = now - 1500
                t2 = now - 1500
                while t2 < now - 2:
                    rec = self.sample(t2, job=job)
                    rec["ts"] = t2
                    rows.append(rec)
                    t2 += step
            self.store.insert_many(self.pid, rows)
            log(f"演示模式：已为「{self.monitor.display_title()}」生成 {len(rows)} 条历史采样（最近 7 天）。")
        self._seed_alerts(now)
        while not self.stop_evt.wait(2):
            now = int(time.time())
            if self.force_print:
                job = dict(self._forced_job)
                job["start"] = now - 1500
                rec = self.sample(now, job=job)
            else:
                rec = self.sample(now)
            self.monitor.ingest(self._payload(rec), now)


# ----------------------------------------------------------------------------
# 打印机管理（运行时：每台 = Monitor + AlertEngine + PrinterLink / DemoSimulator）
# ----------------------------------------------------------------------------
def _valid_ipv4(s: str) -> bool:
    parts = str(s or "").split(".")
    if len(parts) != 4:
        return False
    for p in parts:
        if not p.isdigit() or len(p) > 3:
            return False
        if int(p) > 255:
            return False
    return True


def clean_printer_input(data: dict, existing: dict | None = None, default_poll: int = 15) -> dict:
    """校验页面提交的打印机信息，返回规范化字段；不合法时抛 ValueError（中文原因）。"""
    if not isinstance(data, dict):
        raise ValueError("请求格式不正确")
    ex = existing or {}

    def pick(key: str, cur: str) -> str:
        v = data.get(key)
        if v is None:
            return cur
        return str(v).strip()

    name = re.sub(r"[\x00-\x1f\x7f]", "", pick("name", ex.get("name", ""))).strip()[:MAX_PRINTER_NAME]
    ip = pick("ip", ex.get("ip", ""))
    serial = pick("serial", ex.get("serial", ""))
    code = pick("access_code", "")
    if existing is not None and code == "":
        code = str(ex.get("access_code") or "")

    poll_raw = data.get("poll_interval")
    if poll_raw in (None, ""):
        poll = int(ex.get("poll_interval") or default_poll)
    else:
        try:
            poll = int(poll_raw)
        except (TypeError, ValueError):
            raise ValueError("轮询间隔需要是 5–300 的整数（秒）")
    poll = min(max(poll, 5), 300)

    errs = []
    if not _valid_ipv4(ip):
        errs.append("IP 地址格式不对，请填写打印机在局域网里的 IPv4 地址（如 192.168.1.50）")
    if not re.fullmatch(r"[A-Za-z0-9]{8,24}", serial):
        errs.append("序列号应为 8–24 位字母数字（在打印机 设置 → 设备 里查看）")
    if not re.fullmatch(r"[A-Za-z0-9]{4,32}", code):
        errs.append("访问码应为 4–32 位字母或数字（开启「仅局域网模式」时打印机屏幕上显示的码）")
    if errs:
        raise ValueError("；".join(errs))
    return {"name": name, "ip": ip, "serial": serial, "access_code": code, "poll_interval": poll}


def normalize_printer(raw: dict, default_poll: int = 15) -> dict | None:
    """从 config.json 读取的一条打印机记录做规范化；缺少关键字段返回 None。"""
    if not isinstance(raw, dict):
        return None
    ip = str(raw.get("ip") or "").strip()
    serial = str(raw.get("serial") or "").strip()
    code = str(raw.get("access_code") or "").strip()
    if not ip or not serial:
        return None
    pid = str(raw.get("id") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_\-]{1,40}", pid):
        pid = "p-" + uuid.uuid4().hex[:8]
    try:
        poll = int(raw.get("poll_interval") or default_poll)
    except (TypeError, ValueError):
        poll = default_poll
    poll = min(max(poll, 5), 300)
    name = re.sub(r"[\x00-\x1f\x7f]", "", str(raw.get("name") or "")).strip()[:MAX_PRINTER_NAME]
    return {
        "id": pid, "name": name, "ip": ip, "serial": serial, "access_code": code,
        "model": str(raw.get("model") or "").strip()[:16], "poll_interval": poll,
    }


class PrinterRuntime:
    """一台打印机的运行时资源。"""

    def __init__(self, manager: "PrinterManager", pcfg: dict, eff_cfg: dict, demo: bool = False):
        self.manager = manager
        self.pcfg = dict(pcfg)
        self.pid = pcfg["id"]
        self.cfg = eff_cfg
        self.demo = demo
        self.stopped = threading.Event()
        self.homed = False              # 本程序成功下发过“回零 + 停靠”且期间没有打印 / 重连：才允许移动轴
        self.pos = None                 # 估算的机器绝对坐标（mm，Z 为距热床高度）；仅 homed 时可信
        self._move_info = None          # 最近一次 move 的实际执行信息（截断 / 实际距离），供响应返回
        self.monitor = Monitor(
            manager.store, eff_cfg, self.pid, name=pcfg.get("name", ""),
            model_code=pcfg.get("model", ""), on_model=manager._on_model,
            on_active=self._on_printer_active,
        )
        self.engine = AlertEngine(manager.store, eff_cfg, self.pid, title_fn=self.monitor.display_title)
        self.monitor.alerts = self.engine
        self.link: PrinterLink | None = None
        self.sim: DemoSimulator | None = None
        self.cmd_lock = threading.Lock()   # 同一台打印机的控制指令串行下发

    def _on_link_connected(self) -> None:
        # 连接重建后不假定轴位置：需重新回零（同时重建软限位基准）
        self.homed = False
        self.pos = None

    def _on_printer_active(self) -> None:
        # 打印机开始打印 / 准备（任务会自行移动各轴）→ 位置估算失效，打印结束后需重新回零
        self.homed = False
        self.pos = None

    def start(self) -> None:
        if self.demo:
            self.sim = DemoSimulator(self.monitor, self.manager.store, self.pid, int(self.pcfg.get("demo_variant", 0)))
            self.sim.start()
        else:
            self.link = PrinterLink(self.cfg, self.monitor, self.pid)
            self.link.on_connected = self._on_link_connected
            self.link.start()

    def stop(self) -> None:
        self.stopped.set()
        if self.link is not None:
            try:
                self.link.stop()
            except Exception:  # noqa: BLE001
                pass
        if self.sim is not None:
            try:
                self.sim.stop()
            except Exception:  # noqa: BLE001
                pass


class PrinterManager:
    """多打印机管理：读写 config.json 的 printers 列表，启停每台打印机的采集与告警。"""

    def __init__(self, store: Store, cfg: dict, config_path: Path, demo: bool = False):
        self.store = store
        self.cfg = cfg
        self.config_path = config_path
        self.demo = demo
        self.lock = threading.RLock()
        self.runtimes: dict[str, PrinterRuntime] = {}
        self._printers: list[dict] = []     # 顺序与 config.json printers 一致（演示模式为内存列表）
        self._watch_stop = threading.Event()
        self.retention_days = max(0, int(cfg.get("retention_days") or 0))
        self._last_prune = 0.0

    # -- 配置生效值 -----------------------------------------------------------
    def eff_cfg(self, pcfg: dict) -> dict:
        poll = pcfg.get("poll_interval", self.cfg.get("poll_interval", 15))
        return {
            "ip": pcfg.get("ip", ""),
            "serial": pcfg.get("serial", ""),
            "access_code": pcfg.get("access_code", ""),
            "poll_interval": max(5, int(poll or 15)),
            "store_interval": int(self.cfg.get("store_interval", 30)),
            "alerts": self.cfg.get("alerts") or {},
            "thermo": self.cfg.get("thermo") or {},
        }

    def _save_locked(self) -> None:
        if self.demo:
            return
        save_printers(self.config_path, self._printers)

    # -- 启动 / 停止 ----------------------------------------------------------
    def start_all(self) -> None:
        with self.lock:
            if self.demo:
                for i, dp in enumerate(DEMO_PRINTERS):
                    p = {"id": dp["id"], "name": dp["name"], "ip": dp["ip"], "serial": dp["serial"],
                         "access_code": "", "model": dp["model"], "poll_interval": 5, "demo_variant": i}
                    self._printers.append(p)
                    self.runtimes[p["id"]] = PrinterRuntime(self, p, self.eff_cfg(p), demo=True)
            else:
                for item in self.cfg.get("printers", []):
                    p = dict(item)
                    self._printers.append(p)
                    self.runtimes[p["id"]] = PrinterRuntime(self, p, self.eff_cfg(p), demo=False)
            for rt in self.runtimes.values():
                rt.start()
        threading.Thread(target=self._watch_loop, name="alert-watchdog", daemon=True).start()

    def stop_all(self) -> None:
        self._watch_stop.set()
        with self.lock:
            rts = list(self.runtimes.values())
            self.runtimes.clear()
        for rt in rts:
            rt.stop()

    def _maybe_prune(self, now: int) -> None:
        """保留期清理：retention_days > 0 时每半小时检查一次（首次检查在启动后几秒内）。"""
        if self.retention_days <= 0:
            return
        if now - self._last_prune < 1800:
            return
        self._last_prune = now
        try:
            n = self.store.prune_before(now - self.retention_days * 86400)
        except Exception as exc:  # noqa: BLE001
            log(f"清理过期历史数据失败：{exc}")
            return
        total = sum(n.values())
        if total:
            log(f"已清理 {self.retention_days} 天前的历史数据：采样 {n['readings']} 条、"
                f"已恢复告警 {n['alerts']} 条、操作日志 {n['operations']} 条。")

    def _watch_loop(self) -> None:
        while not self._watch_stop.wait(5):
            now = int(time.time())
            self._maybe_prune(now)
            with self.lock:
                rts = list(self.runtimes.values())
            for rt in rts:
                if rt.stopped.is_set():
                    continue
                try:
                    rt.engine.watchdog(rt.monitor, now)
                except Exception as exc:  # noqa: BLE001
                    log(f"告警看门狗异常：{exc}")

    # -- 回调：实时识别到型号后写回配置 --------------------------------------
    def _on_model(self, pid: str, code: str) -> None:
        if self.demo:
            return
        with self.lock:
            p = self._find_locked(pid)
            if p is None or p.get("model") == code:
                return
            p["model"] = code
            try:
                self._save_locked()
            except Exception as exc:  # noqa: BLE001
                log(f"保存打印机型号失败：{exc}")

    # -- 查询 ---------------------------------------------------------------
    def _find_locked(self, pid: str) -> dict | None:
        for p in self._printers:
            if p["id"] == pid:
                return p
        return None

    def get_printer(self, pid: str) -> dict | None:
        with self.lock:
            p = self._find_locked(pid)
            return dict(p) if p else None

    def resolve(self, pid: str | None) -> PrinterRuntime | None:
        with self.lock:
            if pid:
                return self.runtimes.get(pid)
            for p in self._printers:
                rt = self.runtimes.get(p["id"])
                if rt is not None:
                    return rt
            return None

    def _public_locked(self, p: dict) -> dict:
        rt = self.runtimes.get(p["id"])
        if rt is not None:
            with rt.monitor.lock:
                name = rt.monitor.name
                model_code = rt.monitor.model_code
                status = rt.monitor.status
                error = rt.monitor.error
            is_demo = rt.demo
        else:
            name = p.get("name", "")
            model_code = p.get("model", "")
            status = "stopped"
            error = None
            is_demo = self.demo
        return {
            "id": p["id"],
            "name": name,
            "title": printer_title(name, model_code, p.get("serial", "")),
            "model_code": model_code,
            "model_name": model_name(model_code, p.get("serial", "")),
            "ip": p.get("ip", ""),
            "serial": p.get("serial", ""),
            "poll_interval": p.get("poll_interval", self.cfg.get("poll_interval", 15)),
            "has_access_code": bool(p.get("access_code")),
            "status": status,
            "connected": status == "connected",
            "error": error,
            "demo": bool(is_demo),
        }

    def list_public(self) -> list[dict]:
        with self.lock:
            return [self._public_locked(p) for p in self._printers]

    def known_printers(self) -> list[dict]:
        """已配置打印机的原始信息（扫描结果里用来标记“已添加”并补全型号/序列号）。"""
        with self.lock:
            return [dict(p) for p in self._printers]

    # -- 控制功能（默认关闭；指令只在 control.enabled 为真时下发）---------------
    def control_limits(self) -> tuple[float, float]:
        c = self.cfg.get("control") or {}
        return float(c.get("max_nozzle", 300.0)), float(c.get("max_bed", 100.0))

    def control_enabled(self) -> bool:
        return bool((self.cfg.get("control") or {}).get("enabled"))

    def set_control_enabled(self, enabled: bool) -> bool:
        if self.demo:
            raise ValueError("演示模式不支持控制功能；正式运行（Windows 双击 start.bat，Linux 运行 start.sh 或已安装的系统服务）后可在控制页开启。")
        changed = False
        with self.lock:
            ctl = self.cfg.setdefault("control", copy.deepcopy(DEFAULT_CONTROL_CONFIG))
            prev = bool(ctl.get("enabled"))
            ctl["enabled"] = bool(enabled)
            changed = prev != ctl["enabled"]
            try:
                save_printers(self.config_path, self._printers, control=ctl)
            except Exception:
                ctl["enabled"] = prev
                raise
            pids = [p["id"] for p in self._printers]
        log("控制功能已" + ("开启（可在「控制」页下发指令）" if enabled else "关闭（控制指令一律拒绝）"))
        if changed:
            summary = "开启控制功能（允许在控制页下发指令）" if enabled else "关闭控制功能（控制指令一律拒绝）"
            for pid in pids:
                self._log_operation(pid, "system", "control_on" if enabled else "control_off", summary)
        return ctl["enabled"]

    # -- 操作日志写入（旁路：失败只记启动日志，不影响主流程）--------------------
    def _log_operation(self, pid: str | None, category: str, action: str, summary: str,
                       ok: bool = True, detail: str = "", code: str = "", merge_window: int = 0) -> None:
        if self.demo or not pid:
            return
        try:
            self.store.add_operation(pid, int(time.time()), category, action, summary, ok=ok,
                                     detail=detail, code=code, merge_window=merge_window)
        except Exception as exc:  # noqa: BLE001
            log(f"写操作日志失败（忽略）：{exc}")

    def _control_target(self, pid: str | None) -> str | None:
        """控制失败时要记到哪台打印机的日志：已显式指定就用它，否则用默认解析出的那台。"""
        if self.demo:
            return None
        rt = self.resolve(pid)
        if rt is None or rt.demo:
            return None
        return rt.pid

    def control_info(self, pid: str | None) -> dict:
        """控制页所需的静态信息：开关状态、限值、已回零、该机型可调风扇。"""
        max_nz, max_bed = self.control_limits()
        out: dict = {
            "enabled": self.control_enabled(), "demo": bool(self.demo), "no_printers": False,
            "limits": {"max_nozzle": max_nz, "max_bed": max_bed},
            "fans": [], "homed": False, "printer_id": None, "controllable": not self.demo,
        }
        rt = self.resolve(pid)
        if rt is None:
            if pid:
                raise KeyError("打印机不存在（可能已被删除）")
            out["no_printers"] = True
            return out
        with rt.monitor.lock:
            mcode = rt.monitor.model_code
            serial = rt.monitor.serial
        lim = axis_limits(mcode, serial)
        out.update(
            printer_id=rt.pid,
            demo=bool(self.demo or rt.demo),
            controllable=bool(not (self.demo or rt.demo)),
            homed=bool(rt.homed and not rt.demo),
            fans=control_fans(mcode, serial),
            model_name=model_name(mcode, serial),
            axis_box={k: lim[k] for k in ("x", "y", "z")},
            pos=(dict(rt.pos) if (rt.homed and rt.pos and not rt.demo) else None),
        )
        return out

    @staticmethod
    def _axis_limit_error(axis: str, dist: float, cur: float, lo: float, hi: float) -> None:
        """已到软限位时给出明确提示（409 at_limit）。"""
        nm, end_pos, end_neg, dir_pos, dir_neg = {
            "x": ("X", "右端", "左端", "向右", "向左"),
            "y": ("Y", "后端", "前端", "向后", "向前"),
            "z": ("Z", "上端", "下端", "上升", "下降"),
        }[axis]
        end = end_pos if dist > 0 else end_neg
        d = dir_pos if dist > 0 else dir_neg
        pos_txt = f"喷嘴距热床 {cur:.1f} mm" if axis == "z" else f"当前位置 {cur:.1f} mm"
        raise ControlError(
            "at_limit",
            f"{nm} 轴已到{end}软限位（{pos_txt}，允许范围 {lo:g}–{hi:g} mm），不能再{d}。请反方向移动，或重新回零。",
            409,
        )

    @staticmethod
    def _need_idle(st, st_zh: str, what: str) -> None:
        if st is None:
            raise ControlError("unknown_state", "还没有收到打印机状态，请稍候再试。", 409)
        if st in ACTIVE_STATES:
            raise ControlError("busy", f"打印机正在打印（{st_zh}），为避免干扰当前任务，打印期间不能{what}。", 409)
        if st not in IDLE_STATES:
            raise ControlError("bad_state", f"当前状态（{st_zh}）不支持{what}。", 409)

    def _build_command(self, rt: PrinterRuntime, action: str, data: dict, snap: dict, st, st_zh: str):
        """校验参数与当前状态，返回 (block, cmd, 描述, 成功后的回调)。"""
        if action in ("pause", "resume", "stop"):
            if action == "pause":
                if st != "RUNNING":
                    raise ControlError("bad_state", f"当前不在打印中（{st_zh}），只有正在打印时才能暂停。", 409)
                return "print", {"command": "pause", "param": ""}, "暂停打印", None
            if action == "resume":
                if st != "PAUSE":
                    raise ControlError("bad_state", f"当前没有已暂停的打印任务（{st_zh}），无法继续。", 409)
                return "print", {"command": "resume", "param": ""}, "继续打印", None
            if st not in ("RUNNING", "PAUSE"):
                raise ControlError("bad_state", f"当前没有正在打印或已暂停的任务（{st_zh}），无法停止。", 409)
            return "print", {"command": "stop", "param": ""}, "停止打印", None

        if action == "speed":
            try:
                level = int(data.get("level"))
            except (TypeError, ValueError):
                level = 0
            if level not in CONTROL_SPEED_ZH:
                raise ControlError("bad_param", "速度档位只能是 1（静音）到 4（狂暴）。", 400)
            return "print", {"command": "print_speed", "param": str(level)}, f"速度档位 → {CONTROL_SPEED_ZH[level]}", None

        if action == "light":
            on = data.get("on")
            if isinstance(on, str):
                on = on.strip().lower() in ("1", "true", "on", "yes")
            if not isinstance(on, bool):
                raise ControlError("bad_param", "灯光参数不正确（需要 on: true / false）。", 400)
            node = "chamber_light"
            lights = [x for x in (snap.get("lights") or []) if isinstance(x, dict) and x.get("node")]
            if lights:
                pick = next((x for x in lights if x.get("node") == "chamber_light"), lights[0])
                node = str(pick.get("node"))
            cmd = {"command": "ledctrl", "led_node": node, "led_mode": "on" if on else "off",
                   "led_on_time": 500, "led_off_time": 500, "loop_times": 1, "interval_time": 1000}
            return "system", cmd, f"机箱灯 → {'开' if on else '关'}", None

        if action == "option":
            key = str(data.get("key") or "")
            if key not in CONTROL_OPTION_KEYS:
                raise ControlError("bad_param", "不支持的打印机选项。", 400)
            val = data.get("value")
            if isinstance(val, str):
                val = val.strip().lower() in ("1", "true", "on", "yes")
            if not isinstance(val, bool):
                raise ControlError("bad_param", "选项值只能是开或关。", 400)
            return "print", {"command": "print_option", key: val}, f"选项「{CONTROL_OPTION_ZH[key]}」→ {'开' if val else '关'}", None

        if action == "temp":
            self._need_idle(st, st_zh, "手动设定温度")
            max_nz, max_bed = self.control_limits()
            lines, desc = [], []
            if data.get("nozzle") not in (None, ""):
                nz = _to_num(data.get("nozzle"))
                if nz is None or nz < 0 or nz > max_nz:
                    raise ControlError("bad_param", f"喷嘴目标温度需在 0–{max_nz:g} ℃ 之间（0 表示关闭加热）。", 400)
                nz = int(round(nz))
                lines.append(f"M104 S{nz}")
                desc.append(f"喷嘴 {nz} ℃" if nz > 0 else "喷嘴关闭加热")
            if data.get("bed") not in (None, ""):
                bd = _to_num(data.get("bed"))
                if bd is None or bd < 0 or bd > max_bed:
                    raise ControlError("bad_param", f"热床目标温度需在 0–{max_bed:g} ℃ 之间（0 表示关闭加热）。", 400)
                bd = int(round(bd))
                lines.append(f"M140 S{bd}")
                desc.append(f"热床 {bd} ℃" if bd > 0 else "热床关闭加热")
            if not lines:
                raise ControlError("bad_param", "请填写喷嘴或热床的目标温度。", 400)
            return "print", {"command": "gcode_line", "param": "\n".join(lines)}, "设定温度：" + "、".join(desc), None

        if action == "fan":
            self._need_idle(st, st_zh, "手动调节风扇")
            with rt.monitor.lock:
                mcode, serial = rt.monitor.model_code, rt.monitor.serial
            fans = control_fans(mcode, serial)
            lines, desc = [], []
            for key in ("part", "aux", "chamber"):
                if data.get(key) in (None, ""):
                    continue
                pin, label = CONTROL_FAN_PINS[key]
                if key not in fans:
                    raise ControlError("bad_param", f"当前机型（{model_name(mcode, serial) or '未知型号'}）没有可调速的{label}。", 400)
                pct = _to_num(data.get(key))
                if pct is None or pct < 0 or pct > 100:
                    raise ControlError("bad_param", f"{label}转速需在 0–100% 之间。", 400)
                pct = int(round(pct))
                lines.append(f"M106 {pin} S{int(round(pct * 255 / 100))}")
                desc.append(f"{label} {pct}%")
            if not lines:
                raise ControlError("bad_param", "请填写至少一个风扇的转速。", 400)
            return "print", {"command": "gcode_line", "param": "\n".join(lines)}, "调节风扇：" + "、".join(desc), None

        if action == "home":
            self._need_idle(st, st_zh, "回零")
            with rt.monitor.lock:
                mcode, serial = rt.monitor.model_code, rt.monitor.serial
            px, py, pz = axis_limits(mcode, serial)["park"]
            # 回零后再先（抬）降到已知高度、停到热床中央：X/Y 有净空，同时让本程序从一个确定的
            # 机器坐标（热床中心、距热床 pz mm）开始跟踪位置并执行软限位
            g = f"G28\nG90\nG1 Z{pz:g} F600\nG1 X{px:g} Y{py:g} F6000"

            def after_home() -> None:
                rt.homed = True
                rt.pos = {"x": px, "y": py, "z": pz}

            return "print", {"command": "gcode_line", "param": g}, \
                f"回零（G28）并停到热床中央上方（X{px:g} Y{py:g} Z{pz:g}）", after_home

        if action == "move":
            axis = str(data.get("axis") or "").strip().lower()
            if axis not in ("x", "y", "z", "e"):
                raise ControlError("bad_param", "移动轴只能是 X / Y / Z / E。", 400)
            dist = _to_num(data.get("distance"))
            if dist is None or abs(dist) < 1e-6:
                raise ControlError("bad_param", "请输入不为 0 的移动距离（mm）。", 400)
            dist = round(dist, 2)
            if axis == "z":
                if dist > 30.0 or dist < -5.0:
                    raise ControlError("bad_param", "Z 轴单次移动限制：上升不超过 30 mm，下降不超过 5 mm。", 400)
            elif abs(dist) > {"x": 30.0, "y": 30.0, "e": 20.0}[axis]:
                raise ControlError("bad_param", f"{axis.upper()} 轴单次移动不超过 {'20' if axis == 'e' else '30'} mm。", 400)
            self._need_idle(st, st_zh, "移动轴")
            if not rt.homed:
                raise ControlError("not_homed", "请先点「回零」（G28），确认运动轴已归零后再移动。", 409)
            feed = 300
            if axis == "e":
                nz_t = _to_num(snap.get("nozzle"))
                if nz_t is None or nz_t < EXTRUDE_MIN_TEMP:
                    cur = f"{nz_t:.0f} ℃" if nz_t is not None else "未知"
                    raise ControlError("cold_extruder", f"喷头温度不足 {EXTRUDE_MIN_TEMP:.0f} ℃（当前 {cur}），不能挤出或回抽；请先把喷嘴加热到 {EXTRUDE_MIN_TEMP:.0f} ℃ 以上。", 409)
            else:
                feed = 3000
            try:
                feed = int(data.get("feed") or feed)
            except (TypeError, ValueError):
                pass
            feed = min(max(feed, 60), 6000)

            # 软限位（X / Y / Z）：按“回零停靠点 + 每次成功移动”估算当前位置，越界前截断或拒绝。
            # 目的：不再让轴顶到机械限位后电机继续堵转（会发出巨响并损伤电机 / 同步带）。
            orig_dist = dist
            new_pos = None
            clamped = False
            if axis in ("x", "y", "z"):
                if rt.pos is None:
                    raise ControlError("no_pos", "运动轴位置未知（可能在打印机屏幕 / 其它软件里移动过，或刚打印过）：请重新点「回零」（G28）后再移动。", 409)
                with rt.monitor.lock:
                    mcode, serial = rt.monitor.model_code, rt.monitor.serial
                lim = axis_limits(mcode, serial)
                lo, hi = lim[axis]
                cur = float(rt.pos.get(axis, 0.0))
                target = cur + dist
                if target < lo - 1e-9 or target > hi + 1e-9:
                    allowed = round(max(0.0, (hi - cur) if dist > 0 else (cur - lo)), 2)
                    if allowed < 0.05:
                        self._axis_limit_error(axis, dist, cur, lo, hi)
                    dist = allowed if dist > 0 else -allowed
                    clamped = True
                new_pos = dict(rt.pos)
                new_pos[axis] = round(cur + dist, 2)
            g = f"G91\nG1 {axis.upper()}{dist:g} F{feed}\nG90"
            if axis == "e":
                what = f"{'挤出' if dist > 0 else '回抽'} {abs(dist):g} mm"
            else:
                what = f"{axis.upper()} 轴{'正转' if dist > 0 else '反转'} {abs(dist):g} mm"
                if clamped:
                    what += f"（软限位截断，请求 {abs(orig_dist):g} mm）"

            def after_move() -> None:
                if new_pos is not None:
                    rt.pos = new_pos
                    rt._move_info = {"clamped": clamped, "requested": orig_dist, "moved": dist}

            return "print", {"command": "gcode_line", "param": g}, what, (after_move if new_pos is not None else None)

        raise ControlError("bad_action", "不支持的控制动作。", 400)

    def control(self, pid: str | None, action: str, data: dict) -> dict:
        """下发一条控制指令并等待打印机回执；失败时把原因写入该打印机操作日志后原样抛出。"""
        action_s = str(action or "").strip()
        data = data if isinstance(data, dict) else {}
        quiet = bool(data.get("quiet")) and action_s == "move"
        try:
            return self._control_impl(pid, action_s, data)
        except ControlError as exc:
            target = self._control_target(pid)
            if target:
                label = control_action_label(action_s, data)
                self._log_operation(
                    target, "control", "jog" if quiet else action_s, label, ok=False,
                    detail=exc.message, code=exc.code,
                    merge_window=(OPS_JOG_MERGE_GAP if quiet else 15),
                )
            raise

    def _record_control_success(self, rt: PrinterRuntime, action: str, data: dict, desc: str,
                                quiet: bool, resp_info: dict | None) -> None:
        """控制成功后的操作日志：普通指令逐条记录；按住连续移动按轴 / 方向 / 时间窗合并。"""
        if self.demo or rt.demo:
            return
        try:
            ax = str(data.get("axis") or "").strip().lower()
            if quiet and action == "move" and ax in ("x", "y", "z"):
                moved = float(resp_info.get("moved") or 0.0) if resp_info else 0.0
                if moved:
                    self.store.add_jog_operation(rt.pid, int(time.time()), ax, moved,
                                                 bool(resp_info.get("clamped")))
                return
            self.store.add_operation(rt.pid, int(time.time()), "control", action, desc)
        except Exception as exc:  # noqa: BLE001
            log(f"写操作日志失败（忽略）：{exc}")

    def _control_impl(self, pid: str | None, action: str, data: dict) -> dict:
        """下发一条控制指令并等待打印机回执；任何校验不通过都抛 ControlError。"""
        if self.demo:
            raise ControlError("demo", "演示模式不支持控制功能；正式运行（Windows 双击 start.bat，Linux 运行 start.sh 或已安装的系统服务）后可用。", 400)
        if not self.control_enabled():
            raise ControlError("control_disabled", "控制功能未开启：请先到「控制」页面开启控制。", 403)
        rt = self.resolve(pid)
        if rt is None:
            if pid:
                raise KeyError("打印机不存在（可能已被删除）")
            raise ControlError("no_printers", "还没有添加打印机，无法下发控制指令。", 400)
        if rt.demo or rt.link is None:
            raise ControlError("demo", "演示数据不支持控制。", 400)
        action = str(action or "").strip()
        # quiet=True（仅 move）：按住连续移动时每秒会发多步，成功路径不逐条写启动日志，失败仍记录
        quiet = bool(data.get("quiet")) and action == "move"
        with rt.cmd_lock:
            with rt.monitor.lock:
                status = rt.monitor.status
                snap = copy.deepcopy(rt.monitor.latest)
            # 正在内部换连接时不能直接判“未连接”：send_command 会先等新连接就绪（约 0.9 秒）再下发，
            # 否则按住方向键期间每隔十来步就会撞上换连接窗口而误报未连接、移动中断
            if status != "connected" or not rt.link.ready_or_refreshing():
                raise ControlError("not_connected", "打印机当前未连接，无法下发控制指令；请确认打印机开机并与这台电脑在同一局域网。", 409)
            st = snap.get("gcode_state")
            st_zh = GCODE_STATE_ZH.get(st or "", st or "未知")
            rt._move_info = None
            block, cmd, desc, after = self._build_command(rt, action, data, snap, st, st_zh)
            title = rt.monitor.display_title()
            if not quiet:
                log(f"控制：{title} → {desc} …")
            echo = rt.link.send_command(block, cmd, is_jog=quiet)
            if echo is None:
                raise ControlError("timeout", "打印机没有响应（等待回执超时）：请确认打印机在线、处于「仅局域网模式」，稍后重试。", 504)
            result = str(echo.get("result") or "").strip()
            reason = str(echo.get("reason") or "").strip()
            if result.lower() != "success":
                msg = f"打印机拒绝执行（{result or '未知'}）"
                if reason and reason.lower() not in ("success", result.lower()):
                    msg += f"：{reason}"
                log(f"控制：{desc} → 失败（{result} / {reason}）")
                raise ControlError("rejected", msg, 502)
            if after is not None:
                try:
                    after()
                except Exception:  # noqa: BLE001
                    pass
            # 在锁内取走结果（位置 / 实际移动量 / 是否触到软限位），避免与下一条指令竞争
            resp_pos = ({k: round(float(rt.pos.get(k, 0.0)), 2) for k in ("x", "y", "z")}
                        if (rt.pos is not None and action in ("home", "move")) else None)
            resp_info = dict(rt._move_info) if (action == "move" and rt._move_info) else None
            rt._move_info = None
        if not quiet:
            log(f"控制：{desc} → 成功")
        resp = {"ok": True, "action": action, "result": result, "echo": echo}
        if resp_pos is not None:
            resp["pos"] = resp_pos
        if resp_info is not None:
            resp["clamped"] = bool(resp_info.get("clamped"))
            resp["requested"] = resp_info.get("requested")
            resp["moved"] = resp_info.get("moved")
        self._record_control_success(rt, action, data, desc, quiet, resp_info)
        return resp

    # -- 增 / 改 / 删 --------------------------------------------------------
    def add(self, data: dict) -> tuple[dict, list[dict]]:
        if self.demo:
            raise ValueError("演示模式仅用于预览，不会保存打印机；正式运行（start.bat / start.sh 或系统服务）后即可在页面添加。")
        fields = clean_printer_input(data, default_poll=int(self.cfg.get("poll_interval", 15)))
        with self.lock:
            if any(p.get("serial", "").lower() == fields["serial"].lower() for p in self._printers):
                raise ValueError("这台打印机（序列号）已经添加过了，直接到列表里选中它即可")
            first = len(self._printers) == 0
            pid = "p-" + uuid.uuid4().hex[:8]
            p = {"id": pid, **fields, "model": ""}
            self._printers.append(p)
            try:
                self._save_locked()
            except Exception:
                self._printers.remove(p)
                raise
            if first:
                try:
                    self.store.adopt_orphans(pid)   # 旧版单机库遗留的历史数据交给第一台打印机
                except Exception as exc:  # noqa: BLE001
                    log(f"历史数据归属失败（忽略）：{exc}")
            rt = PrinterRuntime(self, p, self.eff_cfg(p), demo=False)
            self.runtimes[pid] = rt
            rt.start()
            pub = self._public_locked(p)
            plist = [self._public_locked(x) for x in self._printers]
        log(f"已添加打印机「{pub['title']}」（{p['ip']} / {p['serial'][:6]}…）并开始连接。")
        self._log_operation(pid, "printer", "add", f"添加打印机「{pub['title']}」（{pub['ip']}）")
        return pub, plist

    def update(self, pid: str, data: dict) -> tuple[dict, list[dict]]:
        if self.demo:
            raise ValueError("演示模式仅用于预览，不会保存打印机；正式运行（start.bat / start.sh 或系统服务）后可修改。")
        with self.lock:
            p = self._find_locked(pid)
            if p is None:
                raise KeyError("打印机不存在（可能已被删除）")
            fields = clean_printer_input(data, existing=p, default_poll=int(self.cfg.get("poll_interval", 15)))
            for other in self._printers:
                if other["id"] != pid and other.get("serial", "").lower() == fields["serial"].lower():
                    raise ValueError("这台打印机（序列号）已经添加过了")
            changed = {k: fields[k] for k in ("ip", "serial", "access_code", "poll_interval") if fields[k] != p.get(k)}
            conn_changed = bool(changed)
            backup = dict(p)
            edits = []
            if fields["name"] != backup.get("name", ""):
                edits.append("名称")
            if fields["ip"] != backup.get("ip", ""):
                edits.append("IP")
            if fields["serial"] != backup.get("serial", ""):
                edits.append("序列号")
            if fields["access_code"] != backup.get("access_code", ""):
                edits.append("访问码")
            if fields["poll_interval"] != backup.get("poll_interval"):
                edits.append("轮询间隔")
            p.update(fields)
            if conn_changed:
                p["model"] = ""
            try:
                self._save_locked()
            except Exception:
                p.clear()
                p.update(backup)
                raise
            if conn_changed:
                old_rt = self.runtimes.pop(pid, None)
                if old_rt is not None:
                    old_rt.stop()
                rt = PrinterRuntime(self, p, self.eff_cfg(p), demo=False)
                self.runtimes[pid] = rt
                rt.start()
                log(f"打印机「{printer_title(p['name'], p.get('model', ''), p.get('serial', ''))}」连接信息已更新，正在重新连接。")
            else:
                rt = self.runtimes.get(pid)
                if rt is not None:
                    rt.monitor.set_name(p["name"])
                log(f"已更新打印机名称：「{self._public_locked(p)['title']}」")
            pub = self._public_locked(p)
            plist = [self._public_locked(x) for x in self._printers]
        if edits:
            self._log_operation(pid, "printer", "update", "修改打印机设置：" + "、".join(edits))
        return pub, plist

    def remove(self, pid: str, purge: bool = False) -> list[dict]:
        if self.demo:
            raise ValueError("演示模式仅用于预览，不会删除打印机。")
        with self.lock:
            p = self._find_locked(pid)
            if p is None:
                raise KeyError("打印机不存在（可能已被删除）")
            idx = self._printers.index(p)
            self._printers.remove(p)
            try:
                self._save_locked()
            except Exception:
                self._printers.insert(idx, p)
                raise
            rt = self.runtimes.pop(pid, None)
            if rt is not None:
                rt.stop()
            if purge:
                self.store.purge_printer(pid)
            plist = [self._public_locked(x) for x in self._printers]
        log(f"已删除打印机「{printer_title(p.get('name', ''), p.get('model', ''), p.get('serial', ''))}」" + ("，并清除其历史数据。" if purge else "（历史数据保留在数据库中）。"))
        if not purge:
            self._log_operation(pid, "printer", "remove",
                                f"删除打印机「{printer_title(p.get('name', ''), p.get('model', ''), p.get('serial', ''))}」（历史数据保留）")
        return plist


# ----------------------------------------------------------------------------
# 存储卡（SD 卡）只读浏览 / 下载：局域网模式下直连打印机 FTPS（隐式 TLS，端口 990）
# 拓竹在仅局域网模式下屏蔽了 Bambu Studio / Handy 的存储卡页面，但打印机本身仍开着
# FTPS（用户名 bblp，密码 = 访问码），根目录 `/` 就是存储卡内容（cache / model / timelapse…）。
# 这里只做两件事：列目录、下载文件；不提供上传 / 删除 / 直接打印。
# ----------------------------------------------------------------------------
SDCARD_DEFAULT_PORT = 990
SDCARD_TIMEOUT = 10.0          # 连接 / 命令超时（秒）
SDCARD_MAX_ENTRIES = 500       # 单次列目录最多返回的条目数（超出提示 truncated）


class SdCardError(Exception):
    """存储卡读取失败：带可直接展示给用户的中文说明与错误码。"""

    def __init__(self, message: str, code: str = "sdcard_error", status: int = 502):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status


class _ImplicitFTPS(ftplib.FTP_TLS):
    """打印机 FTPS 是隐式 TLS（连接建立即握手，不发 AUTH TLS），ftplib 默认是显式，这里补上。"""

    def connect(self, host="", port=SDCARD_DEFAULT_PORT, timeout=SDCARD_TIMEOUT, source_address=None):
        self.host, self.port, self.timeout = host, port, timeout
        self.sock = socket.create_connection((host, port), timeout, source_address)
        self.sock = self.context.wrap_socket(self.sock, server_hostname=host)
        self.af = self.sock.family
        self.file = self.sock.makefile("r", encoding=self.encoding)
        self.welcome = self.getresp()
        return self.welcome

    def auth(self):  # 隐式 TLS 已完成握手，登录时不再发 AUTH TLS
        return


def _sdcard_ftp_msg(exc: Exception) -> str:
    msg = str(exc)
    msg = re.sub(r"^\d{3}\s*", "", msg).strip()
    return msg or "打印机返回错误"


def _sdcard_creds(rt: "PrinterRuntime") -> tuple[str, str]:
    if rt.demo:
        raise SdCardError("演示模式不连接真实打印机，无法浏览存储卡。", "demo", 400)
    p = rt.pcfg
    ip = str(p.get("ip") or "").strip()
    code = str(p.get("access_code") or "").strip()
    if not ip:
        raise SdCardError("这台打印机没有填写 IP 地址，无法连接存储卡服务。", "no_credentials", 400)
    if not code:
        raise SdCardError("这台打印机没有填写访问码，无法登录存储卡服务（访问码见打印机「设置 → 仅局域网」）。", "no_credentials", 400)
    return ip, code


@contextlib.contextmanager
def _sdcard_session(rt: "PrinterRuntime"):
    """建立到打印机 FTPS 的短连接；把底层异常统一转成带中文说明的 SdCardError。"""
    ip, code = _sdcard_creds(rt)
    f = _ImplicitFTPS(context=ssl._create_unverified_context(), encoding="utf-8", timeout=SDCARD_TIMEOUT)
    try:
        try:
            f.connect(host=ip, port=SDCARD_DEFAULT_PORT, timeout=SDCARD_TIMEOUT)
            f.login("bblp", code)
            f.prot_p()
        except ftplib.error_perm as exc:
            if str(exc).startswith("530"):
                raise SdCardError("存储卡登录被拒绝：访问码不正确（请在打印机「设置 → 仅局域网」核对访问码，并在本程序的管理里更新）。",
                                  "auth_failed", 502) from exc
            raise SdCardError("打印机存储卡服务返回错误：" + _sdcard_ftp_msg(exc), "ftp_error", 502) from exc
        except (socket.timeout, TimeoutError) as exc:
            raise SdCardError("连接打印机存储卡服务超时（FTPS 990）。请确认打印机已开机、与电脑在同一局域网。",
                              "ftp_timeout", 504) from exc
        except ssl.SSLError as exc:
            raise SdCardError("与打印机的加密连接失败（FTPS 990）：" + str(exc), "ftp_tls", 502) from exc
        except OSError as exc:
            detail = (exc.strerror or str(exc)).strip().rstrip("。.")
            raise SdCardError("连接不到打印机的存储卡服务（FTPS 990）：" + detail +
                              "。请确认打印机已开机并在同一局域网。", "ftp_unreachable", 502) from exc
        yield f
    finally:
        with contextlib.suppress(Exception):
            f.close()


def _sdcard_clean_path(raw: str) -> list[str]:
    """把前端传来的相对路径拆成安全的分段；拒绝 `..` 与空字节，允许中文与空格。"""
    raw = (raw or "").replace("\\", "/")
    if "\x00" in raw:
        raise SdCardError("路径不合法。", "bad_path", 400)
    parts: list[str] = []
    for seg in raw.split("/"):
        if seg in ("", "."):
            continue
        if seg == ".." or len(seg) > 200:
            raise SdCardError("路径不合法。", "bad_path", 400)
        parts.append(seg)
    if len(parts) > 12 or len("/".join(parts)) > 600:
        raise SdCardError("路径过深。", "bad_path", 400)
    return parts


_MONTHS = {m: i + 1 for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])}
_LIST_LINE_RE = re.compile(
    r"^([d\-l])[^\s]{9}\s+\d+\s+\S+\s+\S+\s+(\d+)\s+([A-Za-z]{3})\s+(\d{1,2})\s+(\S+)\s+(.+?)\s*$")


def _sdcard_parse_list_line(line: str) -> dict | None:
    """解析 Unix 风格 LIST 行：`drw-rw-rw- 1 root root 0 Mar 17 2026 cache`（文件名可含空格 / 中文）。"""
    m = _LIST_LINE_RE.match(line)
    if not m:
        return None
    kind, size_s, mon_s, day_s, year_s, name = m.groups()
    name = name.strip()
    if not name or name in (".", "..") or "/" in name or "\x00" in name:
        return None
    if kind == "l":  # 不展示符号链接（打印机里是系统内部链接）
        return None
    is_dir = kind == "d"
    ts = None
    month = _MONTHS.get(mon_s[:3].title())
    if month:
        try:
            day = int(day_s)
            if ":" in year_s:
                hh, mm = (int(x) for x in year_s.split(":", 1))
                d = datetime(datetime.now().year, month, day, hh, mm)
                if d.timestamp() > time.time() + 86400:   # 文件时间比当前还晚一天以上 → 实际是去年的
                    d = d.replace(year=d.year - 1)
                ts = int(d.timestamp())
            else:
                y = int(year_s)
                # 打印机 RTC 刚上电时可能给 1980 之类的时间，按“未知时间”处理，避免页面显示 1980 年
                if y >= 2000:
                    ts = int(datetime(y, month, day).timestamp())
        except (ValueError, OverflowError, OSError):
            ts = None
    return {"name": name, "is_dir": is_dir, "size": int(size_s), "ts": ts}


def _sdcard_natkey(s: str):
    """目录名自然排序键（数字按数值比较：plate_2 在 plate_10 前）。"""
    out = []
    for tok in re.split(r"(\d+)", s.lower()):
        if not tok:
            continue
        out.append((0, int(tok)) if tok.isdigit() else (1, tok))
    return out


def sdcard_list(rt: "PrinterRuntime", raw_path: str = "") -> dict:
    """只读列出存储卡某目录（相对存储卡根目录；空字符串 = 根目录）。"""
    parts = _sdcard_clean_path(raw_path)
    rel = "/".join(parts)
    ftp_path = "/" + rel if rel else "/"
    with _sdcard_session(rt) as f:
        try:
            f.cwd(ftp_path)
        except ftplib.error_perm as exc:
            if str(exc).startswith("550"):
                if parts:
                    raise SdCardError("目录不存在或无法访问（可能已在打印机上被删除或重命名）。", "not_found", 404) from exc
                raise SdCardError("打印机没有识别到存储卡：请确认已插入 microSD 卡并挂载成功。", "no_sdcard", 404) from exc
            raise SdCardError("打开存储卡目录失败：" + _sdcard_ftp_msg(exc), "cwd_failed", 502) from exc
        lines: list[str] = []
        try:
            f.retrlines("LIST", lines.append)
        except ftplib.error_perm as exc:
            raise SdCardError("读取目录列表失败：" + _sdcard_ftp_msg(exc), "list_failed", 502) from exc
        except (socket.timeout, TimeoutError) as exc:
            raise SdCardError("读取存储卡目录超时，请稍后重试。", "list_timeout", 504) from exc
    entries: list[dict] = []
    for line in lines:
        e = _sdcard_parse_list_line(line)
        if e is not None:
            entries.append(e)
    total = len(entries)
    dirs = sorted((e for e in entries if e["is_dir"]), key=lambda e: _sdcard_natkey(e["name"]))
    files = sorted((e for e in entries if not e["is_dir"]),
                   key=lambda e: (-(e["ts"] or 0), _sdcard_natkey(e["name"])))
    ordered = dirs + files
    truncated = len(ordered) > SDCARD_MAX_ENTRIES
    if truncated:
        ordered = ordered[:SDCARD_MAX_ENTRIES]
    for e in ordered:
        e["path"] = "/".join(parts + [e["name"]])
    return {"printer_id": rt.pid, "path": rel, "entries": ordered, "total": total,
            "truncated": truncated, "limit": SDCARD_MAX_ENTRIES}


# ----------------------------------------------------------------------------
# 登录 / 访问密码
# ----------------------------------------------------------------------------
class AuthError(Exception):
    """登录、修改密码过程中的可预期错误（带错误码与 HTTP 状态码）。"""

    def __init__(self, code: str, message: str, status: int = 400, extra: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.extra = extra or {}


def hash_password(password: str, iterations: int = AUTH_PBKDF2_ITER) -> str:
    """生成 PBKDF2-SHA256 密码哈希：pbkdf2_sha256$迭代次数$salt(hex)$hash(hex)。"""
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${dk.hex()}"


def _parse_password_hash(encoded) -> tuple[int, bytes, bytes] | None:
    if not isinstance(encoded, str):
        return None
    parts = encoded.split("$")
    if len(parts) != 4 or parts[0] != "pbkdf2_sha256":
        return None
    try:
        it = int(parts[1])
        salt = bytes.fromhex(parts[2])
        dk = bytes.fromhex(parts[3])
    except (ValueError, TypeError):
        return None
    if it < AUTH_PBKDF2_MIN_ITER or it > 10_000_000 or len(salt) < 8 or len(dk) != 32:
        return None
    return it, salt, dk


def verify_password(password: str, encoded) -> bool:
    """校验密码是否与保存的哈希一致（常量时间比较）；哈希损坏时视为不匹配。"""
    parsed = _parse_password_hash(encoded)
    if not parsed:
        return False
    it, salt, dk = parsed
    try:
        cand = hashlib.pbkdf2_hmac("sha256", (password or "").encode("utf-8"), salt, it)
    except (ValueError, OverflowError):
        return False
    return hmac.compare_digest(cand, dk)


def _safe_next(raw: str | None) -> str:
    """登录后的跳转地址：只接受站内相对路径，避免被带去外站或死循环回登录页。"""
    s = (raw or "").strip()
    if not s.startswith("/") or s.startswith("//") or s.startswith("/\\") or s.startswith("/login"):
        return "/"
    if "\r" in s or "\n" in s or "\x00" in s:
        return "/"
    return s


class AuthManager:
    """访问密码与登录会话。

    - 密码哈希、会话签名密钥保存在 config.json 的 auth 块（演示模式只在内存，不落盘）。
    - 初始 password 为空 = 尚未设置密码，首次登录无需密码，登录后到「账户」页设置。
    - 登录态为 HMAC-SHA256 签名的 Cookie（有效期 7 天），服务端不保存会话；改密码时轮换签名密钥，
      其他设备上的旧 Cookie 立即失效；退出登录只由浏览器清除自己的 Cookie。
    - 登录失败 / 原密码输错按来源 IP 限速：5 分钟内最多 5 次，超限锁定 60 秒。
    """

    def __init__(self, cfg: dict, config_path: Path, demo: bool = False):
        self.cfg = cfg
        self.config_path = config_path
        self.demo = demo
        self.lock = threading.RLock()
        self._fails: dict[str, list[float]] = {}
        au = cfg.get("auth") if isinstance(cfg.get("auth"), dict) else {}
        pw = au.get("password") if isinstance(au.get("password"), str) else ""
        sec = au.get("secret") if isinstance(au.get("secret"), str) else ""
        try:
            updated = max(0, int(au.get("updated") or 0))
        except (TypeError, ValueError):
            updated = 0
        valid_pw = bool(_parse_password_hash(pw))
        self.auth = {
            "password": pw if valid_pw else "",   # 损坏的哈希按「未设置」处理，便于重新设置
            "secret": sec if self._secret_ok(sec) else "",
            "updated": updated if valid_pw else 0,
        }
        self._need_save = False
        if not self.auth["secret"]:
            self.auth["secret"] = secrets.token_hex(32)
            self._need_save = True
        cfg["auth"] = dict(self.auth)
        if self._need_save:
            self._persist_locked(raise_on_error=False)

    @staticmethod
    def _secret_ok(sec) -> bool:
        if not isinstance(sec, str) or len(sec) < 32:
            return False
        try:
            return len(bytes.fromhex(sec)) >= 16
        except ValueError:
            return False

    def _persist_locked(self, raise_on_error: bool = False) -> None:
        self.cfg["auth"] = dict(self.auth)
        if self.demo:
            return
        try:
            save_auth(self.config_path, dict(self.auth))
        except OSError as exc:
            if raise_on_error:
                raise
            log(f"保存登录配置失败（继续运行）：{exc}")

    @property
    def password_set(self) -> bool:
        with self.lock:
            return bool(self.auth["password"])

    def cookie_value(self, now: float | None = None) -> tuple[str, int]:
        """生成登录 Cookie 值 <过期时间戳>.<HMAC>，返回 (值, 过期时间戳)。"""
        now = time.time() if now is None else float(now)
        exp = int(now) + AUTH_TTL
        with self.lock:
            key = bytes.fromhex(self.auth["secret"])
            sig = hmac.new(key, f"bambu-auth-v1:{exp}".encode("ascii"), hashlib.sha256).hexdigest()
        return f"{exp}.{sig}", exp

    def check_cookie(self, value: str | None, now: float | None = None) -> bool:
        """校验登录 Cookie：未过期、签名正确（改密码后旧签名失效）。"""
        if not value or "." not in value:
            return False
        now = time.time() if now is None else float(now)
        exp_s, _, sig = value.partition(".")
        try:
            exp = int(exp_s)
        except ValueError:
            return False
        if exp < now or exp > now + AUTH_TTL + 300:
            return False
        with self.lock:
            key = bytes.fromhex(self.auth["secret"])
            want = hmac.new(key, f"bambu-auth-v1:{exp}".encode("ascii"), hashlib.sha256).hexdigest()
        return hmac.compare_digest(sig, want)

    # -- 失败限速 -------------------------------------------------------------
    def _throttle_wait(self, key: str, now: float) -> int:
        arr = [t for t in self._fails.get(key, []) if now - t < AUTH_FAIL_WINDOW]
        if arr:
            self._fails[key] = arr
        else:
            self._fails.pop(key, None)
        if len(arr) >= AUTH_MAX_FAILS:
            wait = AUTH_LOCK_SECONDS - (now - max(arr))
            if wait > 0:
                return int(math.ceil(wait))
            self._fails.pop(key, None)
        return 0

    def _fail(self, key: str, now: float) -> None:
        arr = [t for t in self._fails.get(key, []) if now - t < AUTH_FAIL_WINDOW]
        arr.append(now)
        self._fails[key] = arr[-AUTH_MAX_FAILS:]
        if len(self._fails) > 512:
            for k in [k for k, v in self._fails.items() if not v or now - max(v) >= AUTH_FAIL_WINDOW]:
                self._fails.pop(k, None)

    @staticmethod
    def _locked(wait: int) -> AuthError:
        return AuthError("too_many_attempts", f"尝试次数过多，请 {wait} 秒后再试", 429, {"retry_after": wait})

    # -- 操作 -----------------------------------------------------------------
    def status_info(self, authenticated: bool) -> dict:
        return {
            "authenticated": bool(authenticated),
            "password_set": self.password_set,
            "ttl_days": AUTH_TTL_DAYS,
            "min_password": AUTH_MIN_PASSWORD,
            "max_password": AUTH_MAX_PASSWORD,
            "demo": self.demo,
        }

    def login(self, password: str, client_key: str) -> dict:
        """校验密码并签发 Cookie。尚未设置密码时只接受空密码（首次免密登录）。"""
        now = time.time()
        with self.lock:
            wait = self._throttle_wait(client_key, now)
            if wait:
                raise self._locked(wait)
            if not self.auth["password"]:
                if password:
                    raise AuthError("no_password", "当前尚未设置密码，请留空直接进入", 400)
                cookie, exp = self.cookie_value(now)
                return {"ok": True, "password_set": False, "first_setup": True,
                        "expires": exp, "ttl_days": AUTH_TTL_DAYS, "cookie": cookie}
            if not verify_password(password or "", self.auth["password"]):
                self._fail(client_key, now)
                raise AuthError("bad_password", "密码不正确", 401)
            self._fails.pop(client_key, None)       # 登录成功清零该来源的失败计数
            cookie, exp = self.cookie_value(now)
            return {"ok": True, "password_set": True, "first_setup": False,
                    "expires": exp, "ttl_days": AUTH_TTL_DAYS, "cookie": cookie}

    def change_password(self, old_password: str, new_password: str, client_key: str) -> dict:
        """设置 / 修改密码；成功后会轮换签名密钥，旧登录 Cookie 全部失效，并给当前浏览器签发新 Cookie。"""
        new_password = new_password or ""
        n = len(new_password)
        if n < AUTH_MIN_PASSWORD:
            raise AuthError("weak_password", f"新密码至少需要 {AUTH_MIN_PASSWORD} 个字符", 400)
        if n > AUTH_MAX_PASSWORD:
            raise AuthError("weak_password", f"新密码不能超过 {AUTH_MAX_PASSWORD} 个字符", 400)
        if not new_password.strip():
            raise AuthError("weak_password", "新密码不能全是空格", 400)
        now = time.time()
        with self.lock:
            if self.auth["password"]:
                wait = self._throttle_wait(client_key, now)
                if wait:
                    raise self._locked(wait)
                if not isinstance(old_password, str) or not verify_password(old_password, self.auth["password"]):
                    self._fail(client_key, now)
                    raise AuthError("bad_old_password", "原密码不正确", 400)
                if old_password == new_password:
                    raise AuthError("same_password", "新密码不能与原密码相同", 400)
            prev = dict(self.auth)
            self.auth = {"password": hash_password(new_password), "secret": secrets.token_hex(32), "updated": int(now)}
            try:
                self._persist_locked(raise_on_error=True)
            except OSError as exc:
                self.auth = prev
                self.cfg["auth"] = dict(prev)
                raise AuthError("save_failed", f"保存失败：{exc}", 500) from exc
            self._fails.pop(client_key, None)
            cookie, exp = self.cookie_value(now)
        return {"ok": True, "password_set": True, "expires": exp, "ttl_days": AUTH_TTL_DAYS,
                "updated": int(now), "cookie": cookie}


# ----------------------------------------------------------------------------
# HTTP 服务
# ----------------------------------------------------------------------------
class HttpServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr, manager: PrinterManager, store: Store, demo: bool, cfg: dict,
                 auth: AuthManager | None = None):
        self.manager = manager
        self.store = store
        self.demo = demo
        self.cfg = cfg
        self.auth = auth or AuthManager(cfg, CONFIG_PATH, demo=demo)
        super().__init__(addr, Handler)


class Handler(BaseHTTPRequestHandler):
    server: HttpServer
    server_version = "BambuThermo/3.0"

    def log_message(self, fmt, *args):  # 静默访问日志，避免刷屏
        return

    # -- 工具 ---------------------------------------------------------------
    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if extra:
            for k, v in extra.items():
                self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def _json(self, obj, code: int = 200, extra: dict | None = None) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"),
                   "application/json; charset=utf-8", extra)

    def _read_json(self) -> dict:
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            n = 0
        if n <= 0:
            return {}
        if n > 65536:
            raise ValueError("请求内容过大")
        raw = self.rfile.read(n)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ValueError("请求不是合法 JSON")
        if not isinstance(data, dict):
            raise ValueError("请求格式不正确")
        return data

    def _rt(self, qs: dict) -> PrinterRuntime | None:
        """解析 ?printer= 参数；找不到或还没添加时直接返回错误 JSON。"""
        pid = (qs.get("printer") or [""])[0].strip()
        rt = self.server.manager.resolve(pid or None)
        if rt is None:
            if pid:
                self._json({"error": "找不到这台打印机（可能已被删除）", "code": "printer_not_found"}, 404)
            else:
                self._json({"server_time": int(time.time()), "no_printers": True, "printers": [], "alerts": []})
            return None
        return rt

    @staticmethod
    def _window(rt: PrinterRuntime, qs: dict, now: int) -> tuple[int, int] | None:
        """解析 ?hours=，返回 (since, now)；hours=all/0 表示全部。"""
        raw = qs.get("hours", ["24"])[0]
        if raw in ("all", "0"):
            first = rt.store.range_info(rt.pid)[0]
            if first is None:
                return None
            return int(first), now
        try:
            hours = float(raw)
        except ValueError:
            hours = 24.0
        hours = min(max(hours, 0.02), 24 * 366)
        return now - int(hours * 3600), now

    def _snap(self, rt: PrinterRuntime) -> dict:
        snap = rt.monitor.snapshot()
        snap["demo"] = bool(self.server.demo or rt.demo)
        eng = rt.engine
        snap["alerts"] = eng.active_list() if eng else []
        return snap

    def _int_q(self, qs: dict, key: str, default: int, lo: int, hi: int) -> int:
        try:
            v = int(float(qs.get(key, [str(default)])[0]))
        except (TypeError, ValueError):
            v = default
        return min(max(v, lo), hi)

    # -- 登录态 -------------------------------------------------------------
    # 未登录也能访问的路径：登录页及其所需静态资源、认证接口
    PUBLIC_STATIC = {
        "/static/theme.js": ("theme.js", "application/javascript; charset=utf-8"),
        "/static/theme.css": ("theme.css", "text/css; charset=utf-8"),
        "/static/auth.css": ("auth.css", "text/css; charset=utf-8"),
        "/static/login.js": ("login.js", "application/javascript; charset=utf-8"),
    }

    def _cookies(self) -> dict[str, str]:
        raw = self.headers.get("Cookie") or ""
        out: dict[str, str] = {}
        if not raw:
            return out
        try:
            jar = SimpleCookie()
            jar.load(raw)
            for k, morsel in jar.items():
                out[k] = morsel.value
        except Exception:  # noqa: BLE001
            pass
        return out

    def _is_authenticated(self) -> bool:
        return self.server.auth.check_cookie(self._cookies().get(AUTH_COOKIE))

    @staticmethod
    def _cookie_header(value: str, max_age: int) -> str:
        return f"{AUTH_COOKIE}={value}; Path=/; Max-Age={int(max_age)}; HttpOnly; SameSite=Lax"

    def _auth_cookie_headers(self, value: str) -> dict:
        return {"Set-Cookie": self._cookie_header(value, AUTH_TTL)}

    def _redirect(self, location: str) -> None:
        self._send(302, b"", "text/plain; charset=utf-8", {"Location": location})

    def _client_key(self) -> str:
        try:
            return str(self.client_address[0])
        except (TypeError, IndexError):
            return "?"

    def _auth_gate(self) -> bool:
        """已登录返回 True；未登录时 API 返回 401 JSON、页面 302 到 /login，并返回 False。"""
        if self._is_authenticated():
            return True
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/"):
            self._json({"error": "请先登录", "code": "login_required"}, 401)
        else:
            target = parsed.path or "/"
            if parsed.query:
                target += "?" + parsed.query
            self._redirect("/login?next=" + quote(target, safe="/?=&"))
        return False

    def _auth_error(self, exc: AuthError) -> None:
        body = {"error": exc.message, "code": exc.code}
        body.update(exc.extra)
        self._json(body, exc.status)

    def _auth_login(self) -> None:
        try:
            data = self._read_json()
            password = data.get("password")
            if password is None:
                password = ""
            if not isinstance(password, str):
                raise ValueError("密码格式不正确")
            if len(password) > AUTH_MAX_PASSWORD + 64:
                raise AuthError("bad_password", "密码不正确", 401)
            res = self.server.auth.login(password, self._client_key())
        except AuthError as exc:
            self._auth_error(exc)
            return
        except ValueError as exc:
            self._json({"error": str(exc), "code": "bad_request"}, 400)
            return
        cookie = res.pop("cookie")
        self._json(res, 200, self._auth_cookie_headers(cookie))

    def _auth_logout(self) -> None:
        # 会话是无状态签名 Cookie：退出登录由服务器下发过期 Cookie，让当前浏览器立即丢弃
        self._json({"ok": True}, 200, {"Set-Cookie": self._cookie_header("", 0)})

    def _auth_change_password(self) -> None:
        try:
            data = self._read_json()
            old = data.get("old_password")
            new = data.get("new_password")
            if old is None:
                old = ""
            if not isinstance(old, str) or not isinstance(new, str):
                raise ValueError("密码格式不正确")
            res = self.server.auth.change_password(old, new, self._client_key())
        except AuthError as exc:
            self._auth_error(exc)
            return
        except ValueError as exc:
            self._json({"error": str(exc), "code": "bad_request"}, 400)
            return
        cookie = res.pop("cookie")
        self._json(res, 200, self._auth_cookie_headers(cookie))

    # -- 路由 ---------------------------------------------------------------
    def do_GET(self):  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        store = self.server.store
        now = int(time.time())

        # 登录页：已登录用户直接跳回目标页
        if path in ("/login", "/login.html"):
            if self._is_authenticated():
                self._redirect(_safe_next((qs.get("next") or ["/"])[0]))
                return
            self._serve_static("login.html", "text/html; charset=utf-8")
            return
        if path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        if path == "/api/auth/status":
            self._json(self.server.auth.status_info(self._is_authenticated()))
            return
        if path in self.PUBLIC_STATIC:
            name, ctype = self.PUBLIC_STATIC[path]
            self._serve_static(name, ctype)
            return
        if not self._auth_gate():
            return

        if path in ("/", "/index.html"):
            self._serve_static("index.html", "text/html; charset=utf-8")
        elif path in ("/thermo", "/thermo.html"):
            self._serve_static("thermo.html", "text/html; charset=utf-8")
        elif path in ("/control", "/control.html"):
            self._serve_static("control.html", "text/html; charset=utf-8")
        elif path in ("/files", "/files.html"):
            self._serve_static("files.html", "text/html; charset=utf-8")
        elif path in ("/account", "/account.html"):
            self._serve_static("account.html", "text/html; charset=utf-8")
        elif path == "/static/files.js":
            self._serve_static("files.js", "application/javascript; charset=utf-8")
        elif path == "/static/echarts.min.js":
            self._serve_static("echarts.min.js", "application/javascript; charset=utf-8")
        elif path == "/static/printers.js":
            self._serve_static("printers.js", "application/javascript; charset=utf-8")
        elif path == "/static/control.js":
            self._serve_static("control.js", "application/javascript; charset=utf-8")
        elif path == "/static/account.js":
            self._serve_static("account.js", "application/javascript; charset=utf-8")
        elif path == "/static/auth.js":
            self._serve_static("auth.js", "application/javascript; charset=utf-8")
        elif path == "/static/topbar.css":
            self._serve_static("topbar.css", "text/css; charset=utf-8")
        elif path == "/api/printers":
            self._json({"printers": self.server.manager.list_public(), "demo": self.server.demo})
        elif path == "/api/control":
            pid = (qs.get("printer") or [""])[0].strip()
            try:
                self._json(self.server.manager.control_info(pid or None))
            except KeyError as exc:
                self._json({"error": str(exc.args[0] if exc.args else "打印机不存在"), "code": "printer_not_found"}, 404)
        elif path == "/api/discover":
            self._discover()
        elif path == "/api/latest":
            rt = self._rt(qs)
            if rt is not None:
                self._json(self._snap(rt))
        elif path == "/api/overview":
            rt = self._rt(qs)
            if rt is not None:
                self._overview(rt, qs, now)
        elif path == "/api/history":
            rt = self._rt(qs)
            if rt is not None:
                win = self._window(rt, qs, now)
                if win is None:
                    self._json({"from": None, "to": now, "bucket": 1, "points": [], "segments": []})
                    return
                since, _ = win
                max_points = self._int_q(qs, "points", 1200, 100, 5000)
                if qs.get("ambient", ["0"])[0] in ("1", "true", "yes", "on"):
                    th = (rt.cfg.get("thermo") or {})
                    self._json(store.ambient_series(
                        rt.pid, since, now, max_points,
                        float(th.get("room_ceiling", 45.0)), float(th.get("jump_up", 5.0)),
                    ))
                    return
                hist = store.history(rt.pid, since, max_points, now)
                hist["segments"] = store.segments(rt.pid, since, now)
                self._json(hist)
        elif path == "/api/stats":
            rt = self._rt(qs)
            if rt is not None:
                win = self._window(rt, qs, now)
                if win is None:
                    self._json({"nozzle": None, "bed": None, "count": 0, "first": None, "last": None})
                    return
                since, _ = win
                self._json(store.stats(rt.pid, since, now))
        elif path == "/api/jobs":
            rt = self._rt(qs)
            if rt is not None:
                hours = self._int_q(qs, "hours", 168, 1, 24 * 366)
                self._json({"jobs": store.jobs(rt.pid, now - hours * 3600, now,
                                               limit=self._int_q(qs, "limit", 40, 1, 200))})
        elif path == "/api/daily":
            rt = self._rt(qs)
            if rt is not None:
                days = self._int_q(qs, "days", 14, 1, 60)
                self._json({"daily": store.daily(rt.pid, days, now)})
        elif path == "/api/alerts":
            rt = self._rt(qs)
            if rt is not None:
                limit = self._int_q(qs, "limit", 50, 1, 200)
                self._json({"active": store.active_alerts(rt.pid), "recent": store.recent_alerts(rt.pid, limit)})
        elif path == "/api/operations":
            rt = self._rt(qs)
            if rt is not None:
                limit = self._int_q(qs, "limit", 20, 1, 100)
                before = None
                raw_before = (qs.get("before") or [""])[0].strip()
                if raw_before:
                    try:
                        before = int(raw_before)
                    except ValueError:
                        before = None
                out = store.recent_operations(rt.pid, limit=limit, before=before)
                out["printer_id"] = rt.pid
                self._json(out)
        elif path == "/api/sdcard":
            rt = self._rt(qs)
            if rt is not None:
                self._sdcard_list_api(rt, qs)
        elif path == "/api/sdcard/download":
            rt = self._rt(qs)
            if rt is not None:
                self._sdcard_download(rt, qs)
        elif path == "/api/export":
            rt = self._rt(qs)
            if rt is None:
                return
            win = self._window(rt, qs, now)
            since = win[0] if win else 0
            data = store.export_csv(rt.pid, since, now)
            label = qs.get("hours", ["24"])[0]
            safe_pid = re.sub(r"[^A-Za-z0-9_\-]", "", rt.pid) or "printer"
            self._send(
                200, data, "text/csv; charset=utf-8",
                {"Content-Disposition": f'attachment; filename="bambu-{safe_pid}-{label}h.csv"'},
            )
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):  # noqa: N802
        path = urlparse(self.path).path
        if path == "/api/auth/login":
            self._auth_login()
            return
        if path == "/api/auth/logout":
            self._auth_logout()
            return
        if not self._auth_gate():
            return
        if path == "/api/auth/password":
            self._auth_change_password()
            return
        m_ctl = re.match(r"^/api/printers/([^/]+)/control$", path)
        if path == "/api/printers":
            try:
                data = self._read_json()
                pub, plist = self.server.manager.add(data)
                self._json({"printer": pub, "printers": plist}, 201)
            except ValueError as exc:
                self._json({"error": str(exc)}, 400)
            except Exception as exc:  # noqa: BLE001
                log(f"添加打印机失败：{exc}")
                self._json({"error": f"保存失败：{exc}"}, 500)
        elif path == "/api/printers/test":
            self._test_printer()
        elif path == "/api/control":
            try:
                data = self._read_json()
                if "enabled" not in data:
                    raise ValueError("缺少 enabled 参数")
                en = self.server.manager.set_control_enabled(bool(data.get("enabled")))
                self._json({"enabled": en})
            except ValueError as exc:
                self._json({"error": str(exc)}, 400)
            except Exception as exc:  # noqa: BLE001
                log(f"切换控制开关失败：{exc}")
                self._json({"error": f"保存失败：{exc}"}, 500)
        elif m_ctl:
            pid = unquote(m_ctl.group(1))
            try:
                data = self._read_json()
                res = self.server.manager.control(pid, str(data.get("action") or ""), data)
                self._json(res)
            except ControlError as exc:
                self._json({"error": exc.message, "code": exc.code}, exc.http)
            except KeyError as exc:
                self._json({"error": str(exc.args[0] if exc.args else "打印机不存在"), "code": "printer_not_found"}, 404)
            except ValueError as exc:
                self._json({"error": str(exc), "code": "bad_request"}, 400)
            except Exception as exc:  # noqa: BLE001
                log(f"控制指令异常：{exc}")
                self._json({"error": f"控制失败：{exc}", "code": "server_error"}, 500)
        else:
            self._json({"error": "not found"}, 404)

    def do_PUT(self):  # noqa: N802
        if not self._auth_gate():
            return
        m = re.match(r"^/api/printers/([^/]+)$", urlparse(self.path).path)
        if not m:
            self._json({"error": "not found"}, 404)
            return
        pid = unquote(m.group(1))
        try:
            data = self._read_json()
            pub, plist = self.server.manager.update(pid, data)
            self._json({"printer": pub, "printers": plist})
        except KeyError as exc:
            self._json({"error": str(exc.args[0] if exc.args else "打印机不存在")}, 404)
        except ValueError as exc:
            self._json({"error": str(exc)}, 400)
        except Exception as exc:  # noqa: BLE001
            log(f"修改打印机失败：{exc}")
            self._json({"error": f"保存失败：{exc}"}, 500)

    def do_DELETE(self):  # noqa: N802
        if not self._auth_gate():
            return
        parsed = urlparse(self.path)
        m = re.match(r"^/api/printers/([^/]+)$", parsed.path)
        if not m:
            self._json({"error": "not found"}, 404)
            return
        qs = parse_qs(parsed.query)
        purge = qs.get("purge", ["0"])[0] in ("1", "true", "yes", "on")
        pid = unquote(m.group(1))
        try:
            plist = self.server.manager.remove(pid, purge=purge)
            self._json({"ok": True, "printers": plist})
        except KeyError as exc:
            self._json({"error": str(exc.args[0] if exc.args else "打印机不存在")}, 404)
        except ValueError as exc:
            self._json({"error": str(exc)}, 400)
        except Exception as exc:  # noqa: BLE001
            log(f"删除打印机失败：{exc}")
            self._json({"error": f"保存失败：{exc}"}, 500)

    def _test_printer(self) -> None:
        """只读测试连接：用表单里的 IP / 序列号 / 访问码（编辑时访问码留空则用已保存的）试连一次。"""
        try:
            data = self._read_json()
            pid = str(data.get("id") or "").strip()
            existing = self.server.manager.get_printer(pid) if pid else None
            if pid and existing is None:
                self._json({"ok": False, "stage": "input", "message": "要测试的打印机不存在（可能已被删除）"})
                return
            fields = clean_printer_input(data, existing=existing,
                                         default_poll=int(self.server.cfg.get("poll_interval", 15)))
        except ValueError as exc:
            self._json({"ok": False, "stage": "input", "message": str(exc)})
            return
        res = probe_printer(fields["ip"], fields["serial"], fields["access_code"])
        self._json(res)

    def _discover(self) -> None:
        """扫描局域网里的拓竹打印机（只读探测）；已添加过的 IP 标 added=true 并补全型号/序列号。"""
        mgr = self.server.manager
        if self.server.demo:
            self._json({"devices": [], "subnets": [], "elapsed": 0, "demo": True,
                        "error": "演示模式不支持扫描添加打印机；正式运行（start.bat / start.sh 或系统服务）后可用。"}, 400)
            return
        if not _DISCOVER_LOCK.acquire(blocking=False):
            self._json({"error": "上一次扫描还没结束，请稍候再试。"}, 409)
            return
        try:
            known = {p.get("ip"): p for p in mgr.known_printers()}
            res = discover_printers(list(known.keys()))
            for d in res["devices"]:
                k = known.get(d["ip"])
                if k:
                    d["added"] = True
                    d["model"] = d.get("model") or k.get("model", "")
                    d["serial"] = d.get("serial") or k.get("serial", "")
                    d["name"] = d.get("name") or k.get("name", "")
                    d["model_name"] = model_name(d.get("model", ""), d.get("serial", ""))
                else:
                    d["added"] = False
            log("扫描局域网：发现 " + (f"{len(res['devices'])} 台候选设备（" + "、".join(
                f"{d['ip']}{('·' + d['model_name']) if d.get('model_name') else ''}" for d in res["devices"]) + "）"
                if res["devices"] else "0 台设备"))
            self._json(res)
        except Exception as exc:  # noqa: BLE001
            log(f"扫描局域网失败：{exc}")
            self._json({"error": f"扫描失败：{exc}"}, 500)
        finally:
            _DISCOVER_LOCK.release()

    def _overview(self, rt: PrinterRuntime, qs: dict, now: int) -> None:
        store = self.server.store
        pid = rt.pid
        win = self._window(rt, qs, now)
        since = win[0] if win else now - 86400
        hours = self._int_q(qs, "hours", 24, 1, 24 * 366)
        max_points = self._int_q(qs, "points", 1200, 100, 5000)
        hist = store.history(pid, since, max_points, now)
        hist["segments"] = store.segments(pid, since, now)
        days = self._int_q(qs, "days", 14, 1, 60)
        job_days = self._int_q(qs, "job_days", 7, 1, 60)
        daily = store.daily(pid, days, now)
        day_start = int(datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
        today_row = daily[-1] if daily else None
        alerts_recent = store.recent_alerts(pid, 40)
        self._json({
            "now": now,
            "hours": hours,
            "demo": self.server.demo,
            "printer_id": pid,
            "latest": self._snap(rt),
            "history": hist,
            "stats": store.stats(pid, since, now),
            "jobs": store.jobs(pid, now - job_days * 86400, now, limit=40),
            "daily": daily,
            "alerts": {"active": store.active_alerts(pid), "recent": alerts_recent},
            "today": {
                "date": datetime.fromtimestamp(now).strftime("%Y-%m-%d"),
                "print_s": today_row["print_s"] if today_row else 0,
                "idle_s": today_row["idle_s"] if today_row else 0,
                "stats": store.stats(pid, day_start, now),
            },
        })

    def _sdcard_list_api(self, rt: PrinterRuntime, qs: dict) -> None:
        raw = (qs.get("path") or [""])[0]
        try:
            self._json(sdcard_list(rt, raw))
        except SdCardError as exc:
            self._json({"error": exc.message, "code": exc.code}, exc.status)
        except Exception as exc:  # 兜底：任何意外都给出可读说明，不让前端只看到 500
            self._json({"error": "读取存储卡失败：" + str(exc), "code": "sdcard_error"}, 502)

    def _sdcard_download(self, rt: PrinterRuntime, qs: dict) -> None:
        """从存储卡下载单个文件到浏览器（后端代理 FTPS 流，不落盘到服务器）。"""
        raw = (qs.get("path") or [""])[0]
        try:
            parts = _sdcard_clean_path(raw)
            if not parts:
                raise SdCardError("缺少要下载的文件路径。", "bad_path", 400)
            ftp_path = "/" + "/".join(parts)
            with _sdcard_session(rt) as f:
                try:
                    size = f.size(ftp_path)
                except ftplib.error_perm as exc:
                    if str(exc).startswith("550"):
                        raise SdCardError("文件不存在或已被删除，请刷新列表后重试。", "not_found", 404) from exc
                    raise SdCardError("读取文件信息失败：" + _sdcard_ftp_msg(exc), "size_failed", 502) from exc
                if size is None:
                    raise SdCardError("打印机没有返回文件大小。", "size_failed", 502)
                if size == 0:
                    # 目录的 SIZE 也返回 0：用 CWD 区分「空文件」与「文件夹」
                    is_dir = False
                    try:
                        f.cwd(ftp_path)
                        is_dir = True
                    except ftplib.error_perm:
                        is_dir = False
                    if is_dir:
                        raise SdCardError("不能下载文件夹，请先进入文件夹再选择文件。", "is_dir", 400)
                name = parts[-1]
                fallback = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._") or "download"
                disp = f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(name, safe='')}"
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(size))
                self.send_header("Content-Disposition", disp)
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                if size == 0:
                    return
                try:
                    f.retrbinary("RETR " + ftp_path, self.wfile.write, blocksize=65536)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, socket.timeout, TimeoutError):
                    return  # 浏览器取消 / 传输超时：头已发出，直接断开
                except ftplib.all_errors:
                    return  # 头已发出无法改状态码：关闭连接让浏览器判定下载中断
        except SdCardError as exc:
            self._json({"error": exc.message, "code": exc.code}, exc.status)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception as exc:
            self._json({"error": "下载失败：" + str(exc), "code": "sdcard_error"}, 502)

    def _serve_static(self, name: str, ctype: str) -> None:
        fp = STATIC_DIR / name
        if not fp.is_file():
            self._send(404, "static file missing".encode("utf-8"), "text/plain; charset=utf-8")
            return
        self._send(200, fp.read_bytes(), ctype)


# ----------------------------------------------------------------------------
# 配置读写 / 连接测试
# ----------------------------------------------------------------------------
def load_config(path: Path, port_override: int | None = None):
    """读取配置，兼容旧版单打印机格式（顶层 ip / serial / access_code）。
    返回 (cfg, migrated_legacy, changed)：migrated_legacy 表示旧单机配置刚迁进 printers。"""
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    raw: dict = {}
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as exc:
            raise SystemExit(f"配置文件 {path} 不是合法 JSON，请检查：{exc}")
        if not isinstance(raw, dict):
            raw = {}
    changed = False

    ua = raw.get("alerts")
    if isinstance(ua, dict):
        merged = dict(cfg["alerts"])
        smtp = dict(merged.get("smtp") or {})
        if isinstance(ua.get("smtp"), dict):
            smtp.update({k: v for k, v in ua["smtp"].items() if k in smtp})
        merged.update({k: v for k, v in ua.items() if k in merged and k != "smtp"})
        merged["smtp"] = smtp
        cfg["alerts"] = merged
    ut = raw.get("thermo")
    if isinstance(ut, dict):
        th = dict(cfg["thermo"])
        th.update({k: v for k, v in ut.items() if k in th})
        cfg["thermo"] = th
    uc = raw.get("control")
    if isinstance(uc, dict):
        ct = dict(cfg["control"])
        if "enabled" in uc:
            ct["enabled"] = bool(uc["enabled"])
        for k, hi in (("max_nozzle", 350.0), ("max_bed", 150.0)):
            num = _to_num(uc.get(k))
            if num is not None:
                ct[k] = min(max(float(num), 0.0), hi)
        cfg["control"] = ct
    ua = raw.get("auth")
    if isinstance(ua, dict):
        au = dict(cfg["auth"])
        for k in ("password", "secret"):
            v = ua.get(k)
            if isinstance(v, str) and len(v) <= 4096:
                au[k] = v
        try:
            au["updated"] = max(0, int(ua.get("updated") or 0))
        except (TypeError, ValueError):
            au["updated"] = 0
        cfg["auth"] = au
    for k in ("poll_interval", "store_interval", "port", "retention_days"):
        if k in raw:
            try:
                cfg[k] = int(raw[k])
            except (TypeError, ValueError):
                pass
    if "host" in raw and str(raw["host"] or "").strip():
        cfg["host"] = str(raw["host"]).strip()
    cfg["poll_interval"] = min(max(int(cfg["poll_interval"] or 15), 5), 300)
    cfg["store_interval"] = min(max(int(cfg["store_interval"] or 30), 5), 3600)
    cfg["retention_days"] = min(max(int(cfg.get("retention_days") or 0), 0), 3650)

    printers: list[dict] = []
    if isinstance(raw.get("printers"), list):
        for item in raw["printers"]:
            if not isinstance(item, dict):
                changed = True
                continue
            p = normalize_printer(item, cfg["poll_interval"])
            if p is None:
                changed = True
                continue
            if any(item.get(k) != p.get(k) for k in ("id", "name", "ip", "serial", "access_code", "model", "poll_interval")):
                changed = True
            printers.append(p)

    migrated_legacy = False
    legacy_ip = str(raw.get("ip") or "").strip()
    legacy_serial = str(raw.get("serial") or "").strip()
    legacy_code = str(raw.get("access_code") or "").strip()
    if not printers and legacy_ip and len(legacy_serial) >= 8 and len(legacy_code) >= 4:
        p = normalize_printer({
            "id": "default", "name": "", "ip": legacy_ip, "serial": legacy_serial,
            "access_code": legacy_code, "model": "", "poll_interval": cfg["poll_interval"],
        }, cfg["poll_interval"])
        if p:
            printers.append(p)
            migrated_legacy = True
            changed = True
    if any(k in raw for k in ("ip", "serial", "access_code")):
        changed = True

    cfg["printers"] = printers
    if port_override:
        cfg["port"] = int(port_override)
    return cfg, migrated_legacy, changed


_CONFIG_LOCK = threading.RLock()        # config.json 读-改-写互斥（打印机管理 / 登录密码可能同时保存）
CONFIG_ORDER = ["printers", "host", "port", "poll_interval", "store_interval", "retention_days",
                "alerts", "thermo", "control", "auth"]


def _read_config_raw(path: Path) -> dict:
    """读取 config.json 原始字典（不合并默认值），供局部更新时保留其它设置。"""
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict):
                return data
        except (json.JSONDecodeError, OSError):
            pass
    return {}


def _write_config_file(path: Path, raw: dict) -> None:
    """原子写入 config.json（先写 .tmp 再替换，权限尽量设为 0600），固定键顺序便于阅读。"""
    ordered = {k: raw[k] for k in CONFIG_ORDER if k in raw}
    for k, v in raw.items():
        if k not in ordered:
            ordered[k] = v
    text = json.dumps(ordered, ensure_ascii=False, indent=2) + "\n"
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)


def save_printers(path: Path, printers: list[dict], control: dict | None = None) -> None:
    """把 printers 列表写回 config.json（原子写入，保留 alerts / thermo / auth 等其他设置）。
    control 不为 None 时一并写入 control 配置块（控制开关 / 限值）。"""
    with _CONFIG_LOCK:
        raw = _read_config_raw(path)
        for k in ("ip", "serial", "access_code"):
            raw.pop(k, None)          # 旧版单机凭据已迁入 printers，移除顶层副本
        raw.setdefault("host", "0.0.0.0")
        raw.setdefault("port", 8080)
        raw.setdefault("poll_interval", 15)
        raw.setdefault("store_interval", 30)
        raw.setdefault("retention_days", 0)
        raw.setdefault("alerts", copy.deepcopy(DEFAULT_ALERT_CONFIG))
        raw.setdefault("thermo", copy.deepcopy(DEFAULT_THERMO_CONFIG))
        raw.setdefault("auth", copy.deepcopy(DEFAULT_AUTH_CONFIG))
        ctl = copy.deepcopy(DEFAULT_CONTROL_CONFIG)
        if isinstance(raw.get("control"), dict):
            ctl.update({k: v for k, v in raw["control"].items() if k in ctl})
        if control is not None:
            ctl.update({k: control[k] for k in ctl if k in control})
        raw["control"] = ctl
        raw["printers"] = [dict(p) for p in printers]
        _write_config_file(path, raw)


def save_auth(path: Path, auth: dict) -> None:
    """把 auth 块写回 config.json（原子写入，保留 printers 等其它设置）。"""
    with _CONFIG_LOCK:
        raw = _read_config_raw(path)
        raw["auth"] = {
            "password": str(auth.get("password") or ""),
            "secret": str(auth.get("secret") or ""),
            "updated": int(auth.get("updated") or 0),
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        _write_config_file(path, raw)


_DISCOVER_LOCK = threading.Lock()


def _local_ips() -> set[str]:
    """本机所有 IPv4 地址（扫描时排除自己，避免把自己回显的 M-SEARCH 当成打印机）。"""
    ips = {"127.0.0.1"}
    try:
        ips.add(lan_ip())
    except Exception:  # noqa: BLE001
        pass
    for _, ip in _iface_ipv4():
        ips.add(ip)
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    return ips


def _tcp_open(ip: str, port: int, timeout: float = 0.35) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        return s.connect_ex((ip, port)) == 0
    except OSError:
        return False
    finally:
        try:
            s.close()
        except OSError:
            pass


def _parse_bambu_ssdp(text: str) -> dict:
    """解析拓竹 SSDP 响应 / NOTIFY 头（DevModel.bambu.com、DevName、USN=序列号、Location 等）。"""
    out: dict = {}
    for line in text.replace("\r", "").split("\n")[1:]:
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        k, v = k.strip().lower(), v.strip()
        if not v:
            continue
        if k.startswith("devmodel"):
            out["model"] = v[:24]
        elif k.startswith("devname"):
            out["name"] = v[:48]
        elif k.startswith("usn"):
            out["serial"] = v[:24]
        elif k == "location":
            out["location"] = v
        elif "bambulab" in v.lower() or "bambu.com" in k:
            out["bambu"] = True
    if "model" in out or "devmodel" in text.lower():
        out["bambu"] = True
    return out


def _http_bambu_desc(ip: str, timeout: float = 1.5) -> dict:
    """部分机型在 80 端口提供 /ssdp/device-desc.xml，可读出型号 / 序列号；取不到返回 {}。"""
    conn = None
    try:
        conn = http.client.HTTPConnection(ip, 80, timeout=timeout)
        conn.request("GET", "/ssdp/device-desc.xml", headers={"Connection": "close"})
        resp = conn.getresponse()
        if resp.status != 200:
            return {}
        body = resp.read(16384).decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        return {}
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
    out: dict = {}

    def tag(keys: tuple[str, ...], limit: int = 64) -> str:
        for nm in keys:
            m = re.search(rf"<[^>]*{nm}[^>]*>([^<]+)</", body, re.I)
            if m:
                v = m.group(1).strip()
                if v and len(v) <= limit:
                    return v
        return ""

    serial = tag(("serialNumber", "devSerial", "serial"))
    if serial:
        out["serial"] = serial
    model = tag(("devModel", "modelNumber", "modelName"))
    if model:
        out["model"] = model if re.fullmatch(r"[A-Za-z0-9\-]{2,16}", model) else model[:24]
    name = tag(("devName", "friendlyName"))
    if name:
        out["name"] = name[:48]
    code = tag(("devAccessCode", "accessCode"), 32)
    if code and re.fullmatch(r"[A-Za-z0-9]{4,32}", code):
        out["access_code"] = code
    return out


def _ssdp_listen(wait: float = 1.6) -> dict[str, dict]:
    """被动监听拓竹打印机的 SSDP 广播（UDP 1990 / 2021 / 1900，组播 239.255.255.250），并主动发一次 M-SEARCH。
    返回 {ip: {model, serial, name}}；没听到返回 {}。"""
    out: dict[str, dict] = {}
    own = _local_ips()
    socks: list[tuple[int, socket.socket]] = []
    try:
        for port in (1990, 2021, 1900):
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind(("", port))
                try:
                    mreq = socket.inet_aton("239.255.255.250") + socket.inet_aton("0.0.0.0")
                    s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
                except OSError:
                    pass
                s.setblocking(False)
                socks.append((port, s))
            except OSError:
                continue
        if not socks:
            return out
        msg = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\n"
               'MAN: "ssdp:discover"\r\nMX: 2\r\n'
               "ST: urn:bambulab-com:device:3dprinter:1\r\n\r\n").encode()
        for port, s in socks:
            if port == 1900:
                try:
                    s.sendto(msg, ("239.255.255.250", 1900))
                except OSError:
                    pass
        deadline = time.time() + wait
        while time.time() < deadline:
            ready, _, _ = select.select([s for _, s in socks], [], [], 0.25)
            for s in ready:
                try:
                    data, addr = s.recvfrom(4096)
                except OSError:
                    continue
                text = data.decode("utf-8", "replace")
                if addr[0] in own:                    # 自己发出的 M-SEARCH 会回显给自己
                    continue
                if not (text.startswith("NOTIFY") or text.startswith("HTTP/")):
                    continue                          # 只处理设备通知 / 搜索响应，忽略 M-SEARCH 请求本身
                if "bambu" not in text.lower():      # 忽略路由器等普通 UPnP 设备
                    continue
                info = _parse_bambu_ssdp(text)
                entry = out.setdefault(addr[0], {})
                for k in ("model", "serial", "name"):
                    if info.get(k) and not entry.get(k):
                        entry[k] = info[k]
    except OSError:
        pass
    finally:
        for _, s in socks:
            try:
                s.close()
            except OSError:
                pass
    return out


def discover_printers(extra_ips=(), scan_timeout: float = 0.35, ssdp_wait: float = 1.6) -> dict:
    """扫描局域网里的拓竹打印机（只读探测，不会登录或改动任何设备）：
      1) 对本机与已配置打印机所在的 /24 网段做 TCP 8883 探测（拓竹本地 MQTT 端口，最可靠）；
      2) 并行监听 SSDP 广播 / 发 M-SEARCH（部分机型会播报型号与序列号）；
      3) 对发现的 IP 尝试取 /ssdp/device-desc.xml（部分机型可读出型号与序列号）。
    返回 {"devices": [{ip, model, model_name, serial, name, access_code, via}], "subnets": [...], "elapsed": 秒}。"""
    t0 = time.time()
    own = _local_ips()
    # 多网卡主机 / 路由器（如 OpenWrt：默认路由走 WAN，LAN 在 br-lan 上）也会扫到 LAN 网段
    subnets = _scan_subnets(extra_ips)
    hosts: list[str] = []
    for net in subnets:
        pref = net.rsplit(".", 1)[0]
        hosts.extend(f"{pref}.{i}" for i in range(1, 255) if f"{pref}.{i}" not in own)

    def probe(h: str):
        return h if _tcp_open(h, 8883, scan_timeout) else None

    found: dict[str, dict] = {}
    ssdp_box: dict[str, dict] = {}

    def _do_ssdp() -> None:
        try:
            ssdp_box.update(_ssdp_listen(ssdp_wait))
        except Exception:  # noqa: BLE001
            pass

    ssdp_th = threading.Thread(target=_do_ssdp, name="ssdp-listen", daemon=True)
    ssdp_th.start()
    if hosts:
        with ThreadPoolExecutor(max_workers=128) as ex:
            for r in ex.map(probe, hosts):
                if r:
                    found[r] = {"ip": r, "model": "", "serial": "", "name": "", "access_code": "", "via": "scan"}
    ssdp_th.join(timeout=ssdp_wait + 1.0)
    for ip, info in ssdp_box.items():
        if ip in own:
            continue
        cur = found.get(ip)
        if cur is None:
            cur = found[ip] = {"ip": ip, "model": "", "serial": "", "name": "", "access_code": "", "via": "ssdp"}
        for k in ("model", "serial", "name"):
            if info.get(k) and not cur.get(k):
                cur[k] = info[k]

    # 对还缺型号/序列号的候选补取 device-desc.xml（拿不到就跳过，不报错）
    need = [d for d in found.values() if not (d["serial"] and d["model"])]
    if need:
        with ThreadPoolExecutor(max_workers=16) as ex:
            for d, desc in zip(need, ex.map(lambda x: _http_bambu_desc(x["ip"]), need)):
                for k in ("model", "serial", "name", "access_code"):
                    if desc.get(k) and not d.get(k):
                        d[k] = desc[k]

    def _key(d: dict):
        parts = d["ip"].split(".")
        return tuple(int(p) for p in parts if p.isdigit())

    devices = sorted(found.values(), key=_key)
    for d in devices:
        d["model_name"] = model_name(d.get("model", ""), d.get("serial", ""))
    return {"devices": devices, "subnets": subnets, "elapsed": round(time.time() - t0, 1)}


def probe_printer(ip: str, serial: str, code: str, wait_login: float = 8.0, wait_report: float = 10.0) -> dict:
    """只读连接测试：MQTT 登录 → 订阅 report → pushall / get_version。
    返回 {ok, stage, message, model_code, model_name, nozzle, bed, gcode_state}。"""
    out = {"ok": False, "stage": "init", "message": "", "model_code": "", "model_name": "",
           "nozzle": None, "bed": None, "gcode_state": None}
    try:
        import paho.mqtt.client as mqtt
    except ImportError:
        out["message"] = "缺少依赖 paho-mqtt，请先执行: pip install -r requirements.txt"
        return out
    report_topic = f"device/{serial}/report"
    request_topic = f"device/{serial}/request"
    box = {"conn_code": None, "tcp_failed": False, "sample": None, "model_code": ""}

    def on_connect(client, userdata, flags, reason_code, properties=None):
        try:
            box["conn_code"] = int(getattr(reason_code, "value", reason_code))
        except (TypeError, ValueError):
            box["conn_code"] = -1
        if box["conn_code"] == 0:
            client.subscribe(report_topic, qos=0)
            client.publish(request_topic, PUSHALL, qos=0)
            client.publish(request_topic, GET_VERSION, qos=0)

    def on_connect_fail(client, userdata):
        box["tcp_failed"] = True

    def on_message(client, userdata, msg):
        try:
            data = json.loads(msg.payload.decode("utf-8"))
        except Exception:  # noqa: BLE001
            return
        if not isinstance(data, dict):
            return
        info = data.get("info")
        if isinstance(info, dict) and not box["model_code"]:
            box["model_code"] = _model_code_from_info(info)
        p = data.get("print")
        if isinstance(p, dict) and ("nozzle_temper" in p or "bed_temper" in p) and box["sample"] is None:
            box["sample"] = p

    try:
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"bambu-thermo-test-{os.getpid()}")
    except AttributeError:
        out["message"] = "paho-mqtt 版本过旧，请执行: pip install -U paho-mqtt"
        return out
    client.username_pw_set("bblp", code)
    client.tls_set(cert_reqs=ssl.CERT_NONE)
    client.tls_insecure_set(True)
    client.on_connect = on_connect
    client.on_connect_fail = on_connect_fail
    client.on_message = on_message
    try:
        client.connect_async(ip, 8883, keepalive=30)
        client.loop_start()
    except Exception as exc:  # noqa: BLE001
        out["message"] = f"无法发起连接：{exc}"
        return out

    try:
        t0 = time.time()
        while time.time() - t0 < wait_login and box["conn_code"] is None and not box["tcp_failed"]:
            time.sleep(0.1)
        if box["tcp_failed"]:
            out.update(stage="tcp", message=f"无法连接 {ip}:8883：请确认打印机已开机、IP 正确、和这台电脑在同一个局域网（可以先 ping 一下 IP）。")
            return out
        if box["conn_code"] is None:
            out.update(stage="timeout", message=f"连接 {ip}:8883 超时（{int(wait_login)} 秒无响应）：请确认 IP 正确、打印机已连上 Wi-Fi。")
            return out
        if box["conn_code"] != 0:
            out.update(stage="auth", message=f"MQTT 登录被拒绝（code={box['conn_code']}）：请核对访问码；若访问码无误，请到打印机开启「仅局域网模式」并重启打印机后再试。")
            return out
        t0, last_push = time.time(), 0.0
        while time.time() - t0 < wait_report and box["sample"] is None:
            if time.time() - last_push >= 4:
                client.publish(request_topic, PUSHALL, qos=0)
                if not box["model_code"]:
                    client.publish(request_topic, GET_VERSION, qos=0)
                last_push = time.time()
            time.sleep(0.1)
        if box["sample"] is None:
            out.update(stage="report",
                       message="已登录打印机，但没收到状态上报：请确认序列号正确（打印机 设置 → 设备），并关掉 Bambu Handy / Bambu Studio 后重试；仍不行请开启「仅局域网模式」。")
            return out
        p = box["sample"]
        mc = box["model_code"] or _model_code_from_report(p)
        out.update(ok=True, stage="ok", model_code=mc, model_name=model_name(mc, serial),
                   nozzle=_to_num(p.get("nozzle_temper")), bed=_to_num(p.get("bed_temper")),
                   gcode_state=p.get("gcode_state"))
        out["message"] = "连接成功" + (f"，识别到型号 {out['model_name']}" if out["model_name"] else "")
        return out
    finally:
        try:
            client.disconnect()
            client.loop_stop()
        except Exception:  # noqa: BLE001
            pass


def _install_shutdown_signals() -> None:
    """systemd / procd 停止服务时发送 SIGTERM：转成 KeyboardInterrupt，
    让 serve_forever 退出并走 finally 收尾（停采集线程、SQLite WAL 合并回主库）。"""
    def _on_term(signum, frame):  # noqa: ARG001
        raise KeyboardInterrupt
    sig = getattr(signal, "SIGTERM", None)
    if sig is None:
        return
    try:
        signal.signal(sig, _on_term)
    except (ValueError, OSError):
        pass          # 非主线程或平台不支持时忽略，退回系统默认行为


def run_check(pcfg: dict) -> int:
    """命令行连接诊断（只读）。"""
    print("=" * 60)
    print("  拓竹打印机连接诊断（只读，不会向打印机发送控制指令）")
    print("=" * 60)
    ip = pcfg["ip"]
    serial = pcfg["serial"]
    code = pcfg["access_code"]
    title = printer_title(pcfg.get("name", ""), pcfg.get("model", ""), serial)
    print(f"打印机：{title}   目标：{ip}:8883   序列号：{serial[:6]}…   访问码：{'*' * len(code)}")
    res = probe_printer(ip, serial, code)
    stage = res.get("stage")
    if res.get("ok"):
        print("[1/2] MQTT 登录成功（bblp + 访问码），已订阅 report 主题 ✓")
        print("[2/2] 已收到状态上报，定时轮询（pushall）正常 ✓")
        if res.get("model_code"):
            print(f"      识别型号：{res.get('model_name')}（{res.get('model_code')}）")
        print(f"      喷头温度：{res.get('nozzle')} ℃   热床温度：{res.get('bed')} ℃   状态：{res.get('gcode_state')}")
        print()
        print("结论：当前打印机模式下可以只读采集温度。保持现在的设置，启动程序（Windows 双击 start.bat；Linux 运行 start.sh 或系统服务；OpenWrt 执行 /etc/init.d/bambu-thermo start）后打开网页即可。")
        return 0
    if stage == "report":
        print("[1/2] MQTT 登录成功 ✓")
        print("[2/2] 12 秒内没有收到温度上报 ✗")
        print("      说明：能登录，但打印机没有回复状态（pushall）。常见原因：")
        print("        ① 打印机处于云模式，当前固件限制了本地轮询 —— 开启「仅局域网模式」后重试；")
        print("        ② 同时连接的客户端过多 —— 关掉 Bambu Handy / Bambu Studio / Orca 后重试；")
        print("        ③ 序列号填错 —— 到打印机 设置 → 设备 重新核对。")
        return 1
    print(f"[1/2] 连接失败（{stage}） ✗")
    print("      " + (res.get("message") or "未知错误"))
    return 2


def main(argv=None) -> int:
    # 日志输出：Windows 控制台保留系统编码只容错；Linux / OpenWrt 统一 UTF-8（systemd journal / logd 按 UTF-8 读取）
    for _stream in (sys.stdout, sys.stderr):
        try:
            if os.name != "nt":
                _stream.reconfigure(encoding="utf-8", errors="replace")
            else:
                _stream.reconfigure(errors="replace")
        except Exception:  # noqa: BLE001
            pass

    ap = argparse.ArgumentParser(description="拓竹打印机温度计：多打印机实时状态 + 历史温度曲线（网页添加打印机）")
    ap.add_argument("--demo", action="store_true", help="演示模式：用两台模拟打印机预览界面，不连接真实打印机")
    ap.add_argument("--check", action="store_true", help="连接诊断：测试能否登录 MQTT 并拿到温度后退出（只读）")
    ap.add_argument("--printer", default=None, help="--check 时指定打印机 id（默认第一台）")
    ap.add_argument("--config", default=str(CONFIG_PATH), help="配置文件路径（默认同目录 config.json）")
    ap.add_argument("--port", type=int, default=None, help="网页端口（默认读取配置，8080）")
    ap.add_argument("--host", default=None, help="监听地址（默认 0.0.0.0，手机可访问）")
    ap.add_argument("--db", default=None, help="数据库文件路径（默认 data/temperatures.db，演示模式为 data/demo.db）")
    args = ap.parse_args(argv)

    config_path = Path(args.config)
    cfg, migrated_legacy, cfg_changed = load_config(config_path, args.port)
    if args.host:
        cfg["host"] = args.host

    if args.check:
        printers = cfg["printers"]
        if not printers:
            print("还没有添加打印机：请先启动程序（Windows 双击 start.bat；Linux 运行 start.sh 或系统服务），打开网页点「＋ 添加打印机」添加后再诊断。")
            return 2
        p = None
        if args.printer:
            p = next((x for x in printers if x["id"] == args.printer), None)
            if p is None:
                print(f"找不到 id 为 {args.printer} 的打印机；当前已添加：" + "、".join(x["id"] for x in printers))
                return 2
        else:
            p = printers[0]
        return run_check(p)

    # 旧版单机配置自动迁移为 printers 列表（先备份原文件，再写回）
    if cfg_changed and not args.demo:
        if config_path.is_file():
            bak = config_path.with_name(f"{config_path.stem}.bak-{datetime.now().strftime('%Y%m%d-%H%M%S')}{config_path.suffix}")
            try:
                shutil.copyfile(config_path, bak)
                log(f"已备份原配置到 {bak.name}")
            except OSError as exc:
                log(f"备份原配置失败（继续）：{exc}")
        try:
            save_printers(config_path, cfg["printers"])
            if migrated_legacy:
                log(f"旧版配置中的打印机已迁入新格式（printers 列表，共 {len(cfg['printers'])} 台），之后无需手动改配置。")
            else:
                log(f"已整理打印机配置并写入 {config_path.name}。")
        except OSError as exc:
            log(f"写入配置失败（继续运行）：{exc}")

    if args.db:
        db_path = Path(args.db)
    else:
        db_path = BASE_DIR / "data" / ("demo.db" if args.demo else "temperatures.db")
    legacy_pid = cfg["printers"][0]["id"] if (migrated_legacy and cfg["printers"]) else ""
    store = Store(db_path, min_gap=int(cfg.get("store_interval", 30)), legacy_pid=legacy_pid)
    if not legacy_pid and len(cfg["printers"]) == 1 and store.has_orphans():
        store.adopt_orphans(cfg["printers"][0]["id"])

    manager = PrinterManager(store, cfg, config_path, demo=args.demo)
    manager.start_all()

    auth = AuthManager(cfg, config_path, demo=args.demo)
    port = int(cfg["port"])
    server = HttpServer((cfg["host"], port), manager, store, args.demo, cfg, auth)
    ip = lan_ip()
    print("=" * 60)
    print("  局域网多3D打印机管理系统已启动" + ("（演示模式）" if args.demo else ""))
    print(f"  本机访问 : http://127.0.0.1:{port}/        （总览；首次打开先进入登录页）")
    print(f"             http://127.0.0.1:{port}/thermo  （温度计）")
    print(f"             http://127.0.0.1:{port}/control （{'控制，演示模式不可用' if args.demo else '控制，默认关闭，需在页面开启'}）")
    print(f"             http://127.0.0.1:{port}/files   （存储卡，只读浏览 / 下载）")
    print(f"             http://127.0.0.1:{port}/account （账户，设置 / 修改密码、退出登录）")
    if cfg["host"] in ("0.0.0.0", "::"):
        print(f"  局域网访问 : http://{ip}:{port}/   （同一 Wi-Fi / 局域网内的手机、电脑打开）")
    if auth.password_set:
        print("  访问密码 : 已设置（登录页需输入密码；登录后可在「账户」修改或退出）")
    else:
        print("  访问密码 : 尚未设置（首次登录无需密码，登录后请到「账户」设置）")
    if args.demo:
        print("  演示打印机 : 2 台（「演示机 · 客厅」A1；未命名 A1 mini）")
    else:
        plist = manager.list_public()
        if plist:
            print(f"  已添加打印机 : {len(plist)} 台 — " + "、".join(
                f"{p['title']}（{p['model_name'] or '型号识别中'} @ {p['ip']}）" for p in plist))
        else:
            print("  还没有添加打印机：打开上面的网址，点「＋ 添加打印机」填写 IP / 序列号 / 访问码即可。")
    print(f"  数据文件 : {db_path}")
    rd = int(cfg.get("retention_days") or 0)
    print(f"  数据保留 : {f'最近 {rd} 天（过期自动清理）' if rd > 0 else '永久保留'}")
    print(f"  采样间隔 : 每 {cfg.get('store_interval', 30)} 秒存一条；轮询打印机每 {cfg.get('poll_interval', 15)} 秒")
    print("  按 Ctrl+C 停止" + ("（服务方式运行时由 systemd / procd 管理）" if os.name != "nt" else ""))
    print("=" * 60)

    _install_shutdown_signals()
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        print("\n正在停止…")
    finally:
        manager.stop_all()
        server.server_close()
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
