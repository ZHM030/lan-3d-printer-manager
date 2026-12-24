#!/bin/sh
# 拓竹打印机温度计 · OpenWrt 卸载脚本（在路由器上以 root 运行）
#
# 用法：sh /tmp/bambu-thermo/deploy/openwrt/uninstall.sh [选项]
#   --app-dir DIR     程序目录（默认 /usr/share/bambu-thermo）
#   --etc-dir DIR     配置与数据目录（默认 /etc/bambu-thermo）
#   --purge           同时删除配置、历史数据与 UCI 配置
#   -h, --help        显示帮助
#
# 默认只停服务、取消开机自启、删除程序与 /etc/init.d/bambu-thermo；
# /etc/bambu-thermo（打印机配置与历史数据）和 /etc/config/bambu-thermo 保留，便于重装。
# Python 软件包（python3-*）不会自动卸载，需要时自行 opkg remove / apk del。
set -eu

APP_NAME="bambu-thermo"
APP_DIR="/usr/share/bambu-thermo"
ETC_DIR="/etc/bambu-thermo"
PURGE=0

usage() {
  sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'
}

while [ $# -gt 0 ]; do
  case "$1" in
    --app-dir)   APP_DIR="${2:-}"; [ -n "$APP_DIR" ] || { echo "[错误] --app-dir 需要目录" >&2; exit 2; }; shift 2 ;;
    --app-dir=*) APP_DIR="${1#*=}"; shift ;;
    --etc-dir)   ETC_DIR="${2:-}"; [ -n "$ETC_DIR" ] || { echo "[错误] --etc-dir 需要目录" >&2; exit 2; }; shift 2 ;;
    --etc-dir=*) ETC_DIR="${1#*=}"; shift ;;
    --purge)     PURGE=1; shift ;;
    -h|--help)   usage; exit 0 ;;
    *)           echo "[错误] 未知参数：$1" >&2; usage >&2; exit 2 ;;
  esac
done

if [ "$(id -u)" -ne 0 ]; then
  echo "[错误] 请在路由器上以 root 身份运行。" >&2
  exit 1
fi

if [ -x "/etc/init.d/$APP_NAME" ]; then
  "/etc/init.d/$APP_NAME" stop >/dev/null 2>&1 || true
  "/etc/init.d/$APP_NAME" disable >/dev/null 2>&1 || true
  rm -f "/etc/init.d/$APP_NAME"
  echo "已停止服务并删除 /etc/init.d/$APP_NAME"
fi

if [ -d "$APP_DIR" ]; then
  rm -rf "$APP_DIR"
  echo "已删除程序目录 $APP_DIR"
else
  echo "程序目录不存在（跳过）：$APP_DIR"
fi

if [ -f "/usr/lib/lua/luci/controller/bambu-thermo.lua" ]; then
  rm -f "/usr/lib/lua/luci/controller/bambu-thermo.lua"
  rm -f /tmp/luci-indexcache /tmp/luci-indexcache.*
  [ -x "/etc/init.d/uhttpd" ] && /etc/init.d/uhttpd restart >/dev/null 2>&1 || true
  echo "已删除 LuCI「服务」菜单入口"
fi

if [ "$PURGE" -eq 1 ]; then
  rm -rf "$ETC_DIR"
  rm -f "/etc/config/$APP_NAME"
  echo "已删除 $ETC_DIR（打印机配置与历史数据）和 /etc/config/$APP_NAME"
  echo "卸载完成（已清除配置与数据）。"
else
  echo
  echo "卸载完成。以下内容仍保留："
  echo "  - $ETC_DIR（打印机配置 config.json 与历史数据 temperatures.db）"
  echo "  - /etc/config/$APP_NAME（服务配置）"
  echo "  以后重新运行 install.sh 会继续沿用；如确认不再需要，执行：sh $0 --purge"
fi
