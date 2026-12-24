#!/bin/sh
# 拓竹打印机温度计 · 启动脚本（Linux / 树莓派 / NAS / OpenWrt）
# 用法：./start.sh [--demo | --check | --port 8080 | --config ... 等 app.py 参数]
# 需要 Python 3.9+ 与 paho-mqtt 2.x；首次运行会尝试自动安装 paho-mqtt。
set -u

cd "$(dirname "$0")" || exit 1
SCRIPT_DIR=$(pwd)

# Windows 的 Git Bash / MSYS 环境：请改用 start.bat
case "$(uname -s 2>/dev/null || echo unknown)" in
  MINGW*|MSYS*|CYGWIN*)
    echo "[提示] 检测到 Windows 环境，请直接双击 start.bat 启动。"
    exit 1
    ;;
esac

PYTHON="${PYTHON:-python3}"
if ! command -v "$PYTHON" >/dev/null 2>&1; then
  echo "[错误] 未找到 python3，请先安装 Python 3.9 或更高版本："
  echo "  Debian / Ubuntu / 树莓派：sudo apt install -y python3 python3-venv python3-pip"
  echo "  Fedora / RHEL：          sudo dnf install -y python3 python3-pip"
  echo "  Arch：                   sudo pacman -S python python-pip"
  echo "  Alpine：                 apk add python3 py3-pip"
  echo "  OpenWrt：                opkg update && opkg install python3-light python3-openssl python3-sqlite3 python3-email python3-paho-mqtt"
  exit 1
fi

if ! "$PYTHON" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1; then
  echo "[错误] 需要 Python 3.9 或更高版本，当前：$("$PYTHON" -c 'import sys; print(sys.version.split()[0])' 2>/dev/null || echo 未知)"
  echo "  Debian / Ubuntu 请升级系统 Python；OpenWrt 请使用 21.02 及以上版本（自带 Python 3.9+）。"
  exit 1
fi

# 标准库模块检查（OpenWrt 的 python3-light 拆分了 sqlite3 / ssl 等模块）
MISSING=$("$PYTHON" - <<'PY' 2>/dev/null
import importlib.util
mods = ["ssl", "sqlite3", "ftplib", "http.client", "http.cookies", "smtplib", "concurrent.futures", "email.message", "select", "hashlib", "hmac", "secrets"]
print(" ".join(m for m in mods if importlib.util.find_spec(m) is None))
PY
)
if [ -n "$MISSING" ]; then
  echo "[错误] 缺少 Python 标准库模块：$MISSING"
  echo "  OpenWrt 请安装：opkg update && opkg install python3-light python3-openssl python3-sqlite3 python3-email python3-paho-mqtt"
  echo "  Alpine 请安装：apk add python3 py3-paho-mqtt（sqlite / ssl 通常随 python3 自带）"
  echo "  Debian / Ubuntu 请安装完整的 python3（不要只装 python3-minimal）。"
  exit 1
fi

have_paho2() {
  "$1" -c 'import paho.mqtt.client as m; m.CallbackAPIVersion' >/dev/null 2>&1
}

if ! have_paho2 "$PYTHON"; then
  echo "首次运行：安装依赖 paho-mqtt（需要 2.x）..."
  if "$PYTHON" -m pip install -q -r requirements.txt >/dev/null 2>&1; then
    :
  elif "$PYTHON" -m pip install -q --break-system-packages -r requirements.txt >/dev/null 2>&1; then
    :
  fi
  if ! have_paho2 "$PYTHON"; then
    echo "[错误] 自动安装 paho-mqtt 失败，请手动安装后重试："
    echo "  Debian / Ubuntu：sudo apt install -y python3-pip && python3 -m pip install --break-system-packages -r requirements.txt"
    echo "  Fedora / RHEL：  sudo dnf install -y python3-pip && python3 -m pip install -r requirements.txt"
    echo "  Arch：           sudo pacman -S python-pip && python3 -m pip install -r requirements.txt"
    echo "  Alpine：         apk add py3-paho-mqtt（或 py3-pip 后 pip install paho-mqtt）"
    echo "  OpenWrt：        opkg update && opkg install python3-paho-mqtt（旧版可用 python3-pip 安装）"
    echo "  离线环境：下载 paho-mqtt 2.x 后在项目目录执行 python3 -m pip install --no-index --find-links . paho-mqtt"
    exit 1
  fi
fi

exec "$PYTHON" "$SCRIPT_DIR/app.py" "$@"
