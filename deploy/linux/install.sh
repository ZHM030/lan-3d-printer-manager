#!/bin/sh
# 拓竹打印机温度计 · Linux systemd 安装脚本
# 适用：Debian / Ubuntu / 树莓派 OS / Fedora / Arch 等使用 systemd 的发行版
#
# 用法：sudo sh deploy/linux/install.sh [选项]
#   --port N          设置网页端口（默认 8080，写入 config.json 的 port）
#   --app-dir DIR     程序安装目录（默认 /opt/bambu-thermo）
#   --state-dir DIR   配置与数据目录（默认 /var/lib/bambu-thermo）
#   --user NAME       运行服务的系统用户（默认 bambu-thermo）
#   --no-start        只安装并设为开机自启，不立即启动
#   -h, --help        显示帮助
#
# 脚本做的事情：检查 Python 3.9+ 与标准库模块 → 复制程序到 --app-dir →
# 缺 paho-mqtt 2.x 时在程序目录建独立虚拟环境 .venv 并安装（不污染系统 Python）→
# 创建系统用户与数据目录 → 写入 /etc/systemd/system/bambu-thermo.service →
# 设置开机自启并启动。可重复执行（升级时重新运行即可，配置与历史数据保留）。
set -eu

APP_NAME="bambu-thermo"
APP_DIR="/opt/bambu-thermo"
STATE_DIR="/var/lib/bambu-thermo"
APP_USER="bambu-thermo"
PORT=""
START_NOW=1

usage() {
  sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'
}

need_arg() {
  if [ "$2" -lt 2 ] || [ -z "${3:-}" ]; then
    echo "[错误] 参数 $1 需要一个值" >&2
    exit 2
  fi
}

while [ $# -gt 0 ]; do
  case "$1" in
    --port)      need_arg "$1" $# "${2:-}"; PORT="$2"; shift 2 ;;
    --port=*)    PORT="${1#*=}"; shift ;;
    --app-dir)   need_arg "$1" $# "${2:-}"; APP_DIR="$2"; shift 2 ;;
    --app-dir=*) APP_DIR="${1#*=}"; shift ;;
    --state-dir) need_arg "$1" $# "${2:-}"; STATE_DIR="$2"; shift 2 ;;
    --state-dir=*) STATE_DIR="${1#*=}"; shift ;;
    --user)      need_arg "$1" $# "${2:-}"; APP_USER="$2"; shift 2 ;;
    --user=*)    APP_USER="${1#*=}"; shift ;;
    --no-start)  START_NOW=0; shift ;;
    -h|--help)   usage; exit 0 ;;
    *)           echo "[错误] 未知参数：$1" >&2; usage >&2; exit 2 ;;
  esac
done

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
SRC_DIR=$(CDPATH= cd -- "$SCRIPT_DIR/../.." && pwd)

if [ "$(id -u)" -ne 0 ]; then
  echo "[错误] 需要 root 权限，请用：sudo sh $0 $*" >&2
  exit 1
fi

if ! command -v systemctl >/dev/null 2>&1 || [ ! -d /run/systemd/system ]; then
  echo "[错误] 当前系统没有运行 systemd，无法安装为系统服务。" >&2
  echo "  - 其他 init 系统（Alpine / OpenWrt / 容器）可直接运行：./start.sh" >&2
  echo "  - OpenWrt 请用：sh deploy/openwrt/install.sh" >&2
  exit 1
fi

if [ ! -f "$SRC_DIR/app.py" ] || [ ! -d "$SRC_DIR/static" ]; then
  echo "[错误] 找不到程序文件（$SRC_DIR/app.py 或 static/），请在解压后的项目目录内运行本脚本。" >&2
  exit 1
fi

if [ -n "$PORT" ]; then
  case "$PORT" in
    *[!0-9]*) echo "[错误] --port 必须是 1-65535 的数字：$PORT" >&2; exit 2 ;;
  esac
  if [ "$PORT" -lt 1 ] || [ "$PORT" -gt 65535 ]; then
    echo "[错误] --port 必须是 1-65535 的数字：$PORT" >&2
    exit 2
  fi
fi

# ---------------------------------------------------------------- 1. Python
PY=$(command -v python3 || true)
if [ -z "$PY" ]; then
  echo "[错误] 未找到 python3，请先安装 Python 3.9 或更高版本：" >&2
  echo "  Debian / Ubuntu / 树莓派：sudo apt update && sudo apt install -y python3 python3-venv python3-pip" >&2
  echo "  Fedora / RHEL：          sudo dnf install -y python3 python3-pip" >&2
  echo "  Arch：                   sudo pacman -S python python-pip" >&2
  exit 1
