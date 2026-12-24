#!/bin/sh
# 拓竹打印机温度计 · Linux systemd 卸载脚本
#
# 用法：sudo sh deploy/linux/uninstall.sh [选项]
#   --app-dir DIR     程序安装目录（默认 /opt/bambu-thermo）
#   --state-dir DIR   配置与数据目录（默认 /var/lib/bambu-thermo）
#   --user NAME       运行服务的系统用户（默认 bambu-thermo）
#   --purge           同时删除配置、历史数据（temperatures.db）和系统用户
#   -h, --help        显示帮助
#
# 默认只停服务、取消开机自启、删除服务单元和程序文件；配置与历史数据保留，
# 方便以后重装或手动备份。加 --purge 才会删除数据目录与系统用户。
set -eu

APP_NAME="bambu-thermo"
APP_DIR="/opt/bambu-thermo"
STATE_DIR="/var/lib/bambu-thermo"
APP_USER="bambu-thermo"
PURGE=0

usage() {
  sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'
}

need_arg() {
  if [ "$2" -lt 2 ] || [ -z "${3:-}" ]; then
    echo "[错误] 参数 $1 需要一个值" >&2
    exit 2
  fi
}

while [ $# -gt 0 ]; do
  case "$1" in
    --app-dir)     need_arg "$1" $# "${2:-}"; APP_DIR="$2"; shift 2 ;;
    --app-dir=*)   APP_DIR="${1#*=}"; shift ;;
    --state-dir)   need_arg "$1" $# "${2:-}"; STATE_DIR="$2"; shift 2 ;;
    --state-dir=*) STATE_DIR="${1#*=}"; shift ;;
    --user)        need_arg "$1" $# "${2:-}"; APP_USER="$2"; shift 2 ;;
    --user=*)      APP_USER="${1#*=}"; shift ;;
    --purge)       PURGE=1; shift ;;
    -h|--help)     usage; exit 0 ;;
    *)             echo "[错误] 未知参数：$1" >&2; usage >&2; exit 2 ;;
  esac
done

if [ "$(id -u)" -ne 0 ]; then
  echo "[错误] 需要 root 权限，请用：sudo sh $0 $*" >&2
  exit 1
fi

if command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ]; then
  systemctl stop "$APP_NAME" >/dev/null 2>&1 || true
  systemctl disable "$APP_NAME" >/dev/null 2>&1 || true
  if [ -f "/etc/systemd/system/$APP_NAME.service" ]; then
    rm -f "/etc/systemd/system/$APP_NAME.service"
    echo "已删除服务单元 /etc/systemd/system/$APP_NAME.service"
  fi
  systemctl daemon-reload || true
  systemctl reset-failed "$APP_NAME" >/dev/null 2>&1 || true
fi

if [ -d "$APP_DIR" ]; then
  rm -rf "$APP_DIR"
  echo "已删除程序目录 $APP_DIR"
else
  echo "程序目录不存在（跳过）：$APP_DIR"
fi

if [ "$PURGE" -eq 1 ]; then
  if [ -d "$STATE_DIR" ]; then
    rm -rf "$STATE_DIR"
    echo "已删除数据目录 $STATE_DIR（配置与历史数据）"
  fi
  if id "$APP_USER" >/dev/null 2>&1; then
    if command -v userdel >/dev/null 2>&1; then
      userdel "$APP_USER" 2>/dev/null || true
    elif command -v deluser >/dev/null 2>&1; then
      deluser "$APP_USER" >/dev/null 2>&1 || true
    fi
    echo "已删除系统用户 $APP_USER"
  fi
  echo "卸载完成（已清除数据与用户）。"
else
  echo
  echo "卸载完成。配置与历史数据仍保留在：$STATE_DIR"
  echo "  - 以后重新安装会自动继续使用这些数据"
  echo "  - 如确认不再需要，可手动删除该目录，或执行：sudo sh $0 --purge"
  echo "  - 系统用户 $APP_USER 也保留着（无登录权限的系统账号）"
fi
