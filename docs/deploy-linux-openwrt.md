# Linux 与 OpenWrt 部署指南

本文说明如何把 Bambu Thermo（`bambu-thermo`）部署到 Linux 主机（树莓派 / NAS / 小主机 / 云主机以外的局域网主机）和 OpenWrt 路由器上长期运行。Windows 的用法见 [README](../README.md) 第 5 节。

- 程序为单文件 Python（`app.py`）+ 静态前端，**只依赖 `paho-mqtt` 2.x**，其余全部是标准库（`sqlite3`、`ssl`、`ftplib`、`http.server` 等）。
- 需要 **Python 3.9 或更高版本**（代码使用了 `from __future__ import annotations` 与 3.7+ 标准库；OpenWrt 21.02 起满足）。
- 服务默认监听 `0.0.0.0:8080`，**首次打开需经过登录页**：首次使用默认无需密码（登录页点「进入系统（无需密码）」），进入后请到「账户」页（`/account`）设置访问密码；设置后所有页面与接口都需要登录（单个共享口令，局域网 HTTP 明文传输）。**仍只在局域网使用，不要把端口映射到公网**（登录后开启控制即可操作打印机，需要外网访问请走 VPN / HTTPS 反代）。

## 1. 两种部署方式对照

| 项目 | Linux（systemd） | OpenWrt（procd） |
| --- | --- | --- |
| 一键安装脚本 | `deploy/linux/install.sh` | `deploy/openwrt/install.sh` |
| 程序目录 | `/opt/bambu-thermo` | `/usr/share/bambu-thermo` |
| 配置与数据库 | `/var/lib/bambu-thermo/` | `/etc/bambu-thermo/` |
| 服务定义 | `/etc/systemd/system/bambu-thermo.service` | `/etc/init.d/bambu-thermo`（procd） |
| 服务配置 | 改 `config.json` 或环境变量 | `/etc/config/bambu-thermo`（UCI）+ `config.json` |
| 运行用户 | 专用系统用户 `bambu-thermo` | `root`（OpenWrt 惯例） |
| 依赖安装 | 系统已有 paho-mqtt 2.x 则直接用；否则在 `/opt/bambu-thermo/.venv` 建虚拟环境安装 | `opkg` / `apk` 安装 `python3-light python3-openssl python3-sqlite3 python3-paho-mqtt`；缺包时回退 `python3-pip` |
| 默认数据保留 | 永久（`retention_days: 0`） | 14 天（种子配置 `retention_days: 14`，保护闪存） |
| 启停 | `systemctl start\|stop\|restart bambu-thermo` | `/etc/init.d/bambu-thermo start\|stop\|restart` |
| 日志 | `journalctl -u bambu-thermo` | `logread -e bambu-thermo` |
| 卸载 | `deploy/linux/uninstall.sh`（`--purge` 清数据） | `deploy/openwrt/uninstall.sh`（`--purge` 清数据） |

## 2. Linux（systemd）部署

### 2.1 一键安装

```bash
# 把整个项目目录拷到主机上，例如 /home/pi/bambu-thermo
cd bambu-thermo
sudo sh deploy/linux/install.sh
```

常用参数（`sudo sh deploy/linux/install.sh --help` 可查看）：

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `--port N` | 不修改（`config.json` 默认 8080） | 把网页端口写入 `<state-dir>/config.json` |
| `--app-dir DIR` | `/opt/bambu-thermo` | 程序安装目录 |
| `--state-dir DIR` | `/var/lib/bambu-thermo` | 配置与数据库目录 |
| `--user NAME` | `bambu-thermo` | 运行服务的系统用户 |
| `--no-start` | 否 | 只安装、设为开机自启，不立即启动 |

脚本执行流程（`[1/5]`–`[5/5]`）：

1. 检查 `python3` ≥ 3.9 以及标准库 `ssl / sqlite3 / ftplib / http.client / smtplib / concurrent.futures / email.message / select`；不满足时给出对应发行版的安装命令并退出。
2. 把 `app.py`、`requirements.txt`、`README.md`、`start.sh`、`static/` 复制到 `--app-dir`（升级时 `.venv` 与数据不受影响）。
3. 检查 paho-mqtt 2.x：系统 Python 已有则直接使用；否则 `python3 -m venv <app-dir>/.venv` 并 `pip install -r requirements.txt`；虚拟环境不可用时退回系统 pip（普通安装失败会再带 `--break-system-packages` 重试）。仍然缺失时打印手动安装方法并退出。
4. 创建系统用户（`useradd --system`，无登录 shell），建立数据目录（`0750`，归属服务用户）；首次安装生成空的 `config.json`（`0600`），指定 `--port` 时写入端口。
5. 用 `deploy/linux/bambu-thermo.service.in` 生成 `/etc/systemd/system/bambu-thermo.service`，`daemon-reload`、`enable`、`restart`，并等待 1 秒确认服务处于 active；最后打印本机 / 局域网地址与常用命令。