fi
if ! "$PY" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)'; then
  echo "[错误] 需要 Python 3.9 或更高版本，当前：$("$PY" -c 'import sys; print(sys.version.split()[0])')" >&2
  exit 1
fi
PY_VER=$("$PY" -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])')

MISSING=$("$PY" - <<'PY'
import importlib.util
mods = ["ssl", "sqlite3", "ftplib", "http.client", "smtplib", "concurrent.futures", "email.message", "select"]
print(" ".join(m for m in mods if importlib.util.find_spec(m) is None))
PY
)
if [ -n "$MISSING" ]; then
  echo "[错误] Python $PY_VER 缺少标准库模块：$MISSING" >&2
  echo "  请安装完整的 python3（Debian / Ubuntu 不要只装 python3-minimal）。" >&2
  exit 1
fi

have_paho2() {
  "$1" -c 'import paho.mqtt.client as m; m.CallbackAPIVersion' >/dev/null 2>&1
}

# ---------------------------------------------------------------- 2. 复制程序
echo "[1/5] 安装程序文件到 $APP_DIR ..."
install -d -m 0755 "$APP_DIR"
install -m 0755 "$SRC_DIR/app.py" "$APP_DIR/app.py"
install -m 0644 "$SRC_DIR/requirements.txt" "$APP_DIR/requirements.txt"
install -m 0644 "$SRC_DIR/README.md" "$APP_DIR/README.md"
install -m 0644 "$SRC_DIR/start.sh" "$APP_DIR/start.sh"
rm -rf "$APP_DIR/static.new"
cp -R "$SRC_DIR/static" "$APP_DIR/static.new"
rm -rf "$APP_DIR/static"
mv "$APP_DIR/static.new" "$APP_DIR/static"
chmod -R u=rwX,go=rX "$APP_DIR/static"

# ---------------------------------------------------------------- 3. 依赖
RUN_PY="$PY"
if have_paho2 "$PY"; then
  echo "[2/5] 系统 Python $PY_VER 已有 paho-mqtt 2.x，直接使用。"
elif [ -x "$APP_DIR/.venv/bin/python" ] && have_paho2 "$APP_DIR/.venv/bin/python"; then
  RUN_PY="$APP_DIR/.venv/bin/python"
  echo "[2/5] 复用已有虚拟环境 $APP_DIR/.venv（paho-mqtt 2.x）。"
else
  echo "[2/5] 安装依赖 paho-mqtt 2.x（优先使用项目内虚拟环境 $APP_DIR/.venv）..."
  if [ ! -x "$APP_DIR/.venv/bin/python" ]; then
    "$PY" -m venv "$APP_DIR/.venv" >/dev/null 2>&1 || true
  fi
  if [ -x "$APP_DIR/.venv/bin/python" ]; then
    if "$APP_DIR/.venv/bin/python" -m pip install -q --disable-pip-version-check -r "$APP_DIR/requirements.txt" >/dev/null 2>&1 \
        && have_paho2 "$APP_DIR/.venv/bin/python"; then
      RUN_PY="$APP_DIR/.venv/bin/python"
    fi
  fi
  if [ "$RUN_PY" = "$PY" ]; then
    # 没装 python3-venv 或虚拟环境安装失败：退回系统 pip
    "$PY" -m pip install -q -r "$APP_DIR/requirements.txt" >/dev/null 2>&1 \
      || "$PY" -m pip install -q --break-system-packages -r "$APP_DIR/requirements.txt" >/dev/null 2>&1 \
      || true
    if have_paho2 "$PY"; then
      RUN_PY="$PY"
    else
      echo "[错误] 无法安装 paho-mqtt 2.x（需要联网）。请检查网络后重试，或手动安装：" >&2
      echo "  1) sudo apt install -y python3-venv python3-pip     # Debian / Ubuntu / 树莓派" >&2
      echo "  2) $PY -m pip install paho-mqtt" >&2
      echo "  然后再运行一次本脚本。" >&2
      exit 1
    fi
  fi
  echo "     已就绪：$RUN_PY"
fi

# ---------------------------------------------------------------- 4. 用户与目录
echo "[3/5] 准备系统用户与数据目录 $STATE_DIR ..."
NOLOGIN=$(command -v nologin 2>/dev/null || echo /bin/false)
if ! id "$APP_USER" >/dev/null 2>&1; then
  if command -v useradd >/dev/null 2>&1; then
    useradd --system --home-dir "$STATE_DIR" --no-create-home --shell "$NOLOGIN" "$APP_USER" 2>/dev/null \
      || useradd -r -d "$STATE_DIR" -s "$NOLOGIN" "$APP_USER"
  elif command -v adduser >/dev/null 2>&1; then
    adduser -S -D -H -h "$STATE_DIR" -s "$NOLOGIN" "$APP_USER"
  else
    echo "[错误] 无法创建系统用户 $APP_USER（缺少 useradd / adduser）。" >&2
    exit 1
  fi
  echo "  已创建系统用户：$APP_USER"
