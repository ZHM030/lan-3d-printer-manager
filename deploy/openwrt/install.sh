#!/bin/sh
# 局域网多3D打印机管理系统 · OpenWrt 安装脚本（在路由器上以 root 运行）
#
# 用法：sh /tmp/bambu-thermo/deploy/openwrt/install.sh [选项]
#   --app-dir DIR     程序目录（默认 /usr/share/bambu-thermo）
#   --etc-dir DIR     配置与数据目录（默认 /etc/bambu-thermo）
#   -h, --help        显示帮助
#
# 做的事：检查 / 安装 Python 依赖（opkg 或 apk，缺 python3-paho-mqtt 时回退 pip）→
# 复制程序到 /usr/share/bambu-thermo → 写入 /etc/init.d/bambu-thermo（procd）与
# /etc/config/bambu-thermo（UCI，已有则保留）→ 首次安装写入种子 config.json
# （retention_days=14，自动清理两周前数据，避免占满闪存）→ 设为开机自启并启动。
# 可重复执行用于升级：程序会更新，配置与历史数据保留。
set -eu

APP_NAME="bambu-thermo"
APP_DIR="/usr/share/bambu-thermo"
ETC_DIR="/etc/bambu-thermo"
PYTHON=""

usage() {
  sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'
}

while [ $# -gt 0 ]; do
  case "$1" in
    --app-dir)   APP_DIR="${2:-}"; [ -n "$APP_DIR" ] || { echo "[错误] --app-dir 需要目录" >&2; exit 2; }; shift 2 ;;
    --app-dir=*) APP_DIR="${1#*=}"; shift ;;
    --etc-dir)   ETC_DIR="${2:-}"; [ -n "$ETC_DIR" ] || { echo "[错误] --etc-dir 需要目录" >&2; exit 2; }; shift 2 ;;
    --etc-dir=*) ETC_DIR="${1#*=}"; shift ;;
    -h|--help)   usage; exit 0 ;;
    *)           echo "[错误] 未知参数：$1" >&2; usage >&2; exit 2 ;;
  esac
done

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
SRC_DIR=$(CDPATH= cd -- "$SCRIPT_DIR/../.." && pwd)

if [ "$(id -u)" -ne 0 ]; then
  echo "[错误] 请在路由器上以 root 身份运行（SSH 登录后执行）。" >&2
  exit 1
fi

if [ ! -f "$SRC_DIR/app.py" ] || [ ! -d "$SRC_DIR/static" ]; then
  echo "[错误] 找不到程序文件（$SRC_DIR/app.py 或 static/），请确认完整解压了项目目录。" >&2
  exit 1
fi

if [ ! -f /etc/openwrt_release ]; then
  echo "[提示] 未检测到 /etc/openwrt_release，看起来不是标准 OpenWrt；继续按 OpenWrt 方式安装。" >&2
fi

# ---------------------------------------------------------------- 包管理器
if command -v apk >/dev/null 2>&1; then
  PM="apk"
elif command -v opkg >/dev/null 2>&1; then
  PM="opkg"
else
  echo "[错误] 找不到 opkg / apk，无法安装 Python 依赖。" >&2
  exit 1
fi

pm_update() {
  if [ "$PM" = "apk" ]; then
    apk update >/dev/null 2>&1 || true
  else
    opkg update >/dev/null 2>&1 || true
  fi
}

pm_install() {
  if [ "$PM" = "apk" ]; then
    apk add "$@" >/dev/null 2>&1
  else
    opkg install "$@" >/dev/null 2>&1
  fi
}

have_paho2() {
  "$1" -c 'import paho.mqtt.client as m; m.CallbackAPIVersion' >/dev/null 2>&1
}

# ---------------------------------------------------------------- 1. Python 与依赖
echo "[1/6] 检查 Python 与依赖（包管理器：$PM）..."
if ! command -v python3 >/dev/null 2>&1; then
  echo "      未找到 python3，更新软件源并安装 python3-light python3-openssl python3-sqlite3 python3-email ..."
  pm_update
  if ! pm_install python3-light python3-openssl python3-sqlite3 python3-email; then
    echo "[错误] 安装 python3 相关软件包失败，请检查网络后重试：" >&2
    echo "  $PM update && $PM install python3-light python3-openssl python3-sqlite3 python3-email python3-paho-mqtt" >&2
    exit 1
  fi
fi
PYTHON=$(command -v python3)

if ! "$PYTHON" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)'; then
  echo "[错误] 需要 Python 3.9+，当前是 $("$PYTHON" -c 'import sys; print(sys.version.split()[0])' 2>/dev/null || echo 未知)。" >&2
  echo "  OpenWrt 21.02 及以上自带 Python 3.9+，请升级固件或使用新版软件源。" >&2
  exit 1
fi