服务单元要点：

- `ExecStart=<python> <app-dir>/app.py --config <state-dir>/config.json --db <state-dir>/temperatures.db`（`<python>` 可能是 `.venv/bin/python`，取决于安装时的选择）。
- `StateDirectory=bambu-thermo`：systemd 在启动时确保 `/var/lib/bambu-thermo` 存在并归属服务用户；配合 `ProtectSystem=strict`，它是进程**唯一**可写的目录。
- 安全加固：`NoNewPrivileges`、`PrivateTmp`、`ProtectSystem=strict`、`ProtectHome`、`ProtectKernelTunables`、`ProtectKernelModules`、`ProtectControlGroups`、`RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX`、`RestrictNamespaces`、`RestrictSUIDSGID`、`LockPersonality`。
- `TimeoutStopSec=20`；停止时 systemd 发 `SIGTERM`，程序收尾后正常退出（见第 4 节）。`Restart=on-failure`、`RestartSec=5`：异常退出 5 秒后自动拉起。

### 2.2 升级、日志与日常命令

```bash
# 升级：用新版本文件覆盖项目目录后重新执行安装脚本（可重复执行）
sudo sh deploy/linux/install.sh

sudo systemctl status bambu-thermo
sudo systemctl restart bambu-thermo
sudo journalctl -u bambu-thermo -f          # 实时日志
sudo journalctl -u bambu-thermo -n 100 --no-pager
```

连接诊断（用安装时的解释器；如果安装时用的是系统 Python，把 `.venv/bin/python` 换成 `python3`）：

```bash
sudo -u bambu-thermo /opt/bambu-thermo/.venv/bin/python /opt/bambu-thermo/app.py \
  --config /var/lib/bambu-thermo/config.json --check
# 指定打印机：追加 --printer <id>
```

忘记访问密码时（重置为首次免密，随后重新在「账户」页设密）：

```bash
sudo systemctl stop bambu-thermo
sudo -u bambu-thermo python3 -c "import json,io; p='/var/lib/bambu-thermo/config.json'; d=json.load(io.open(p,encoding='utf-8')); d.setdefault('auth',{})['password']=''; io.open(p,'w',encoding='utf-8').write(json.dumps(d,ensure_ascii=False,indent=2))"
sudo systemctl start bambu-thermo
```

访问密码以 PBKDF2 哈希保存在 `/var/lib/bambu-thermo/config.json` 的 `auth.password`（`0600`，服务用户 `bambu-thermo` 所有，不要用 root 直接覆盖整个文件导致属主变化）；`auth.secret` 是登录 Cookie 的签名密钥，改密码时自动轮换。

防火墙放行局域网（任选其一）：

```bash
sudo ufw allow from 192.168.0.0/16 to any port 8080 proto tcp        # ufw
sudo firewall-cmd --permanent --add-rich-rule='rule family=ipv4 source address=192.168.0.0/16 port port=8080 protocol=tcp accept' && sudo firewall-cmd --reload   # firewalld
```

### 2.3 手动安装（不想运行 install.sh 时）