else
  echo "  系统用户已存在：$APP_USER"
fi
APP_GROUP=$(id -gn "$APP_USER")
install -d -m 0750 -o "$APP_USER" -g "$APP_GROUP" "$STATE_DIR"
chown -R "$APP_USER:$APP_GROUP" "$STATE_DIR"

CFG="$STATE_DIR/config.json"
if [ ! -f "$CFG" ]; then
  printf '{}\n' > "$CFG"
fi
if [ -n "$PORT" ]; then
  "$PY" - "$CFG" "$PORT" <<'PY'
import json, sys
path, port = sys.argv[1], int(sys.argv[2])
try:
    with open(path, encoding="utf-8-sig") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        data = {}
except Exception:
    data = {}
data["port"] = port
with open(path, "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False, indent=2)
    f.write("\n")
PY
  echo "  已把网页端口写入 $CFG：$PORT"
fi
chown "$APP_USER:$APP_GROUP" "$CFG"
chmod 0600 "$CFG"

# ---------------------------------------------------------------- 5. systemd
echo "[4/5] 写入 systemd 服务单元 ..."
UNIT_DST="/etc/systemd/system/$APP_NAME.service"
sed -e "s|@PYTHON@|$RUN_PY|g" \
    -e "s|@APP_DIR@|$APP_DIR|g" \
    -e "s|@STATE_DIR@|$STATE_DIR|g" \
    -e "s|@USER@|$APP_USER|g" \
    -e "s|@GROUP@|$APP_GROUP|g" \
    "$SRC_DIR/deploy/linux/bambu-thermo.service.in" > "$UNIT_DST"
chmod 0644 "$UNIT_DST"
systemctl daemon-reload
systemctl enable "$APP_NAME" >/dev/null 2>&1 || systemctl enable "$APP_NAME"

echo "[5/5] 启动服务 ..."
if [ "$START_NOW" -eq 1 ]; then
  if ! systemctl restart "$APP_NAME"; then
    echo "[错误] 服务启动命令失败，请查看日志：journalctl -u $APP_NAME -n 50 --no-pager" >&2
    exit 1
  fi
  sleep 1
  if systemctl is-active --quiet "$APP_NAME"; then
    echo "  服务已启动 ✓"
  else
    echo "[错误] 服务没有保持运行，最近日志：" >&2
    journalctl -u "$APP_NAME" -n 20 --no-pager >&2 || true
    exit 1
  fi
else
  echo "  已设为开机自启（--no-start，未立即启动；之后执行：sudo systemctl start $APP_NAME）"
fi

EFF_PORT=$("$PY" - "$CFG" <<'PY' 2>/dev/null || echo 8080
import json, sys
try:
    with open(sys.argv[1], encoding="utf-8-sig") as f:
        print(int(json.load(f).get("port", 8080) or 8080))
except Exception:
    print(8080)
PY
)
IP=$(hostname -I 2>/dev/null | awk '{print $1}')
if [ -z "${IP:-}" ]; then
  IP=$(ip -4 addr show scope global 2>/dev/null | awk '/inet /{sub(/\/.*/,"",$2); print $2; exit}' || true)
fi

echo
echo "================ 安装完成 ================"
echo " 本机访问    : http://127.0.0.1:$EFF_PORT/"
echo " 局域网访问  : http://${IP:-<本机IP>}:$EFF_PORT/"
echo " 配置文件    : $CFG"
echo " 数据目录    : $STATE_DIR （SQLite：temperatures.db）"
echo " Python      : $RUN_PY（$PY_VER）"
echo
echo " 打开网页后点「＋ 添加打印机」添加设备（配置会自动写回 config.json）。"
echo
echo " 常用命令："
echo "   sudo systemctl status $APP_NAME"
echo "   sudo journalctl -u $APP_NAME -f"
echo "   sudo systemctl restart $APP_NAME"
echo "   连接诊断：sudo -u $APP_USER $RUN_PY $APP_DIR/app.py --config $CFG --check"
echo "   卸载：sudo sh $SRC_DIR/deploy/linux/uninstall.sh"
echo
echo " 如果手机 / 其他电脑打不开，请在防火墙放行局域网访问（例如 ufw）："
echo "   sudo ufw allow from 192.168.0.0/16 to any port $EFF_PORT proto tcp"
echo " 请只在局域网使用，不要把 $EFF_PORT 端口映射到公网（控制页可操作打印机）。"
echo "=========================================="