MISSING=$("$PYTHON" - <<'PY'
import importlib.util
mods = ["ssl", "sqlite3", "ftplib", "http.client", "http.cookies", "smtplib", "concurrent.futures", "email.message", "select", "hashlib", "hmac", "secrets"]
print(" ".join(m for m in mods if importlib.util.find_spec(m) is None))
PY
)
if [ -n "$MISSING" ]; then
  echo "      缺少标准库模块：$MISSING ，通过 $PM 安装 ..."
  pm_update
  pm_install python3-light python3-openssl python3-sqlite3 python3-email || true
  MISSING=$("$PYTHON" - <<'PY'
import importlib.util
mods = ["ssl", "sqlite3", "ftplib", "http.client", "http.cookies", "smtplib", "concurrent.futures", "email.message", "select", "hashlib", "hmac", "secrets"]
print(" ".join(m for m in mods if importlib.util.find_spec(m) is None))
PY
)
  if [ -n "$MISSING" ]; then
    echo "[错误] 仍缺少模块：$MISSING" >&2
    echo "  请手动安装：$PM update && $PM install python3-light python3-openssl python3-sqlite3 python3-email" >&2
    exit 1
  fi
fi

if ! have_paho2 "$PYTHON"; then
  echo "      安装 paho-mqtt 2.x（优先软件包 python3-paho-mqtt）..."
  pm_update
  pm_install python3-paho-mqtt || true
fi

if ! have_paho2 "$PYTHON"; then
  # 软件源里没有 python3-paho-mqtt（旧版本或精简源）：回退到 pip 安装纯 Python 包
  echo "      软件源中没有可用的 python3-paho-mqtt，改为 pip 安装 ..."
  if ! "$PYTHON" -m pip --version >/dev/null 2>&1; then
    pm_update
    pm_install python3-pip || true
  fi
  "$PYTHON" -m pip install --disable-pip-version-check -q paho-mqtt >/dev/null 2>&1 \
    || "$PYTHON" -m pip install --disable-pip-version-check -q --break-system-packages paho-mqtt >/dev/null 2>&1 \
    || true
fi

if ! have_paho2 "$PYTHON"; then
  echo "[错误] paho-mqtt 2.x 安装失败。请手动执行其一后重新运行本脚本：" >&2
  echo "  1) $PM update && $PM install python3-paho-mqtt" >&2
  echo "  2) $PM install python3-pip && python3 -m pip install paho-mqtt" >&2
  exit 1
fi
echo "      Python $("$PYTHON" -c 'import sys; print(sys.version.split()[0])') + 模块 + paho-mqtt 2.x 已就绪 ✓"

# ---------------------------------------------------------------- 2. 复制程序
echo "[2/6] 安装程序到 $APP_DIR ..."
mkdir -p "$APP_DIR"
cp "$SRC_DIR/app.py" "$APP_DIR/app.py"
cp "$SRC_DIR/requirements.txt" "$APP_DIR/requirements.txt"
cp "$SRC_DIR/README.md" "$APP_DIR/README.md"
cp "$SRC_DIR/start.sh" "$APP_DIR/start.sh"
chmod 755 "$APP_DIR/app.py" "$APP_DIR/start.sh"
rm -rf "$APP_DIR/static.new"
cp -r "$SRC_DIR/static" "$APP_DIR/static.new"
rm -rf "$APP_DIR/static"
mv "$APP_DIR/static.new" "$APP_DIR/static"
chmod -R u=rwX,go=rX "$APP_DIR/static"

# ---------------------------------------------------------------- 3. 配置与数据
echo "[3/6] 准备配置目录 $ETC_DIR（首次安装自带 retention_days=14）..."
mkdir -p "$ETC_DIR"
chmod 700 "$ETC_DIR"
if [ ! -f "$ETC_DIR/config.json" ]; then
  cp "$SRC_DIR/deploy/openwrt/config.seed.json" "$ETC_DIR/config.json"
  chmod 600 "$ETC_DIR/config.json"
  echo "      已写入种子配置 $ETC_DIR/config.json（历史数据保留 14 天，可在其中改 retention_days，0 为永久保留）"
else
  echo "      已有 $ETC_DIR/config.json，保留现有打印机与历史数据"
  chmod 600 "$ETC_DIR/config.json"
fi

# ---------------------------------------------------------------- 4. 服务脚本
echo "[4/6] 安装 procd 服务脚本 /etc/init.d/$APP_NAME 与 UCI 配置 /etc/config/$APP_NAME ..."
cp "$SRC_DIR/deploy/openwrt/bambu-thermo.init" "/etc/init.d/$APP_NAME"
chmod 755 "/etc/init.d/$APP_NAME"
if [ ! -f "/etc/config/$APP_NAME" ]; then
  cp "$SRC_DIR/deploy/openwrt/bambu-thermo.uci" "/etc/config/$APP_NAME"
  chmod 600 "/etc/config/$APP_NAME"
else
  echo "      已有 /etc/config/$APP_NAME，保留现有设置"
fi

# 自定义了 --app-dir / --etc-dir 时同步改写 init 脚本里的默认路径
if [ "$APP_DIR" != "/usr/share/bambu-thermo" ] || [ "$ETC_DIR" != "/etc/bambu-thermo" ]; then
  sed -i -e "s|^APP_DIR=.*|APP_DIR=\"$APP_DIR\"|" "/etc/init.d/$APP_NAME"
  if [ "$ETC_DIR" != "/etc/bambu-thermo" ]; then
    sed -i -e "s|/etc/bambu-thermo|$ETC_DIR|g" "/etc/config/$APP_NAME"
  fi