```bash
# 1) 用户与目录
sudo useradd --system --home-dir /var/lib/bambu-thermo --no-create-home --shell /usr/sbin/nologin bambu-thermo || true
sudo install -d -m 0755 /opt/bambu-thermo
sudo cp -r app.py requirements.txt README.md start.sh static /opt/bambu-thermo/
sudo install -d -m 0750 -o bambu-thermo -g bambu-thermo /var/lib/bambu-thermo

# 2) 依赖（二选一）：系统已装 paho-mqtt 2.x，或建虚拟环境
sudo python3 -m venv /opt/bambu-thermo/.venv
sudo /opt/bambu-thermo/.venv/bin/pip install -r /opt/bambu-thermo/requirements.txt

# 3) 初始配置
printf '{}\n' | sudo tee /var/lib/bambu-thermo/config.json >/dev/null
sudo chown bambu-thermo:bambu-thermo /var/lib/bambu-thermo/config.json
sudo chmod 600 /var/lib/bambu-thermo/config.json

# 4) 服务单元（按实际路径 / 用户 / Python 替换占位符；下面的 sed 与 install.sh 等价）
sudo sed -e 's|@PYTHON@|/opt/bambu-thermo/.venv/bin/python|g' \
         -e 's|@APP_DIR@|/opt/bambu-thermo|g' \
         -e 's|@STATE_DIR@|/var/lib/bambu-thermo|g' \
         -e 's|@USER@|bambu-thermo|g' \
         -e 's|@GROUP@|bambu-thermo|g' \
         deploy/linux/bambu-thermo.service.in | sudo tee /etc/systemd/system/bambu-thermo.service >/dev/null
sudo systemctl daemon-reload && sudo systemctl enable --now bambu-thermo
```

> 服务以 `bambu-thermo` 用户运行，因此 `/var/lib/bambu-thermo` 必须归属该用户且可写；`/opt/bambu-thermo` 只需要可读（`pip` 安装的包也需对其他用户可读，默认 umask 022 即可）。

### 2.4 不用 systemd 的环境（Alpine、容器等）

直接用前台脚本，交给系统现有的进程管理工具（OpenRC / runit / s6 / supervisord）托管：

```bash
chmod +x start.sh
./start.sh                 # 加 --demo 预览模拟数据；--port 9000 换端口
```

`start.sh` 做三件事：检查 `python3` ≥ 3.9 与所需标准库模块；缺 paho-mqtt 2.x 时用 pip 安装（失败自动提示各发行版命令）；`exec python3 app.py "$@"`。Alpine 对应依赖：`apk add python3 py3-paho-mqtt`（sqlite / ssl 随 python3 提供）。Linux 的 `start.sh` 在 Windows Git Bash 下会提示改用 `start.bat`。

## 3. OpenWrt 部署

### 3.1 前提

- **OpenWrt 21.02 及以上**（Python 3.9+）；21.02 自带 3.9、22.03 为 3.10、23.05 为 3.11、24.10 为 3.12。
- 路由器与打印机在同一局域网（同一个 LAN / VLAN，或路由可达）；能 SSH 登录。
- overlay 剩余空间足够安装 Python 及程序（约 25–45 MB，`df -h /overlay` 查看）。空间特别小的设备（例如仅 8 MB flash）装不下 Python，建议换 Linux 主机或使用 extroot / U 盘。
- 软件包名（`opkg`；OpenWrt 25.12 起改用 `apk`，包名相同）：
  - `python3-light`（解释器与标准库主体，自动带上 `python3-base`）
  - `python3-openssl`（`ssl` 模块，MQTT/TLS 与 FTPS 必需）
  - `python3-sqlite3`
  - `python3-paho-mqtt`（会自动带上 `python3-urllib`、`python3-logging`、`python3-uuid`）
  - 可选回退：`python3-pip`（软件源里没有 `python3-paho-mqtt` 时用 pip 安装纯 Python 的 paho-mqtt）

### 3.2 一键安装

在电脑上把项目目录传到路由器，然后 SSH 登录执行：

```bash
scp -r bambu-thermo root@192.168.1.1:/tmp/
ssh root@192.168.1.1
sh /tmp/bambu-thermo/deploy/openwrt/install.sh
```

参数：`--app-dir DIR`（默认 `/usr/share/bambu-thermo`）、`--etc-dir DIR`（默认 `/etc/bambu-thermo`）、`-h`。脚本步骤（`[1/6]`–`[6/6]`）：

1. 识别包管理器（`apk` 或 `opkg`），检查 `python3`；缺失或缺少标准库模块时自动 `update` 并安装 `python3-light python3-openssl python3-sqlite3`。
2. 检查 `paho.mqtt.client.CallbackAPIVersion`（即 2.x）：没有则安装 `python3-paho-mqtt`；仍然没有则安装 `python3-pip` 并 `pip install paho-mqtt`。全部失败时打印手动命令并退出。
3. 复制 `app.py`、`requirements.txt`、`README.md`、`start.sh`、`static/` 到 `/usr/share/bambu-thermo`。
4. 建立 `/etc/bambu-thermo`（`0700`）；首次安装写入种子配置 `config.json`（`0600`，`retention_days: 14`）；已有配置与数据保留。
5. 安装 `/etc/init.d/bambu-thermo`（`0755`）与 `/etc/config/bambu-thermo`（已存在则保留，`0600`）；若用了自定义目录，会同步改写 init 脚本与 UCI 中的默认路径。
6. `/etc/init.d/bambu-thermo enable` + `restart`，然后轮询 `127.0.0.1:<端口>` 最多 15 秒确认监听成功；失败时输出 `logread -e bambu-thermo` 最近日志。成功后打印访问地址与常用命令。

升级：用新文件覆盖后重跑 `sh /tmp/bambu-thermo/deploy/openwrt/install.sh`（配置、历史数据保留）。

### 3.3 UCI 配置 `/etc/config/bambu-thermo`

```uci
config bambu-thermo 'main'
	option enabled '1'
	option config '/etc/bambu-thermo/config.json'
	option db '/etc/bambu-thermo/temperatures.db'
	# option host '0.0.0.0'
	# option port '8080'
	# option extra_args '--demo'
```

| 选项 | 默认 | 说明 |
| --- | --- | --- |
| `enabled` | `1` | 是否启动并开机自启；`0` 时服务直接跳过启动（便于临时维护） |
| `config` | `/etc/bambu-thermo/config.json` | 程序配置（网页里添加的打印机写在这里）；目录不存在会自动创建 |
| `db` | `/etc/bambu-thermo/temperatures.db` | SQLite 数据库路径；可指到 U 盘挂载点，需保证服务启动时已挂载 |
| `host` | 未设置 | 显式设置时覆盖 `config.json` 的 `host`（UCI 优先）；不设则用 `config.json`（默认 `0.0.0.0`） |
| `port` | 未设置 | 显式设置时覆盖 `config.json` 的 `port`（UCI 优先）；不设则读 `config.json`（默认 `8080`） |
| `extra_args` | 空 | 追加到命令行的参数（按空格拆分），例如 `--demo`；正常使用留空 |

修改后生效：

```sh
uci set bambu-thermo.main.port='8081' && uci commit bambu-thermo
/etc/init.d/bambu-thermo restart      # 或 reload：stop 后按新配置 start
uci show bambu-thermo
```

> 注意 UCI 的 `port` / `host` 一旦设置就会一直覆盖 `config.json` 里的同名字段；如果以后想回到由 `config.json` 决定，执行 `uci delete bambu-thermo.main.port` 并 `uci commit`。

### 3.4 服务与日志

procd 脚本要点：

- `USE_PROCD=1`、`START=95`（晚于网络与挂载）、`STOP=10`。
- 以**前台**方式运行 `python3 /usr/share/bambu-thermo/app.py --config … --db …`（procd 要求进程不 daemon 化）。
- `procd_set_param respawn 3600 5 5`：退出后 5 秒自动拉起，3600 秒内连续失败 5 次后停止重试。
- `term_timeout 15`：停止时先发 `SIGTERM`，程序最多 15 秒收尾（通常不到 1 秒）。`stdout/stderr` 转发到 logd。
- `service_triggers` 注册了 UCI 重载触发器；`reload_service` 为 `stop; start`。

```sh
/etc/init.d/bambu-thermo start | stop | restart | reload | enable | disable
pgrep -af bambu-thermo
netstat -lnt | grep 8080
logread -e bambu-thermo
```

### 3.5 手动安装（不运行 install.sh）

```sh
# 1) 依赖（opkg；25.12+ 用 apk add）
opkg update
opkg install python3-light python3-openssl python3-sqlite3 python3-paho-mqtt

# 2) 程序文件
mkdir -p /usr/share/bambu-thermo
cp app.py requirements.txt README.md start.sh /usr/share/bambu-thermo/
cp -r static /usr/share/bambu-thermo/
chmod 755 /usr/share/bambu-thermo/app.py /usr/share/bambu-thermo/start.sh

# 3) 配置与数据目录
mkdir -p /etc/bambu-thermo && chmod 700 /etc/bambu-thermo
cp deploy/openwrt/config.seed.json /etc/bambu-thermo/config.json
chmod 600 /etc/bambu-thermo/config.json

# 4) 服务脚本与 UCI 配置
cp deploy/openwrt/bambu-thermo.init /etc/init.d/bambu-thermo
chmod 755 /etc/init.d/bambu-thermo
cp deploy/openwrt/bambu-thermo.uci /etc/config/bambu-thermo
chmod 600 /etc/config/bambu-thermo

# 5) 启用并启动
/etc/init.d/bambu-thermo enable
/etc/init.d/bambu-thermo restart

# 6) 确认在监听（等待几秒后）
python3 -c "import socket; s=socket.create_connection(('127.0.0.1', 8080), 2); s.close(); print('listening')"
```