fi

# LuCI「服务」菜单入口（装了 LuCI 才加，点击跳转到本系统端口）
LUCI_CTRL="/usr/lib/lua/luci/controller/bambu-thermo.lua"
if [ -d "/usr/lib/lua/luci/controller" ]; then
  cp "$SRC_DIR/deploy/openwrt/luci-controller.lua" "$LUCI_CTRL"
  chmod 644 "$LUCI_CTRL"
  rm -f /tmp/luci-indexcache /tmp/luci-indexcache.*
  if [ -x "/etc/init.d/uhttpd" ]; then
    /etc/init.d/uhttpd restart >/dev/null 2>&1 || true
  fi
  echo "      已添加 LuCI「服务」菜单入口：$LUCI_CTRL"
fi

# ---------------------------------------------------------------- 5. 启动
echo "[5/6] 设为开机自启并启动 ..."
"/etc/init.d/$APP_NAME" enable
if ! "/etc/init.d/$APP_NAME" restart; then
  echo "[错误] 服务启动命令失败，日志：" >&2
  logread -e "$APP_NAME" 2>/dev/null | tail -n 20 >&2 || true
  exit 1
fi

# 生效端口：UCI 里显式设置了 port 则以 UCI 为准，否则读 config.json
EFF_PORT=$("$PYTHON" - "$ETC_DIR/config.json" <<'PY' 2>/dev/null || echo 8080
import json, sys
try:
    with open(sys.argv[1], encoding="utf-8-sig") as f:
        print(int(json.load(f).get("port", 8080) or 8080))
except Exception:
    print(8080)
PY
)
UCI_PORT=$(uci -q get "$APP_NAME.main.port" 2>/dev/null || true)
[ -n "$UCI_PORT" ] && EFF_PORT="$UCI_PORT"

echo "[6/6] 等待服务监听 127.0.0.1:$EFF_PORT ..."
started=0
i=0
while [ "$i" -lt 15 ]; do
  if "$PYTHON" - "$EFF_PORT" <<'PY'
import socket, sys
try:
    s = socket.create_connection(("127.0.0.1", int(sys.argv[1])), timeout=0.5)
    s.close()
except OSError:
    raise SystemExit(1)
PY
  then
    started=1
    break
  fi
  i=$((i + 1))
  sleep 1
done
if [ "$started" -ne 1 ]; then
  echo "[错误] 服务未能在 $EFF_PORT 端口监听，最近日志：" >&2
  logread -e "$APP_NAME" 2>/dev/null | tail -n 25 >&2 || true
  echo "  也可手动查看：$PYTHON $APP_DIR/app.py --config $ETC_DIR/config.json --db $ETC_DIR/temperatures.db" >&2
  exit 1
fi

# 尽力获取 LAN 口 IP 用于提示访问地址
IP=$(uci -q get network.lan.ipaddr 2>/dev/null || true)
case "$IP" in ""|dhcp|none) IP="" ;; esac
if [ -z "$IP" ] && command -v jsonfilter >/dev/null 2>&1; then
  IP=$(ubus call network.interface.lan status 2>/dev/null | jsonfilter -e '@["ipv4-address"][0].address' 2>/dev/null || true)
fi

echo
echo "================ 安装完成 ================"
echo " 本机访问    : http://127.0.0.1:$EFF_PORT/"
echo " 局域网访问  : http://${IP:-<路由器IP>}:$EFF_PORT/"
echo " 配置文件    : $ETC_DIR/config.json（网页里添加打印机会自动写入）"
echo " 数据库      : $ETC_DIR/temperatures.db（SQLite，保留期 retention_days=14）"
echo " 服务脚本    : /etc/init.d/$APP_NAME（procd，已设为开机自启）"
echo
echo " 打开网页后点「＋ 添加打印机」添加设备（支持扫描局域网，也可手动填 IP / 序列号 / 访问码）。"
echo
echo " 常用命令："
echo "   /etc/init.d/$APP_NAME restart        # 重启服务"
echo "   /etc/init.d/$APP_NAME stop           # 停止"
echo "   logread -e $APP_NAME                 # 查看日志"
echo "   uci show $APP_NAME                   # 查看服务配置（端口 / 数据库路径 / 开关）"
echo "   连接诊断：$PYTHON $APP_DIR/app.py --config $ETC_DIR/config.json --check"
echo "   卸载：sh $SRC_DIR/deploy/openwrt/uninstall.sh"
echo
echo " 存储提示：数据库默认在 $ETC_DIR（overlay 闪存），14 天约几 MB～十几 MB；"
echo "   闪存紧张可把 /etc/config/$APP_NAME 的 db 指到 U 盘（如 /mnt/sda1/bambu-thermo/temperatures.db），"
echo "   或把 config.json 的 retention_days 改小；改完执行 /etc/init.d/$APP_NAME restart。"
echo " 安全提示：首次打开网页免密登录，请到「账户」设置访问密码；不要在防火墙把 $EFF_PORT 端口转发到公网（控制页可操作打印机）。"
echo "=========================================="