离线环境：在能联网的电脑上从 OpenWrt 软件源下载对应架构的 `python3-*.ipk`（或 `.apk`），传到路由器后用 `opkg install ./xxx.ipk` 逐个安装；paho-mqtt 是纯 Python 包，也可在电脑上 `pip download paho-mqtt` 后把 wheel 传到路由器用 `pip install` 安装。

### 3.6 存储与闪存规划

实测（SQLite 表结构 `readings` 全部列均填写）：**约 114 字节/行、每台打印机 0.31 MB/天**（30 秒一条，2880 条/天）。据此：

| 场景 | 1 台打印机 | 2 台打印机 | 3 台打印机 |
| --- | --- | --- | --- |
| `retention_days: 14`（OpenWrt 默认） | ≈ 4.4 MB | ≈ 8.8 MB | ≈ 13 MB |
| `retention_days: 30` | ≈ 9.4 MB | ≈ 18.8 MB | ≈ 28 MB |
| `retention_days: 0`（永久） | 约 115 MB / 年 / 台 | — | — |

- 另外 SQLite 在运行期间会有最多约 4 MB 的 `temperatures.db-wal`（auto-checkpoint 1000 页）；正常停止服务时会 `wal_checkpoint(TRUNCATE)` 合并回主库并清空。保留期清理（`prune_before`）结束后也会立刻做一次 TRUNCATE。
- 想减少写入量：把 `config.json` 的 `store_interval` 从 30 改为 60（行数减半，页面曲线仍足够细）；`poll_interval` 只影响页面实时刷新与告警响应，不影响数据库体积。
- 换存储位置：在 `/etc/config/bambu-thermo` 中把 `db` 指到已挂载的 U 盘路径（例如 `/mnt/sda1/bambu-thermo/temperatures.db`），`mkdir -p` 好目录，`/etc/init.d/bambu-thermo restart`。U 盘需通过 `block-mount` / `fstab` 在开机时挂载；服务 `START=95` 晚于挂载阶段，通常无需额外依赖。换路径不会自动搬旧库，如需保留历史请停服务后拷贝 `.db` 文件过去（连同 `-wal` 若存在）。
- 清理规则（`retention_days > 0`）：启动后 5 秒内先检查一次，之后每 30 分钟一次；删除 `readings` 与 `operations` 中早于「当前时间 − 保留天数」的行，以及**已恢复**（`resolved_ts` 非空）且早于该时间的告警；正在告警的记录保留。数据库文件不会因删除而缩小，但空闲页会被后续写入复用，文件大小最终稳定在保留期对应上限附近（约 9 MB / 2 台 / 14 天，视碎片略高）。

### 3.7 网络、扫描与防火墙

- OpenWrt 通常**默认路由在 WAN 口**（公网 IP 或 100.64 CGNAT）。程序获取「局域网地址」时会优先选择 `br-lan` / `lan*` 网口地址，其次才是其他私有网卡，最后才退回默认路由出口；所以启动横幅与网页访问地址给出的是 LAN 口 IP。
- 扫描局域网时覆盖：已添加打印机所在 `/24`、`lan_ip()` 所在 `/24`、其他私有网卡（如 `br-lan`、访客网段）所在 `/24`；虚拟网卡 / 容器 / VPN 隧道（`docker*`、`veth*`、`wg*`、`tun*` 等）不扫；最多 6 个网段。HTTP 探测 8883 端口与 SSDP 并行进行。
- OpenWrt 默认防火墙（`lan` 区 `input ACCEPT`、`wan` 区 `input REJECT`）意味着：局域网设备可访问 `http://<路由器IP>:8080`，WAN 侧无法访问。**不要**添加把 8080 端口转发到路由器的规则，也不要关闭 WAN 入站拒绝；如果自定义过防火墙导致 LAN 访问不了路由器本身，请在 `lan` 区放行 TCP 8080。
- 如果路由器同时有访客 Wi-Fi / IoT VLAN，而打印机在另一网段且被防火墙隔离，扫描可能发现不了，需要放行对应网段到路由器的访问或手动填写打印机 IP（只要路由可达就能采集）。
- 登录与访问密码：首次访问 `http://<路由器IP>:8080` 会跳到登录页，按提示免密进入后到「账户」设置密码；密码哈希与签名密钥保存在 `/etc/bambu-thermo/config.json → auth`（目录 0700、文件 0600）。忘记密码时重置：
  ```sh
  /etc/init.d/bambu-thermo stop
  sed -i 's/"password": *"pbkdf2_sha256[^"]*"/"password": ""/' /etc/bambu-thermo/config.json
  /etc/init.d/bambu-thermo start
  ```
  或者用 `vi /etc/bambu-thermo/config.json` 把 `auth` 里的 `password` 改成 `""`（或整块删除 `auth`）。重启后回到首次免密，旧设备的登录全部失效，再进「账户」设置新密码即可。

### 3.8 LuCI「服务」菜单入口

安装脚本检测到 `/usr/lib/lua/luci/controller` 存在时，会安装 `deploy/openwrt/luci-controller.lua` 到 `/usr/lib/lua/luci/controller/bambu-thermo.lua`，并清理 LuCI 索引缓存、重启 `uhttpd`。登录 LuCI 后，「服务」菜单下会出现「局域网多3D打印机管理系统」，点击跳转到 `http://<当前主机>:<UCI port>/`（默认 8080，跟随 `/etc/config/bambu-thermo` 的 `port` 设置）。卸载脚本会删除该文件并刷新缓存。若用的是新版菜单 JSON 机制（`/usr/share/luci/menu.d`），可在该目录自行添加等效入口。

### 3.9 打印机连在上级路由的另一网段（端口映射）

当 OpenWrt 在 `192.168.5.0/24`、打印机在上级路由的 `192.168.1.0/24` 且两级路由间做了 NAT / 防火墙隔离时，给打印机另接一个网段或改 Wi-Fi 往往不可行（打印机无网口、OpenWrt 无无线）。此时可在**上级路由**上把以下 TCP 端口转发到打印机 IP（假设上级路由 WAN IP 为 `192.168.5.120`、打印机为 `192.168.1.107`）：

| 端口 | 用途 |
| --- | --- |
| `8883` | MQTT 状态采集与控制 |
| `990` | FTPS 隐式 TLS 控制通道（存储卡） |
| `2024`、`2025` | FTPS PASV 被动数据端口（A1 实测固定这两个；不映射会导致目录列表 / 下载超时） |

- 上级路由 WAN 口与 OpenWrt `br-lan` 同网段时，**不需要**在 OpenWrt 添加 `192.168.1.0/24` 静态路由：网页添加打印机把 IP 填 `192.168.5.120` 即可，序列号与访问码不变。
- 建议用上级路由的静态端口转发（重启后保留）；UPnP 映射在路由器重启后可能失效，且 TP-Link 实测要求外部端口 = 内部端口。
- SSDP 扫描不跨网段，需手动填写 IP；填好后点「测试连接」应返回型号与实时温度，存储卡页也能列出目录。

## 4. 跨平台行为说明

- **优雅退出**：`SIGTERM`（`systemctl stop`、`/etc/init.d/bambu-thermo stop`、`Ctrl+C`）会被转换为退出信号，`serve_forever` 退出后执行收尾：停止所有打印机采集线程、关闭 HTTP 服务、对 SQLite 执行 `PRAGMA wal_checkpoint(TRUNCATE)` 并关闭连接。不会留下未合并的 WAL（下次启动也可自动恢复）。
- **日志与编码**：Linux / OpenWrt 下 stdout / stderr 强制 UTF-8（`errors=replace`），适合 journald 与 logd；Windows 保持控制台代码页，仅做容错。所有日志行 `flush=True`，journald / logd 实时可见。
- **局域网 IP 获取**：Linux 下通过 `socket.if_nameindex()` + `ioctl(SIOCGIFADDR)` 直接枚举网卡地址，不依赖 `ip` / `ifconfig` 命令（OpenWrt 精简环境也可用）；其他系统退回 `socket.getaddrinfo(hostname)`，Windows 行为与原版一致。
- **保留期 `retention_days`**：Windows / Linux 默认 `0`（永久保留，不改变原有行为）；OpenWrt 安装脚本写入 `14`。`config.json` 中修改后重启程序生效。
- **启动横幅**：标题行下方分别列出「本机访问」「局域网访问」「访问密码」以及「数据保留」信息（例如 `访问密码 : 尚未设置（首次免密，登录后请到「账户」设置）` 或 `访问密码 : 已设置`，以及 `数据保留 : 最近 14 天（过期自动清理）` / `永久保留`）。
- **登录与访问密码**：首次启动时 `config.json` 自动生成 `auth` 块（空密码 + 随机签名密钥，Linux 由服务用户 `bambu-thermo` 写入 `/var/lib/bambu-thermo/config.json`，OpenWrt 由 root 写入 `/etc/bambu-thermo/config.json`，权限 0600）。在网页「账户」页设置密码后所有页面与 `/api/*` 都需要登录（登录页、`/api/auth/status`、登录 / 退出除外）；状态是 HMAC-SHA256 签名 Cookie，无状态、7 天有效，修改密码即轮换密钥令所有旧登录失效。演示模式（`--demo` / UCI `extra_args`）下不写入磁盘。
- **演示模式提示**：演示模式下调用控制 / 扫描 / 保存打印机时，提示文案已改为同时说明 Windows（`start.bat`）与 Linux（`start.sh` / 系统服务）的正式启动方式；前端操作日志的旧后端提示也同步改为「重启程序（Windows 重新运行 start.bat，Linux 重启服务）」。

## 5. 部署后检查清单

在一台新部署的 Linux 主机或 OpenWrt 路由器上，按下面顺序确认一次即可：

```sh
# Linux
systemctl is-active bambu-thermo            # 期望 active
journalctl -u bambu-thermo -n 30 --no-pager  # 能看到「已启动」「本机访问」「局域网访问」「数据保留」且无 Traceback

# OpenWrt
/etc/init.d/bambu-thermo enabled && echo enabled   # 已设为开机自启时输出 enabled
logread -e bambu-thermo | tail -n 30               # 能看到「已启动」「本机访问」「局域网访问」「数据保留」且无 Traceback
```

1. 浏览器打开 `http://<主机IP>:8080/`：首次会跳到登录页（未设密码时点「进入系统（无需密码）」），进入后在「账户」页设置访问密码；随后确认 `/`、`/thermo`、`/control`、`/files`、`/account` 都能打开，顶栏导航 5 项，右上角可切换亮色 / 暗色；退出登录后再访问应回到登录页，输入刚设的密码能重新进入。
2. 点「＋ 添加打印机」→「扫描局域网」能发现同网段打印机；或手动填 IP / 序列号 / 访问码 →「测试连接」成功 →「保存并连接」，几秒内出现实时温度。
3. 运行 `--check` 诊断（Linux 见 2.2，OpenWrt：`python3 /usr/share/bambu-thermo/app.py --config /etc/bambu-thermo/config.json --check`），看到「结论：当前打印机模式下可以只读采集温度」。
4. 确认写入：`ls -l` 看到 `config.json`（含新添加的打印机）、`temperatures.db`；OpenWrt 首次运行时保留期清理日志会显示在启动后数秒内（如果已有旧数据）。
5. 停止再启动一次：`systemctl stop bambu-thermo && ls -l /var/lib/bambu-thermo/`（OpenWrt：`/etc/init.d/bambu-thermo stop && ls -l /etc/bambu-thermo/`）——`temperatures.db-wal` 应不存在或为 0 字节，随后 `start` 恢复正常，历史曲线不丢。
6. 用手机连同一局域网打开 `http://<主机IP>:8080/`；打不开先查防火墙（2.2 / 3.7）。

> **验证范围说明**：本仓库中的部署脚本与后端改动经过 shell 语法检查（`sh -n`）、后端逻辑单测（模拟普通 PC、OpenWrt 公网 / CGNAT / 私有 WAN 与多网卡、保留期清理与 WAL 合并、SIGTERM 处理）以及 Windows 下实例的页面回归（含登录 / 首次免密 / 设置与修改密码 / 退出 / 限速 / 重启保持等端到端用例）；开发环境为 Windows，**没有在真实 Linux 主机与 OpenWrt 路由器上执行过 `install.sh`**。脚本按 systemd / procd / UCI / opkg 标准接口编写，首次部署请按上面的检查清单逐项确认；若某一步报错，请带上对应日志（`journalctl -u bambu-thermo -n 100 --no-pager` 或 `logread -e bambu-thermo`）与 `sh -x` 输出反馈。

## 6. 常见问题

- **`start.sh` 报 externally-managed-environment**：Debian 12 / Ubuntu 23.04+ 的系统 Python 禁止直接 pip 安装。用 `deploy/linux/install.sh`（自动建 `.venv`），或 `sudo apt install -y python3-venv` 后重试 `start.sh`，或自行 `python3 -m venv .venv`。
- **paho-mqtt 版本过旧**：必须 2.x（代码使用 `CallbackAPIVersion.VERSION2`）。部分发行版自带的 `python3-paho-mqtt` 可能仍是 1.x；OpenWrt 官方源当前为 2.2.0。验证：`python3 -c "import paho.mqtt.client as m; print(m.CallbackAPIVersion)"`。
- **Linux 安装脚本说没有 systemd**：容器、Alpine、旧版 init 系统不支持 systemd 安装，请直接 `./start.sh` 或用自己的进程守护。
- **OpenWrt 没有 `python3-paho-mqtt`**：升级软件源（`opkg update`）后重试；脚本会自动回退到 `python3-pip` + pip 安装。两者都不可用时按 3.5 的离线方式手动装 wheel。
- **OpenWrt 8080 被占用**：UCI 里设置 `option port` 换端口并 `restart`；或查 `netstat -lnt` 看是谁占用。
- **改了 `config.json` 的 `port` 不生效**：检查 UCI 是否显式设置了 `port`（UCI 优先，见 3.3）。
- **路由器的「局域网访问」地址不是 LAN 口 IP**：确认 LAN 接口名为 `br-lan` / `lan*`（常见命名），程序会优先选它；单网口设备（LAN 是 `eth0` 等）且 WAN 也是私有地址时可能选中 WAN 口地址，此时直接用 `http://<LAN口IP>:8080` 访问即可，不影响采集与扫描。
- **OpenWrt 上控制 / 存储卡功能**：与 Windows 完全相同，仍受「控制默认关闭」「存储卡只读」约束；首次使用控制需在 `/control` 页手动开启。
- **忘记访问密码**：按 2.2（Linux）或 3.7（OpenWrt）的方法把 `config.json` 里的 `auth.password` 改回 `""` 后重启服务（或停服务后删除整个 `auth` 块），页面回到首次免密状态，旧设备登录全部失效，再从「账户」设置新密码。直接编辑 `config.json` 时保持文件属主与 0600 权限不变。
- **打开网页被跳到 `/login`、或接口返回 `401 login_required`**：这是登录保护生效，输入访问密码登录即可；首次使用还没设置密码时登录页只显示「进入系统（无需密码）」。如果浏览器里是旧页面缓存，强制刷新一次。连续输错 5 次会锁定 60 秒（`429 too_many_attempts`），等倒计时结束即可。
- **改了密码后手机 / 另一台电脑要重新登录**：正常——设置或修改密码会轮换签名密钥，所有旧 Cookie 立即失效，用新密码登录即可；当前浏览器保持登录。
- **升级后页面仍是旧版、或没有登录页**：只替换了静态文件而没有重启服务。重新运行安装脚本或 `systemctl restart bambu-thermo` / `/etc/init.d/bambu-thermo restart`；`start.sh` 的标准库检查已包含 `hashlib`、`hmac`、`secrets`、`http.cookies`，若提示缺模块请确认 Python 3.9+ 完整安装（OpenWrt 需 `python3-openssl` 等包）。
- **服务启动后马上退出**：`journalctl -u bambu-thermo -n 80 --no-pager` 或 `logread -e bambu-thermo` 查看 Python Traceback；多数是缺模块（按 1/2 步补齐）或配置 JSON 写坏（用 `python3 -m json.tool /var/lib/bambu-thermo/config.json` 校验，必要时恢复同目录 `config.bak-*.json`）。
- **卸载**：Linux `sudo sh deploy/linux/uninstall.sh`（加 `--purge` 清数据与用户）；OpenWrt `sh deploy/openwrt/uninstall.sh`（加 `--purge` 清 `/etc/bambu-thermo` 与 UCI 配置，Python 包需自行 `opkg remove` / `apk del`）。
