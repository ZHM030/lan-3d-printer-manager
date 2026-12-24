# 局网多3D打印机管理系统（Bambu Thermo）

[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&logoColor=white)](#5-运行)
[![paho-mqtt 2.x](https://img.shields.io/badge/paho--mqtt-2.x-00ae42)](requirements.txt)
[![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20OpenWrt-4c566a)](#5-运行)
[![Local](https://img.shields.io/badge/data-100%25%20local-00ae42)](#10-安全与注意事项)

**局网多3D打印机管理系统**（Bambu Thermo）把一直开着的拓竹打印机变成一个**室温温度计 + 打印状态看板**：只读采集打印机上报的状态，存本机、看本机，数据不上云。默认**不向打印机发任何控制指令**；需要时可以在网页里手动开启「控制」（默认关闭、可随时关闭），对打印机做暂停 / 继续 / 停止、调速、开关机箱灯、设定温度、调风扇、回零与点动等操作；**仅局域网模式下也能只读浏览 / 下载打印机 microSD 卡里的文件**（Bambu Studio / Handy 在仅局域网模式下不提供存储卡页面）。支持**同时添加多台打印机**：网页里直接扫描局域网自动发现、添加、命名、切换、修改、删除，不用手动改配置文件。主机支持 **Windows、Linux（树莓派 / NAS / 小主机，systemd 一键安装）和 OpenWrt 路由器（procd + UCI 一键安装）**，详见第 5 节与 [`docs/deploy-linux-openwrt.md`](docs/deploy-linux-openwrt.md)。

四个页面，各管各的：

| 页面 | 地址 | 定位 |
| --- | --- | --- |
| **打印机总览** | `/` | 所有数据：实时状态、进度 / 层数 / 剩余时间 / 风扇 / Wi-Fi、温度曲线（标注打印时段）、打印任务记录、每日运行统计、告警记录；页面最下方是**当前打印机的操作日志** |
| **温度计** | `/thermo` | 只看温度：大字实时温度、历史曲线、区间统计；上方一行小字显示打印机状态。支持**室温模式**（屏蔽打印高温、折叠纵轴、异常升温段单独开关） |
| **控制** | `/control` | 默认关闭。开启后可暂停 / 继续 / 停止打印、切换速度档位、开关机箱灯、切换打印选项、设定喷嘴 / 热床目标温度、调节风扇、回零（G28）与各轴点动、挤出 / 回抽 |
| **存储卡** | `/files` | **只读**浏览打印机 microSD 卡（根目录 / cache / model / timelapse 等），可进入子目录、刷新、把文件下载到本机；不上传、不删除、不触发打印。仅局域网模式也能用（后端直连打印机 FTPS 990）。列表每页 100 项，可按名称 / 大小 / 修改时间升序或降序排序 |

四个页面顶部都有**打印机工具栏**：下拉切换当前打印机、`＋ 添加`、`管理`（编辑 / 删除）；左上角显示当前打印机的名字——**你给它起的名称优先，没起名就显示实时识别到的型号**。页面右上角有**亮色 / 暗色主题切换**按钮：亮色是拓竹风格的白底 + 浅绿（新用户默认），暗色是原来的深色；选择记在浏览器本地，四个页面通用，曲线和提示框颜色随之切换。

## 界面预览

<table>
  <tr>
    <td width="50%" align="center" valign="top"><img src="docs/preview-overview-light.png" alt="打印机总览（亮色主题，真实 A1）"><br><sub><b>打印机总览</b> · 亮色：实时状态、温度曲线、运行统计、打印任务、告警与操作日志（真实 A1）</sub></td>
    <td width="50%" align="center" valign="top"><img src="docs/preview-thermo-light.png" alt="温度计（亮色主题）"><br><sub><b>温度计</b> · 亮色：大字实时温度、历史曲线、区间统计，支持室温模式</sub></td>
  </tr>
  <tr>
    <td align="center" valign="top"><img src="docs/preview-control-light.png" alt="控制页（亮色主题）"><br><sub><b>控制</b> · 默认关闭，手动开启后可用：打印控制、温度、风扇、回零 / 点动（截图已开启）</sub></td>
    <td align="center" valign="top"><img src="docs/preview-files-light.png" alt="存储卡页（亮色主题，真实 A1 的 microSD 卡）"><br><sub><b>存储卡</b> · 仅局域网模式也能只读浏览 / 下载：直连 FTPS 990，每页 100 项，可按名称 / 大小 / 修改时间排序</sub></td>
  </tr>
  <tr>
    <td align="center" valign="top"><img src="docs/preview-ops-log.png" alt="操作日志（亮色）"><br><sub><b>操作日志</b> · 每条指令的成功 / 失败、原因、合并次数与时间，按打印机隔离</sub></td>
    <td align="center" valign="top"><img src="docs/preview-overview.png" alt="打印机总览（暗色主题）"><br><sub><b>打印机总览</b> · 暗色主题</sub></td>
  </tr>
  <tr>
    <td align="center" valign="top"><img src="docs/preview-modal-light.png" alt="管理打印机弹窗（亮色）"><br><sub><b>管理打印机</b> · 扫描局域网自动发现、添加、修改、删除（示例信息已打码）</sub></td>
    <td align="center" valign="top">
      <img src="docs/preview-mobile-ops-light.png" alt="手机端操作日志" width="170">
      <img src="docs/preview-files-mobile-light.png" alt="手机端存储卡页" width="170"><br>
      <sub><b>手机端</b> · 总览操作日志与存储卡页（窄屏自适应）</sub>
    </td>
  </tr>
</table>

更多截图见 `docs/`：`preview-thermo-ambient.png`（温度计 · 室温模式）、`preview-control-gate.png`（控制功能默认未开启的说明页）、`preview-scan.png`（添加弹窗里扫描局域网、自动勾选并补填访问码）、`preview-onboard.png`（首次启动、还没有打印机时的引导）、`preview-add-modal.png`（添加打印机表单）、`preview-overview-mini.png`（未命名打印机显示实时识别到的型号）、`preview-control.png`（暗色控制页）、`preview-thermo.png`（暗色温度计）、`preview-files-dark.png`（暗色存储卡页）、`preview-files-pager-light.png`（分页栏）、`preview-files-mobile-pager-light.png`（手机端分页栏）、`preview-control-light.png` 等。

---

## 1. 它能做什么

**多打印机管理**

- **网页添加，不用改配置**：首次启动即使没有任何打印机也能正常运行，页面会显示引导卡片，点「＋ 添加打印机」填写名称（可选）、局域网 IP、序列号、访问码即可；保存后自动写入 `config.json` 并开始连接。
- **扫描局域网自动发现**：添加弹窗顶部点「扫描局域网」，程序会扫描本机所在网段里开放 8883 端口的拓竹打印机（约 2–5 秒），扫到的设备**默认勾选**并列出 IP、设备名与识别到的型号；已添加过的标「已添加」并跳过。发现结果里缺的序列号或访问码，直接在对应设备下方补填即可（序列号通常能由 SSDP 取得，访问码必须看打印机屏幕手填），补全一台加一台；信息齐全的直接点「添加所选（N 台）」批量添加。
- **多台同时管理**：每台打印机独立的采集线程、实时状态、历史数据（按打印机隔离）、打印任务与告警；顶部下拉一键切换，图表、统计、任务、告警全部跟着切。
- **自定义命名 + 自动识别型号**：添加时可以起名（如「客厅 A1」），左上角就显示这个名字；不起名则显示实时识别到的型号（如 `A1`、`A1 mini`、`P1S`）。起了名时，名字旁边还会带一个小型号标签。
- **测试连接**：添加 / 编辑表单里有「测试连接」，只读试连一次，告诉你访问码 / IP / 序列号是否有问题，并顺带识别型号与当前温度。
- **编辑与删除**：`管理` 里可以改名称、IP、序列号、访问码（访问码留空 = 保持原值）；删除时可勾选是否同时清除它的历史温度数据。

**控制页面（`/control`，默认关闭）**

- **默认只读、显式开启**：控制功能默认关闭，`/api/printers/<id>/control` 一律返回 `403 control_disabled`；首次进控制页只有说明与「开启控制」按钮，点开后要再确认一次（提示局域网内任何设备都能操作打印机）。开启状态写入 `config.json → control.enabled`，页面右上角随时可「关闭控制」，关闭不会改变打印机当前状态。
- **打印控制**：暂停 / 继续 / 停止（带二次确认），速度档位 静音 / 标准 / 运动 / 狂暴；暂停只在打印中可用，继续只在已暂停可用，其余状态按钮自动禁用。
- **灯光与打印选项**：机箱灯 / 工作灯开 / 关（实时显示当前 `on/off`）；打印选项（提示音、丢步自动恢复、缠料检测、空气打印检测、喷嘴异物检测）逐项切换。部分固件不上报这些选项的当前值，页面会显示「未回报」，只记录你设置过的值并标注「已设为」。
- **温度**：滑块 + 数字框设定喷嘴（0–`max_nozzle`，默认 300 ℃）与热床（0–`max_bed`，默认 100 ℃）目标温度，「应用温度」/「全部停止加热」；0 ℃ = 关闭对应加热。仅空闲（`IDLE / FINISH / FAILED`）时可用，打印中会被拒绝，避免干扰正在打印的任务。
- **风扇**：按机型显示可用风扇——A1 / A1 mini 只有模型冷却风扇（`M106 P1`）；P1 / X1 系列另有辅助风扇（P2）与腔体风扇（P3）。滑块 0–100%，按机型只允许下发有效的风扇。
- **回零与移动轴**：十字方向键（▲Y+ ▼Y− ◀X− ▶X+）中间是「回零」（`G28`），下方是 Z 轴「上升 / 下降」；回零后才能移动。**按住方向键持续移动、松开即停**——每步只发一段很短的移动并按进给速度节拍逐条下发（X / Y 3000 mm/min、Z 900 mm/min，Z 下降单步最多 5 mm），松手后打印机不会把剩余路程走完；一次按住最多 300 mm 或 12 秒会自动停并提示。步长 1 / 10 / 30 mm 可随时切换（按住过程中切换在松开后生效）；挤出 / 回抽 ±5 mm 需要喷头 ≥ 170 ℃。步长旁的「打印板」开关是 **Y 轴反转**：开启后十字键 ▲▼、键盘 ↑↓、手柄的 Y 方向整体反转——▲ / ↑ 改为发送 Y−（喷头向前、热床向后），▼ / ↓ 改为发送 Y+（喷头向后、热床向前），便于按热床的实际移动方向操作；方向键上的 `Y+` / `Y−` 小标签、软限位虚线与状态行都会同步显示实际会执行的方向。只反转 Y，不影响 X / Z 与挤出，也不改变软限位本身；移动中途切换会先停下当前移动；开关状态记在当前浏览器（localStorage），不写入 config.json。程序记住本次连接内是否已回零，重连后需重新回零（内部为避开固件指令上限而自动换连接时保留「已回零」）。回零完成后还会把喷头停到热床中央上方 20 mm（`G1 Z20`、`G1 X128 Y128`）作为位置基准。
- **键盘与手柄**：键盘 `←` `→` 控 X 轴、`↑` `↓` 控 Y 轴、`Page Up` `Page Down` 控 Z 轴；Xbox / 标准手柄左摇杆控 X / Y、右摇杆上下控 Z、十字键控 X / Y（页面底部实时显示「手柄未连接 / Xbox 手柄已连接」）。按住持续移动的逻辑对鼠标、触摸、键盘、手柄一致：按住走、松开停，切换方向立即停掉旧方向。
- **指令回执与失败提示**：每条控制指令带递增 `sequence_id`，等待打印机 MQTT 回执（`result: success`）才算成功；超时（5 秒未回执）、打印机拒绝、状态不允许都会弹出明确原因，绝不显示假成功。所有控制操作写入启动窗口日志（`控制：… → 成功 / 失败`）；按住连发产生的每一步移动带 `quiet` 标记，不逐条刷日志（失败仍记录）。
- **固件指令上限的自动处理**：实测 A1 固件对每条本地 MQTT 连接只处理约 20 条 `gcode_line`，之后该连接就不再回执（重连即恢复）。程序在同一条连接累计成功 15 条后自动换一条新连接再继续（空闲时提前换，按住连发时换连接约停顿 0.9 秒，位置与「已回零」状态不变），所以长时间点动不会超时失败；换连接的那一下正好有移动指令（或刚按住方向键）时，该步会等新连接就绪（约 1 秒内）再执行，不会报未连接或中断；同一时刻只占打印机 1 条本地连接（实测该固件最多允许 3 条并发连接，避免影响 Bambu Studio / Handy）。
- **运动轴软限位（防顶撞 / 防堵转）**：所有 X / Y / Z 移动都受软件限位保护——A1 允许 X 4–252、Y 4–252 mm（距左前角），Z 2–248 mm（喷嘴距热床高度）；A1 mini 为 X / Y 4–176、Z 2–172 mm，其它机型按成型尺寸各向内缩 4 mm（Z 底部 2 / 顶部 8 mm）。位置由「回零停靠点 + 每次成功移动量」推算：越界的单步会被**截断到剩余行程**（只剩 4 mm 就只走 4 mm），已经完全到边时直接拒绝（`409 at_limit`），并在状态行 / 提示中说明到了哪一端，不会再向机械限位发指令。页面显示「位置（估算）：X · Y · Z mm · 软限位范围」，按住移动时逐拍刷新；已到边的方向键变虚线，按下会提示原因。连接重建、开始打印（`RUNNING / PREPARE / PAUSE`）或位置缺失时「已回零」失效需重新回零；若在打印机屏幕 / Bambu Studio 里移动过轴，估算会失准，也请重新回零。

**温度计页面（`/thermo`）**

- **实时温度**：喷头温度大数字（3 秒刷新）+ 热床温度、目标温度；右上角显示连接与打印机状态（待机 / 打印中 47% 等）。
- **历史曲线**：1 小时 / 6 小时 / 24 小时 / 7 天 / 30 天，统计区间内最低 / 平均 / 最高。
- **室温模式（开关）**：自动剔除打印时段与打印后降温尾温，纵轴自动折叠到室温区间（例如 22~28 ℃），室温变化一目了然；打印时段在曲线上留空断线，不会用假直线连过去。
- **异常升温段单独开关**：室温模式下自动识别非打印时段的异常升高（异常高温平台、或室温骤然抬升），每段列出时间与峰值，并带一个开关；点一下即可屏蔽该段，不参与绘图与统计，再点恢复展示。
- **导出 CSV**：当前区间的原始采样，Excel 直接打开不乱码。

**总览页面（`/`）**

- **打印机状态卡**：状态（打印中 / 待机 / 已完成 …）、任务名、进度条、当前层 / 总层数、预计剩余、阶段编号、速度档位（静音 / 标准 / 运动 / 狂暴）、模型风扇、喉管风扇、喷嘴直径、Wi-Fi 信号、喷头 / 热床实时温度；若装了 AMS lite 还会显示 AMS 温度、湿度指数与各槽位耗材；有 HMS / 错误码时直接高亮列出。
- **温度曲线 + 打印时段标注**：曲线上用底色块标出每一段打印，悬停可看任务名与时间。
- **打印任务记录**：最近 7 天的任务列表（任务名、开始时间、时长、结果「完成 / 中断 / 失败 / 进行中」、最高喷嘴 / 热床温度、层数），由采样数据自动推导，程序重启或主机断电都不丢。
- **运行统计**：今日打印 / 非打印时长、今日最高 / 平均温度、采样数；近 14 天每日打印 / 非打印时长柱状图。
- **告警**：喷头超温、待机异常升温、打印中掉温、打印机报错 / HMS、打印机离线、数据停止更新；页面顶部横幅 + 告警记录；可开浏览器桌面通知，也可配置企业微信 / 钉钉 / 飞书 / 通用 Webhook 与邮件推送（多台打印机时推送标题带打印机名称）。
- **操作日志（页面最下方）**：按打印机分别记录操作与结果，只显示当前选中的那台（切换打印机即切换日志），保存在同一个 SQLite 数据库里（`operations` 表），重启或断电不丢。
  - **记录内容**：控制页发出的每条指令（回零、移动轴、挤出 / 回抽、设定温度、调节风扇、开关灯、切换选项、速度档位、暂停 / 继续 / 停止）——成功写实际执行的内容（如「回零（G28）并停到热床中央上方（X128 Y128 Z20）」「Y 轴反转 3 mm」），失败写「动作名 + 原因」（如「回零 · 原因：控制功能未开启…」）；控制功能总开关的开 / 关；打印机配置的添加、修改（列出改了哪些字段）、删除（历史保留时记为删除日志，并随该台数据保留在库中；勾选清除历史则一并删除）。演示模式（`--demo`）不记录，避免假数据混入。
  - **合并规则**：按住方向键连续移动按「同一轴 + 同一方向 + 间隔 ≤ 20 秒」合并为一条，累积实际移动距离与步数（如「X 轴正转，按住移动 20 mm（4 步）」），到软限位被截断时追加「，到软限位自动截断」并在该步后结束合并；同一动作在 15 秒内连续以相同原因失败合并为一条并显示「×N 次」（例如连续点了几下被拒绝的指令）；成功与失败、不同动作、不同原因之间不会合并。
  - **展示与保留**：每条显示状态圆点、摘要、失败原因、成功 / 失败标签与时间（今天只显示时分秒，更早显示月-日 时分秒，悬停看完整日期）；每页 20 条，「加载更多」按游标（上页最后一条 id）向前翻页；右上角「刷新」立即拉取最新记录；切回页面时自动刷新。每台打印机在库中最多保留最近 2000 条，超出自动删除最旧的；删除打印机时若勾选「同时清除历史数据」则连同日志一并清除。
  - **后端未更新时**：旧版后端没有 `/api/operations`，卡片会提示「操作日志暂不可用：请重启 start.bat（更新后端）后刷新页面」，不影响页面其它功能。

**存储卡文件页（`/files`，只读）**

- **为什么需要它**：打印机开启「仅局域网」模式后，Bambu Studio / Handy 会提示「在仅局域网模式下不支持浏览存储中的文件」。但打印机本身仍开放 FTPS 服务（端口 990、隐式 TLS、用户名 `bblp`、密码 = 访问码），根目录 `/` 就是 microSD 卡；本程序在后端用标准库 `ftplib` 直连它读取，不经过云端。
- **能做什么**：列出目录，面包屑逐级进入 / 回退；显示文件大小、修改时间（今天的显示「今天 HH:MM」，1980 年这类未校时时间显示「—」）；「刷新」重新读取当前目录；「下载」把单个文件通过本程序转发到当前浏览器（附件保存，不占用服务器磁盘，中文 / 空格 / 逗号文件名原样保存）。
- **排序与分页**：每页 100 项，列表底部分页栏显示「第 x / y 页 · 每页 100 项 · 当前第 a–b 项」，带「首页 / 上一页 / 页码 / 下一页 / 末页」；翻页后自动回到列表顶部，只有 1 页的目录不显示分页栏，刷新保留当前页，进入 / 返回目录回到第 1 页。点表头「名称 / 大小 / 修改时间」可在升序 / 降序间切换（▲ / ▼，再次点击同一列翻转方向）；手机端（≤ 720 px 隐藏表头）改用列表上方的「排序」下拉选择 6 种方式。排序规则：**文件夹始终排在文件前面**；组内名称按自然排序（数字按数值，`plate_2` 在 `plate_10` 前、忽略大小写）、大小按字节数值、修改时间按时间戳；没有大小或未知时间的条目固定排在同组末尾，不随升降序翻转；比较值并列时按名称升序。默认「修改时间」降序；切换排序时回到第 1 页，排序方式记在浏览器本地（`localStorage` 键 `bambu-thermo.sdSort`，格式如 `size:desc`），切换目录 / 打印机与刷新后保持。
- **不能做什么（有意限制）**：只读——不提供上传、重命名、新建文件夹、删除，也不提供「从卡直接开打」。删除 / 覆盖存储卡文件不可恢复，打印涉及运动与加热，需要时再单独评估开启。
- **界面与错误提示**：每行带类型图标（文件夹 / 文件 / 视频）、名称、大小、时间与操作；加载、空目录、失败都有对应状态页（失败时给出中文原因与「重试 / 返回根目录」）。常见原因都有明确说明：访问码错误（`auth_failed`）、打印机不可达 / 未开机（`ftp_unreachable` / `ftp_timeout`）、未识别到存储卡（`no_sdcard`）、目录不存在（`not_found`）、演示模式（`demo`）。异常时间（打印机 RTC 未同步给出 1980 年）不会显示成 1980 年。
- **单次上限**：单个目录最多返回 500 项（`total` 为实际数量，超出时页面提示「仅列出前 500 项」，对应最多 5 页）；一次读取后在页面内完成排序与分页，翻页、切换排序不会重复连接打印机。路径只允许相对存储卡根目录，拒绝 `..` 等穿越写法。
- **依赖**：只用 Python 标准库（`ftplib` + `ssl`），不需要安装额外依赖；演示模式（`--demo`）不连真实打印机，会提示演示模式不支持浏览存储卡。同一时刻建议只在一个页面浏览 / 下载（每次请求临时建立一条 FTPS 连接，读完即关）。

**主题**

- **亮色 = 拓竹风格**：白色卡片 + 浅绿底色（`#f7fbf8` 基调、柔和的浅绿径向渐变）、品牌绿 `#00ae42` 作为强调色（当前导航 / 选中标签 / 主按钮），文字用深墨绿灰；新用户默认亮色。温度与风扇滑块在亮色下自绘为浅绿轨道（`#dbe8e0`）+ 品牌绿进度与圆点，替代 Chromium 在浅色背景上偏黑的原生轨道。
- **暗色 = 原深色界面**：保留原有配色，不强行改动。
- **切换与记忆**：四个页面右上角各有一个按钮（亮色时显示「暗色」= 点击切到暗色，暗色时显示「亮色」），切换后立即生效并写入浏览器 `localStorage`（键 `bambu-thermo.theme`，值 `light` / `dark`），四页通用、刷新不闪；浏览器地址栏颜色（`theme-color`）同步变化。图表（温度曲线、每日运行统计）的坐标轴、网格、图例、提示框与曲线颜色会随主题即时重绘，无需刷新页面。

**通用**

- **完全本地**：ECharts 已放进 `static/`，断网也能看；数据存在 `data/temperatures.db`（SQLite，单文件，WAL 模式），多台打印机共用同一个库、每张表都带 `printer_id` 按打印机隔离。
- **SQLite 里有什么**（一个库三张业务表，均由 `Store` 类统一在锁内读写）：
  - `readings`：温度与状态采样（每 30 秒一条），供曲线、统计、任务记录、每日汇总、CSV 导出使用。
  - `alerts`：触发的告警与恢复时间。
  - `operations`：操作日志——`id / printer_id / ts / category / action / summary / ok / detail / code / count / agg_key / agg_mm / steps / clamped`，索引 `idx_operations_pid_id (printer_id, id DESC)` 专门服务「按打印机倒序取最近 N 条 / 游标分页」。每台打印机独立裁剪到 2000 条。
  - 备份与迁移：旧库升级前会先备份为 `data/temperatures.bak-<时间>.db`；演示模式（`--demo`）用独立的 `data/demo.db`，不碰正式数据；`--db` 可指定其它库文件（做测试或分实例时用）。
- **默认只读**：未开启控制时只订阅打印机上报、定期请求一次状态快照，不发送任何加热、运动、打印指令；控制功能需在控制页手动开启，开启后也只在你点击并确认后才下发对应指令。
- **旧配置 / 旧库自动迁移**：旧版单打印机配置首次启动会先备份 `config.json.bak-<时间>.json` 再自动迁入 `printers` 列表；旧数据库会先备份 `data/temperatures.bak-<时间>.db`，再重建为多打印机表结构，历史温度采样保留。

> **读数说明**：待机时喷头温度 ≈ 环境温度，但因为主板、电机和热床待机发热，通常**比室温高 1~3 ℃**，适合看趋势和变化，而不是替代校准过的温湿度计。打印时曲线会出现 200 ℃ 以上的尖峰，属正常现象。

---

## 2. 工作原理（一句话版）

打印机在「仅局域网模式」下会在 `8883` 端口开放本地 MQTT over TLS（用户名固定 `bblp`，密码 = 屏幕上的访问码）。
程序为每台已添加的打印机各开一条 MQTT 连接：订阅 `device/<序列号>/report`，每 15 秒发一次 `pushall` 取状态快照，解析 `print.nozzle_temper`、`print.bed_temper` 等字段，按 30 秒一条写入 SQLite；连接成功时还会发一次只读的 `get_version` 查询，从 `project_name` 识别型号（例如 A1 是 `N2S`、A1 mini 是 `N1`、P1S 是 `C12`）。

开启控制后，同一连接改发控制指令（`print_speed`、`ledctrl`、`print_option`、`gcode_line` 等）到 `device/<序列号>/request`，并等待打印机在 `report` 主题回执 `{"block": {"sequence_id": ..., "result": "success"}}`。`G28` / 点动走 `gcode_line`（`G91 → G1 X.. F.. → G90`），目标温度走 `M104 S..` / `M140 S..`，风扇走 `M106 P<脚> S<0–255>`。每次只能有一条指令在途（互斥锁 + 递增 `sequence_id` + 5 秒超时），打印机上报的状态变化通常比回执晚 1–3 秒。A1 固件每条本地 MQTT 连接只处理约 20 条 `gcode_line`（之后不回执、重连恢复），程序累计成功 15 条后自动断开并新建连接（空闲时提前做，按住连发时在两次移动之间完成，实测约 0.9 秒），且因打印机没有重启而保留「已回零」；另外实测打印机在新建 TLS 连接（握手约 0.9 秒）期间会短暂停止处理已有连接上的消息，所以只在没有指令在途时才换连接。

局域网扫描不依赖云：对主机所在 `/24` 网段（及已配置打印机的 IP）并发尝试 TCP 8883 端口连接（0.35 秒超时），同时在后台监听 SSDP 的 NOTIFY / M-SEARCH 响应（1990 / 2021 / 1900 端口）补充设备名、序列号与型号；开放 8883 的就是候选拓竹打印机，型号可由序列号前缀推断（`039…` → A1）或添加连接后由 `get_version` 精确识别。

```
打印机 1 ──MQTT/TLS 8883──┐
打印机 2 ──MQTT/TLS 8883──┼──▶ app.py（每台独立采集 + SQLite + 网页服务 :8080）◀──Wi-Fi── 手机 / 电脑浏览器
打印机 N ──MQTT/TLS 8883──┘        ▲ 网页上添加 / 命名 / 切换
```

你需要一台**一直开机、和打印机在同一 Wi-Fi / 局域网**的主机：常开的 Windows 电脑、树莓派、NAS、Linux 小主机、旧笔记本，甚至 OpenWrt 路由器（Python 3.9+ 且闪存空间足够）都可以。手机和电脑只是浏览器，不用装 App。

> 每台打印机各占 1 个本地 MQTT 客户端，而拓竹打印机同时只支持 2~3 个客户端（Bambu Studio / Handy 也算），所以同一台打印机一般不要同时开这个程序和 Studio 的实时页面。

---

## 3. 打印机端准备（每台只需做一次）

1. 确保打印机已连上家里 Wi-Fi（2.4 GHz）。
2. 在打印机屏幕上：**设置 → 网络 → 仅局域网模式 → 开启**，按提示重启。
3. 打开「仅局域网」页面，记下两项：
   - **IP**：例如 `192.168.1.50`
   - **访问码**：8 位字符（如果显示全 0 或为空，把仅局域网模式关掉再打开一次）
4. 在打印机 **设置 → 设备** 里记下 **序列号**（形如 `03919D5...`，15 位左右）。
5. （建议）在路由器后台给打印机绑定静态 IP（DHCP 保留），避免重启后 IP 变化导致连不上。

> ⚠️ 开启「仅局域网模式」后，**Bambu Handy 和拓竹云功能（远程打印、云切片、打印历史）会不可用**，Bambu Studio 需要用「访问码 / 局域网」方式连接打印机。想恢复云功能：关掉仅局域网模式并重启打印机即可（此时本程序停止采数，恢复后自动继续）。
>
> 只读状态通常**不需要**开启「开发者模式」。如果开启仅局域网后程序仍提示连接被拒，再到 设置 里把「开发者模式」打开并重启打印机再试。

---

### 3.1 不想开「仅局域网」，还要用手机 Bambu Handy 传任务？

**可以先直接试云模式，不用改打印机设置。** 原理与实测情况：

- 打印机在正常云端模式下，本地 `8883` 端口的 MQTT 通常仍可连接并读取状态；拓竹官方也说明**状态上报（包括给 Home Assistant 等工具用的 MQTT 状态推送）不受授权控制机制影响**，被限制的是加热、运动、启动打印等控制类指令——本程序只读，不受影响。
- 社区在 **A1（固件 01.04.60.02，云模式）** 上实测：`bblp` + 访问码登录、`pushall` 轮询、温度上报均正常。
- 但这**不是所有固件版本的承诺**：2025 年以后部分固件在云模式下会拒绝本地 MQTT 连接，或只推送变化而不回应 `pushall`（空闲时就没有定时数据）。**你的固件行不行，用一条命令实测即可。**

操作步骤：

1. 打印机保持正常联网（绑定拓竹账号、Handy 可用），**不要**开仅局域网模式。
2. 启动程序，在网页里点「＋ 添加打印机」填好 IP、序列号、访问码（云模式下若打印机屏幕看不到访问码，可临时打开「仅局域网模式」记下 8 位访问码再关掉；访问码通常不随开关变化，若重开后变了以最新值为准），先点**「测试连接」**看结果；或者保存后运行诊断：
3. 命令行诊断（只读，不会发控制指令；默认检查第一台，可用 `--printer <id>` 指定）：

   ```bash
   start.bat --check            # Windows（或命令行：python app.py --check）
   ./start.sh --check           # 树莓派 / Linux
   python3 /usr/share/bambu-thermo/app.py --config /etc/bambu-thermo/config.json --check   # OpenWrt（按实际安装路径）
   ```
4. 按诊断结论处理：

| 诊断输出 | 含义 | 怎么办 |
| --- | --- | --- |
| `[2/2] 已收到状态上报，定时轮询（pushall）正常 ✓` | 云模式下也能只读 + 定时采样 | 保持现状，Handy 照常使用 |
| `[1/2] MQTT 登录被拒绝（code=5）` | 固件在云模式下不接受本地连接 | 先关掉 Studio / Handy 重试；仍失败 → 开仅局域网，或走下方云端通道 |
| `[1/2] 无法连接 …:8883` | IP 不对 / 不同网段 / 打印机没开机 | 先 `ping` 通打印机再试 |
| `[2/2] 12 秒内没有收到温度上报` | 能登录但不回 `pushall`：云模式被限 / 客户端过多 / 序列号错 | 关 Handy / Studio 重试并核对序列号；仍不行 → 开仅局域网，或走云端通道 |

网页看板同样会提示：若连上了却迟迟没有数据，页面顶部会出现黄色提示条，而不是一直转圈。

**如果云模式被固件挡住、而 Handy 又必须保留**，还有两条路：

- **云端通道（Handy 照常可用）**：通过拓竹账号登录云端 MQTT，订阅同一份 `device/<序列号>/report`。Home Assistant + HACS 的 **Bambu Lab 集成（云端模式）** 已实现这套流程，装好后直接用 HA 的历史曲线即可；需要一台常开且能上网的主机，token 会过期需自动刷新。本项目的 `app.py` 目前只实现本地通道，需要的话可以再扩展云端通道。
- **仅局域网 + 换发送方式**：放弃 Handy，同一 Wi-Fi 下用电脑的 Bambu Studio / OrcaSlicer（通过访问码）发送打印任务；偶尔要用手机时临时切回云模式，切回后本程序会自动重连。

> 测试期间建议先关掉 Bambu Studio / Handy 的实时页面：打印机同时只支持 2~3 个本地客户端。

---

## 4. 配置：网页里管理，不用手动改 `config.json`

**添加打印机不需要编辑任何文件。** 双击 `start.bat` 启动后打开网页，按引导点「＋ 添加打印机」即可；程序会把配置写进同目录的 `config.json`（原子写入，写之前会先在内存中校验）。`config.json` 由程序自动维护，你只在需要调整采样间隔、告警阈值、Webhook 时手动编辑其中的对应字段。

当前 `config.json` 结构（自动生成 / 自动迁移）：

```json
{
  "printers": [
    {
      "id": "p-73b79431",
      "name": "客厅 A1",
      "ip": "192.168.1.50",
      "serial": "03919D5A0000001",
      "access_code": "12345678",
      "poll_interval": 15,
      "model": "N2S"
    }
  ],
  "host": "0.0.0.0",
  "port": 8080,
  "poll_interval": 15,
  "store_interval": 30,
  "retention_days": 0,
  "alerts": { "...": "见 4.2" },
  "thermo": { "room_ceiling": 45.0, "jump_up": 5.0 },
  "control": { "enabled": false, "max_nozzle": 300.0, "max_bed": 100.0 }
}
```

| 字段 | 说明 | 默认 |
| --- | --- | --- |
| `printers` | 打印机列表，由网页「添加 / 编辑 / 删除」自动维护，**不需要手改** | `[]` |
| `printers[].id` | 程序生成的唯一标识（旧版配置迁移过来的那台固定为 `default`） | 自动 |
| `printers[].name` | 自定义名称（最多 24 字）；留空 = 左上角显示自动识别的型号 | `""` |
| `printers[].ip` / `serial` / `access_code` | 打印机局域网 IP、序列号、仅局域网页面上的访问码 | 添加时填写 |
| `printers[].model` | 实时识别到的型号代码（如 `N2S`），下次启动直接显示；改了连接信息会重新识别 | 自动 |
| `printers[].poll_interval` | 这一台每多少秒要一次状态（5~300）；不填用全局值 | 15 |
| `poll_interval` | 全局默认轮询间隔（秒） | 15 |
| `store_interval` | 历史数据多少秒存一条（所有打印机共用） | 30 |
| `retention_days` | 历史数据保留天数：`0` 永久保留；`> 0` 时启动后及每半小时清理一次早于该天数的采样、已恢复告警和操作日志（正在告警的保留）。OpenWrt 安装脚本默认写成 `14`，避免小闪存被占满；改动后需重启程序生效 | 0 |
| `port` | 网页端口 | 8080 |
| `host` | 监听地址，`0.0.0.0` 允许手机访问；只想本机看就改 `127.0.0.1` | 0.0.0.0 |
| `control` | 控制功能（默认关闭）；由控制页「开启控制 / 关闭控制」自动写入，也可手动改 `enabled` | 见 4.3 |

> **从旧版升级**：旧版 `config.json` 顶层是 `ip / serial / access_code`。首次启动新版时会自动把原文件备份为 `config.json.bak-<时间戳>.json`，再把凭据迁进 `printers` 列表（名称留空 → 左上角自动显示识别到的型号），无需你手动改任何东西。

### 4.1 室温模式 `thermo`（可选）

```json
"thermo": { "room_ceiling": 45.0, "jump_up": 5.0 }
```

| 字段 | 说明 | 默认 |
| --- | --- | --- |
| `room_ceiling` | 室温模式下，超过该温度（℃）视为非室温（打印高温或异常高温） | 45.0 |
| `jump_up` | 室温样本相邻采样上升超过该值（℃）即视为一段异常升温 | 5.0 |

判定规则：打印中（`RUNNING/PREPARE/PAUSE/SLICING`）的采样与**打印后的降温尾温**会被自动剔除（尾温从高温一路屏蔽到回落到打印前室温基线附近）；非打印时段若出现不衰减的高温平台（超过 `room_ceiling`）或超过 `jump_up` 的骤升，会识别为「异常升温段」，在页面上逐段给出开关。每台打印机各自计算。

### 4.2 告警与推送 `alerts`（可选）

```json
"alerts": {
  "enabled": true,
  "nozzle_max": 285.0,
  "idle_nozzle_max": 70.0,
  "idle_confirm": 3,
  "heater_drop": 50.0,
  "heater_confirm": 3,
  "hms": true,
  "link_lost_seconds": 90,
  "stale_seconds": 0,
  "webhook_url": "",
  "webhook_type": "auto",
  "notify_recovery": true,
  "smtp": { "host": "", "port": 465, "ssl": true, "user": "", "password": "", "to": "" }
}
```

| 字段 | 说明 | 默认 |
| --- | --- | --- |
| `nozzle_max` | 喷头温度达到该值告警（℃），回落到比它低 10 ℃ 自动恢复 | 285 |
| `idle_nozzle_max` / `idle_confirm` | 待机（未加热）时喷头高于该值、且连续 `idle_confirm` 次不下降（排除打印后正常降温），判为异常升温 | 70 / 3 |
| `heater_drop` / `heater_confirm` | 打印中喷头比目标低超过 `heater_drop` ℃ 并连续确认，判为加热异常 | 50 / 3 |
| `hms` | 打印机上报 HMS 或 `print_error` 非 0 时提醒 | true |
| `link_lost_seconds` | 与打印机断开超过该时长告警（程序会自动重连） | 90 |
| `stale_seconds` | 已连接但多久没收到上报算「数据停止更新」；0 = 自动（约 3 个轮询周期） | 0 |
| `webhook_url` / `webhook_type` | 推送地址。`auto` 会按域名识别企业微信机器人、钉钉机器人、飞书机器人，其他地址发通用 JSON（`title/message/severity/kind/recovered/ts/printer`） | 空 / auto |
| `notify_recovery` | 告警恢复时是否也推送一条 | true |
| `smtp` | 可选邮件通知：SMTP 服务器、端口、是否 SSL、账号、密码（授权码）、收件人（多个逗号分隔）；仅当 `host` 与 `to` 都填了才启用 | 未配不推送 |

> 页面本身也会显示告警（顶部横幅 + 告警记录），并可在告警卡右上角点「开启桌面通知」让浏览器弹通知；Webhook / 邮件是额外通道。阈值对所有打印机生效；推送消息标题会带上打印机名称（自定义名，或识别到的型号），例如 `【客厅 A1】喷头温度过高`。同一台打印机的告警规则各自独立计数与去重。

### 4.3 控制功能 `control`（可选，默认关闭）

```json
"control": { "enabled": false, "max_nozzle": 300.0, "max_bed": 100.0 }
```

| 字段 | 说明 | 默认 |
| --- | --- | --- |
| `enabled` | 是否允许下发控制指令。`false` 时所有控制接口一律 `403`；在 `/control` 页点「开启控制」并确认后自动改为 `true` 并写回 `config.json` | false |
| `max_nozzle` | 页面允许设定的喷嘴目标温度上限（℃），0–350；页面滑块与接口校验都会按它限制 | 300.0 |
| `max_bed` | 页面允许设定的热床目标温度上限（℃），0–150 | 100.0 |

安全约束（接口层强制，不依赖页面）：暂停只在打印中可用、继续只在已暂停可用、停止只在打印中 / 已暂停可用；温度 / 风扇 / 回零 / 点动只在空闲（`IDLE / FINISH / FAILED`）时可用，打印中返回 `409`；点动前必须已回零（`409 not_homed`），挤出 / 回抽要求喷头 ≥ 170 ℃（`409 cold_extruder`）；风扇按机型白名单（A1 / A1 mini 仅模型风扇）；指令 5 秒内未收到打印机成功回执返回 `504`，回执非 `success` 返回 `502` 并附原因。按住连续点动时，程序对每条 `gcode_line` 计数，累计成功 15 条自动换一条新的本地连接（保留「已回零」），以避开 A1 固件每条连接约 20 条 `gcode_line` 的上限。点动受软限位约束：越界步进截断为剩余行程（不足 0.05 mm 不再下发），已到边返回 `409 at_limit`，位置未知返回 `409 no_pos`；`home` 实际下发 `G28` + 停靠（`G90`、`G1 Z20`、`G1 X128 Y128`），成功响应带最新 `pos`。

**关于云模式**：控制指令通过本地 MQTT 下发，按「仅局域网模式」设计与验证；云模式下部分固件本来就会限制本地连接或指令（只读采集可用 `python app.py --check` 判断当前固件是否放行），因此要做控制请先开「仅局域网模式」。

---

## 5. 运行

### Windows

1. 安装 Python 3.9 或更高版本（[python.org](https://www.python.org/downloads/)），安装时勾选 **Add python.exe to PATH**。
2. **双击 `start.bat`**。首次会自动安装依赖 `paho-mqtt`；窗口里会打印访问地址：

   ```
   本机访问   : http://127.0.0.1:8080
   局域网访问 : http://192.168.1.110:8080   （同一 Wi-Fi / 局域网内的手机、电脑打开）
   ```
3. 打开网页：如果还没有打印机，页面会显示「还没有添加打印机」的引导，点「＋ 添加打印机」→ 在弹窗顶部点「扫描局域网」，扫到的设备默认勾选，缺的序列号 / 访问码就地补填，然后点「添加所选」；也可以直接在下方手动填写名称（可选）、IP、序列号、访问码 → 建议先点「测试连接」→「保存并连接」。连上后几秒内就会显示实时温度，左上角显示你起的名字或识别到的型号。
4. 要加第二台：点顶部「＋ 添加」；查看 / 改名 / 删除点「管理」。添加完成后 `config.json` 自动更新，下次启动自动加载所有打印机。
5. 需要控制打印机时：打开顶部「控制」（`/control`），先点「开启控制」并确认；不用时点右上角「关闭控制」。默认是关闭的，不开启时程序只读，不会向打印机发任何控制指令。
6. 窗口保持开着（可最小化）。Windows 防火墙弹窗时选「允许专用网络」，否则手机打不开。

> **从旧版本升级**：直接用新版本文件覆盖（Windows 重新双击 `start.bat`；Linux / OpenWrt 重新运行安装脚本或重启服务）。启动时会自动备份并迁移旧的 `config.json` 和 `data/temperatures.db`，原来的打印机和历史数据都保留；新增的 `operations` 表在启动时自动建在原数据库里，只新增表、不改动已有的 `readings` / `alerts`，无需手动迁移，也没有额外依赖。
>
> 想先不接打印机看看界面：**双击 `demo.bat`**（等价于 `python app.py --demo`），会模拟两台打印机（已命名的「演示机 · 客厅」A1 和未命名的 A1 mini）并生成最近 7 天数据，端口同样是 8080。演示模式下不会保存打印机修改。

### 树莓派 / NAS / Linux 小主机（systemd 一键安装）

把整个 `bambu-thermo` 目录拷到主机上（例如 `~/bambu-thermo`），然后：

```bash
cd bambu-thermo
sudo sh deploy/linux/install.sh              # 默认端口 8080；加 --port 9000 可换端口
```

脚本会依次：检查 Python 3.9+ 与标准库模块 → 复制程序到 `/opt/bambu-thermo` → 缺少 paho-mqtt 2.x 时在 `/opt/bambu-thermo/.venv` 建独立虚拟环境安装（不污染系统 Python；系统里已有 paho-mqtt 2.x 就直接用系统的）→ 创建无登录权限的系统用户 `bambu-thermo` 与数据目录 `/var/lib/bambu-thermo` → 写入并启用 systemd 服务 `bambu-thermo` → 启动并打印访问地址。配置和历史数据都在 `/var/lib/bambu-thermo/`（`config.json`、`temperatures.db`），程序目录保持只读。

- **升级**：用新版本文件覆盖后重新执行 `sudo sh deploy/linux/install.sh`，脚本会更新程序、重启服务，配置和历史数据保留。
- **日志 / 重启**：`sudo journalctl -u bambu-thermo -f`、`sudo systemctl restart bambu-thermo`、`sudo systemctl status bambu-thermo`。
- **连接诊断**：`sudo -u bambu-thermo /opt/bambu-thermo/.venv/bin/python /opt/bambu-thermo/app.py --config /var/lib/bambu-thermo/config.json --check`（如果安装时用的是系统 Python，把 `.venv/bin/python` 换成 `python3`）。
- **卸载**：`sudo sh deploy/linux/uninstall.sh` 停止并删除服务与程序，保留数据；加 `--purge` 连 `/var/lib/bambu-thermo` 和系统用户一起删。
- **手机打不开**：放行防火墙，例如 `sudo ufw allow from 192.168.0.0/16 to any port 8080 proto tcp`（端口按实际改）。

不想装成服务、只想前台跑一下：

```bash
chmod +x start.sh
./start.sh            # 加 --demo 可预览模拟数据；加 --port 9000 换端口
```

`start.sh` 会检查 Python 版本与需要的标准库模块，缺 paho-mqtt 2.x 时用 pip 自动安装（Debian / Ubuntu 遇到 externally-managed-environment 会自动加 `--break-system-packages` 重试），失败时按发行版打印对应的安装命令。也可以直接 `python3 app.py`。手动 systemd 单元模板见 `deploy/linux/bambu-thermo.service.in`；Alpine、容器、非 systemd 系统、手动安装步骤与完整排错见 [`docs/deploy-linux-openwrt.md`](docs/deploy-linux-openwrt.md)。

### OpenWrt 路由器

适用于 **OpenWrt 21.02 及以上**（自带 Python 3.9+：21.02 为 3.9、22.03 为 3.10、23.05 为 3.11、24.10 为 3.12），路由器闪存里能装下 Python 即可（Python 相关软件包约 25–40 MB）。把整个目录传到路由器（例如 `/tmp/bambu-thermo`）后 SSH 登录执行：

```bash
scp -r bambu-thermo root@192.168.1.1:/tmp/
ssh root@192.168.1.1
sh /tmp/bambu-thermo/deploy/openwrt/install.sh
```

脚本会：识别包管理器（OpenWrt 24.10 及更早为 `opkg`，25.12 起为 `apk`）→ 安装 `python3-light python3-openssl python3-sqlite3 python3-paho-mqtt`（软件源没有 `python3-paho-mqtt` 时回退安装 `python3-pip` 再 `pip install paho-mqtt`）→ 复制程序到 `/usr/share/bambu-thermo` → 写入 `/etc/init.d/bambu-thermo`（procd，开机自启）与 `/etc/config/bambu-thermo`（UCI，已有则保留）→ 首次安装写入 `/etc/bambu-thermo/config.json`（**默认 `retention_days: 14`**，自动清理两周前的数据，避免占满闪存）→ 启动并等待端口就绪后打印访问地址。

- 打开 `http://<路由器IP>:8080/`，在网页里点「＋ 添加打印机」添加设备。扫描会自动覆盖 LAN 口（如 `br-lan`）以及其他私有网卡所在网段，路由器默认路由在 WAN 口上也不影响。
- **闪存占用**：数据默认存在 `/etc/bambu-thermo`（overlay 闪存）。实测每台打印机每 30 秒一条约 **0.31 MB / 天**；14 天保留期下 1 台约 4–5 MB、2 台约 9 MB，另有最多约 4 MB 的 WAL 临时文件（正常停止后合并回主库）。闪存紧张时可把 `/etc/config/bambu-thermo` 里的 `db` 指到 U 盘（如 `/mnt/sda1/bambu-thermo/temperatures.db`），或把 `config.json` 的 `retention_days` 调小（`0` 为永久保留）、`store_interval` 调大（如 60 秒，体积减半）；改完执行 `/etc/init.d/bambu-thermo restart`。
- **端口 / 监听地址**：默认读 `config.json`（`0.0.0.0:8080`）；也可在 `/etc/config/bambu-thermo` 里取消注释 `option port` / `option host` 来覆盖，UCI 设置优先。
- **常用命令**：`/etc/init.d/bambu-thermo restart | stop | start`、`logread -e bambu-thermo`（看日志）、`uci show bambu-thermo`、`/etc/init.d/bambu-thermo reload`（改完 UCI 生效）。
- **诊断**：`python3 /usr/share/bambu-thermo/app.py --config /etc/bambu-thermo/config.json --check`。
- **卸载**：`sh /tmp/bambu-thermo/deploy/openwrt/uninstall.sh` 默认保留配置与数据；加 `--purge` 连 `/etc/bambu-thermo` 和 `/etc/config/bambu-thermo` 一起删。Python 软件包不会自动卸载，需要时自行 `opkg remove` / `apk del`。
- **安全与防火墙**：OpenWrt 默认防火墙只允许 LAN 访问路由器、WAN 区拒绝入站，正好符合本程序「只在局域网用」的定位。**不要**把 8080 端口转发到公网，也不要关闭 WAN 区的入站拒绝；控制页一旦开启，局域网内能打开页面的设备都能操作打印机。
- **OpenWrt 上跑演示模式**：`uci set bambu-thermo.main.extra_args='--demo' && uci commit bambu-thermo && /etc/init.d/bambu-thermo restart`（用完改回空值并重启）。

`deploy/openwrt/` 里包含：`install.sh`、`uninstall.sh`、`bambu-thermo.init`（procd 脚本）、`bambu-thermo.uci`（UCI 配置模板）、`config.seed.json`（首次安装的种子配置）。UCI 各选项说明、手动安装步骤（不跑 install.sh 时逐个文件放哪里）、离线安装与更多排错见 [`docs/deploy-linux-openwrt.md`](docs/deploy-linux-openwrt.md)。

---

## 6. 手机访问

- 手机连**和主机相同的 Wi-Fi**，浏览器打开启动时打印的 `http://<主机IP>:8080`。
- 顶部工具栏可切换打印机、添加或管理；iOS Safari / Android Chrome 都可以「添加到主屏幕」，像 App 一样全屏打开。
- 打不开时依次检查：① 手机是否连的同一个 Wi-Fi（不是访客网络 / 开了 AP 隔离）；② 防火墙是否放行 8080 入站（Windows 防火墙选「允许专用网络」；Linux 如 ufw：`sudo ufw allow from 192.168.0.0/16 to any port 8080 proto tcp`；OpenWrt 默认允许 LAN 访问路由器）；③ 主机 IP 是否正确（Windows `ipconfig`；Linux `hostname -I` 或 `ip addr`；启动时的「局域网访问」地址，Linux 安装脚本装完也会打印）。
- 出门在外想看：不要把端口直接映射到公网（页面没有登录鉴权，能添加 / 删除打印机，开启控制后还能操作打印机）；可用 Tailscale / ZeroTier 等组网后访问主机 IP。需要鉴权可在前面加一层 Nginx Basic Auth。

---

## 7. 让它长期运行（开机自启）

**Windows（最简单）**：按 `Win + R` 输入 `shell:startup` 回车，把 `start.bat` 的快捷方式放进去；右键快捷方式 → 属性 → 运行方式选「最小化」。登录后自动在后台运行。

**Windows 任务计划程序**：创建基本任务 → 触发器「计算机启动时」→ 操作启动 `pythonw.exe` 或 `start.bat`，起始于本目录。

**Linux systemd**：运行 `sudo sh deploy/linux/install.sh` 即自动安装为系统服务并设为开机自启（见第 5 节）。服务单元在 `/etc/systemd/system/bambu-thermo.service`（由 `deploy/linux/bambu-thermo.service.in` 生成），以专用系统用户 `bambu-thermo` 运行，只有 `/var/lib/bambu-thermo` 可写，并启用 `NoNewPrivileges`、`ProtectSystem=strict`、`ProtectHome`、`PrivateTmp` 等 systemd 加固。常用：

```bash
sudo systemctl status bambu-thermo      # 状态
sudo systemctl restart bambu-thermo     # 重启（改完 config.json 后）
sudo journalctl -u bambu-thermo -f      # 跟踪日志
```

**OpenWrt（procd）**：`deploy/openwrt/install.sh` 已写入 `/etc/init.d/bambu-thermo` 并 `enable`，开机自启由 procd 负责；`/etc/config/bambu-thermo` 里把 `option enabled` 改成 `'0'` 可临时停用，改完 `/etc/init.d/bambu-thermo restart` 生效。日志用 `logread -e bambu-thermo` 查看。

**其他 Linux（Alpine 等没有 systemd 的系统）**：用 `./start.sh` 前台运行，或交给系统自带的进程守护（OpenRC / runit / s6 / supervisord）托管 `python3 app.py`。停止时请发 `SIGTERM`（`Ctrl+C` 相同）：程序会停掉所有采集线程、关闭网页服务，并把 SQLite 的 WAL 合并回主库后再退出；`systemctl stop` 与 `/etc/init.d/bambu-thermo stop` 都走这个流程。

---

## 8. 网页看板与接口

### 8.1 页面说明

**顶部工具栏（四页共用）**

- 「打印机」下拉：列出所有已添加的打印机，显示「名称 · 型号」或未命名时的型号；切换后当前页面的状态、曲线、统计、任务、告警全部切换到所选打印机。选择会记在浏览器本地（也可以直接用网址 `/?printer=<id>`、`/thermo?printer=<id>`、`/control?printer=<id>` 或 `/files?printer=<id>` 指定）。
- 「＋ 添加 / ＋ 添加打印机」：打开弹窗填写信息添加；「管理」：弹窗列出所有打印机，可编辑或删除（删除需二次确认，可勾选是否同时清除历史数据）。
- 添加弹窗顶部「扫描局域网」：点击后约 2–5 秒列出同网段发现的开机打印机（IP、设备名、型号），未添加过的默认勾选，「已添加」的置灰跳过；缺少序列号 / 访问码的设备会在下方展开输入框，未补全时点「添加所选」会标红提示并不会提交；全部补齐后逐台添加并自动连接。点「重新扫描」可刷新结果。
- 弹窗里的「测试连接」为只读操作：最多约 12 秒，返回成功（含识别到的型号、当前喷头 / 热床温度）或具体失败原因（IP 连不上 / 登录被拒 / 收不到上报）。
- **左上角名称规则**：自定义了名称 → 显示名称（旁边带型号小标签）；没起名 → 显示实时识别到的型号；型号还没识别出来 → 临时显示「拓竹打印机」，识别后自动更新。
- 还没有任何打印机时，页面显示引导卡片（「还没有添加打印机」+ 添加按钮），不会报错。
- 右上角「暗色 / 亮色」按钮：切换亮色（拓竹白底 + 浅绿，默认）与暗色主题；四个页面共用同一个选择（`localStorage`），切换时曲线与统计图立即换色。

**温度计 `/thermo`**

- 右上角：状态点（绿「实时连接」/ 黄「连接中」/ 红「访问码被拒绝」等）+ 打印机状态一行（如「实时连接 · 待机」「实时连接 · 打印中 47%」）+ 时钟。
- 大数字：喷头实时温度；右侧四格：热床温度、喷头目标、热床目标、区间（或室温模式下的可见）最高。
- 图表下方：「室温模式」开关。打开后只画非打印、非降温的室温曲线，纵轴自动折叠到 ±0.5 ℃ 刻度；被剔除的打印时段在图上留空断线，统计行与最高值同步变为室温口径。
- 若检测到异常升温段：图表上方出现黄色提示条，每段一个胶囊开关（显示时间范围、峰值、「显示中 / 已屏蔽」），点一下即可屏蔽该段，图表断线、统计与最高值立即重算（不写入数据库，刷新后恢复默认显示；切换打印机时重置）。
- 可用网址 `/thermo?ambient=1` 直接以室温模式打开；开关状态会记在浏览器本地。
- 普通模式：喷头 + 热床两条完整曲线（含 200 ℃ 打印尖峰），统计与导出与旧版一致。

**控制 `/control`（默认关闭）**

- 未开启时只显示说明卡：控制默认关闭、接口一律拒绝、开启后的风险提示，以及「开启控制」按钮（点击后二次确认）。演示模式（`--demo`）下控制不可用。
- 开启后顶部显示打印状态胶囊与任务名，右上角「关闭控制」；下方五张卡片：
  - **打印控制**：暂停 / 继续 / 停止（按当前状态自动启用或禁用，暂停、停止有二次确认），速度档位四选一（静音 / 标准 / 运动 / 狂暴）。
  - **灯光与打印选项**：机箱灯（或 A1 的工作灯，按上报的 `lights_report` 节点）开 / 关，右侧显示当前状态；打印选项 5 项（提示音、丢步自动恢复、缠料检测、空气打印检测、喷嘴异物检测）各一组开 / 关，未上报当前值的显示「未回报」，点选后标注「已设为 开 / 关」。
  - **喷嘴与热床温度**：两个滑块 + 数字框，显示当前实测与目标；「应用温度」带高温确认，「全部停止加热」一键归零；仅在空闲时可用，底部注明 0 ℃ = 关闭对应加热。
  - **风扇**：按机型列出风扇与当前转速，滑块 0–100%，「应用风扇」下发；「还原」把所有可调风扇恢复为默认 0%（关闭手动调速，需二次确认）；A1 / A1 mini 只有模型冷却风扇。
  - **回零与移动轴**：左侧是十字方向键（上 Y+、下 Y−、左 X−、右 X+），中间是「回零」（`G28`）按钮，下方是 Z 轴「Z+ 上升 / Z− 下降」；右侧是步长 1 / 10 / 30 mm、「打印板（Y 轴反转）」开关与挤出 / 回抽 ±5 mm（喷头低于 170 ℃ 时禁用并显示当前温度）。打印板开关开启后 Y 方向反转（▲ / ↑ 发送 Y−、▼ / ↓ 发送 Y+），按钮上的方向小标签与软限位虚线同步按实际方向显示，说明行会显示「已反转：▲ / ↑ 为 Y−（热床向后）」；设置按浏览器记忆。**按住方向键持续移动、松开即停**（鼠标 / 触摸 / 键盘 / 手柄都一样，正在移动的键高亮），状态行实时显示「正在移动 X+ · 每步 N mm · 已 k 步（约 M mm）· 松开即停」或「已停止：…」；未回零时所有方向键禁用，点击时提示先回零。键盘 `←` `→` X 轴、`↑` `↓` Y 轴、`Page Up` `Page Down` Z 轴（输入框聚焦或在确认弹窗中时不响应）；手柄：左摇杆 X / Y、右摇杆上下 Z、十字键 X / Y，右下角胶囊显示「手柄未连接 / Xbox 手柄已连接（PS 手柄 / Switch 手柄）」。一次按住最多 300 mm 或 12 秒自动停；移动过程中其他控制按钮与步长按钮暂时禁用，松开后恢复。卡片底部显示「位置（估算）：X · Y · Z mm · 软限位范围」，按住时逐拍刷新；已到边的方向键呈虚线、按下只在状态行提示原因；到边时自动停下并提示「已到软限位自动停止」。
- 页面为左右两栏等高排布（左：打印控制 / 温度 / 风扇，右：灯光与选项 / 回零与移动轴），窄屏（≤ 960 px）自动变为单栏。
- 每次操作结果以页面顶部提示条显示：成功会标注「打印机已确认」，失败按原因显示（状态不允许、连接断开、打印机拒绝、5 秒未回执等）。

**存储卡 `/files`（只读）**

- 标题栏旁标注「只读 · 局域网 FTPS 直连」；顶部面包屑从「存储卡」开始，进入子目录后逐级可点；右上角「刷新」重新读取当前目录。
- 列表上方显示「共 N 项（文件夹 x · 文件 y）」；默认按修改时间降序（文件夹置顶）。每行：类型图标、名称、大小（文件夹显示 `—`）、修改时间（今天显示「今天 HH:MM」，今年显示「MM-DD HH:MM」，更早显示年月日；RTC 未校时的 1980 年显示 `—`）、操作（文件夹是「打开」，文件是「下载」）。
- 表头三列「名称 / 大小 / 修改时间」可点击排序：当前列高亮并显示 `▲`（升序）/ `▼`（降序），其余列显示淡色 `↕`；再次点击同一列翻转方向，切换到其它列时从升序开始（默认是修改时间降序）。列头带 `aria-sort`，按钮有说明 `title`。手机端表头隐藏，改为列表上方右侧的「排序」下拉（修改时间新→旧 / 旧→新、名称 A→Z / Z→A、大小大→小 / 小→大），与表头状态同步。
- 排序规则：文件夹始终置顶；文件夹与文件各自按所选字段比较（名称自然排序、大小字节数、修改时间）；未知值（`ts=null` 的目录、无大小的条目）固定排在同组末尾；并列按名称升序。排序方式写入 `localStorage`（`bambu-thermo.sdSort`）并跨目录、刷新保持；切换排序时回到第 1 页。
- 分页：每页 100 项；超过 1 页时列表底部出现分页栏，左侧「第 x / y 页 · 每页 100 项 · 当前第 a–b 项」，右侧「首页 / ‹ 上一页 / 页码 / 下一页 › / 末页」（当前页高亮、不可用的按钮置灰禁用；超过 7 页时页码折叠为「1 … 当前±1 … 末页」）。翻页后平滑滚回列表顶部；手机端隐藏首页 / 末页、分页信息与按钮居中。仅 1 页的目录不显示分页栏；「刷新」保留当前页，进入子目录 / 点面包屑回到第 1 页。
- 点文件夹行 / 名称 / 「打开」进入目录；点文件行的「下载」通过本程序转发下载（浏览器按附件保存，页面顶部提示「已开始下载：…」）。顶部未读秒的 `/api/sdcard/download` 链接也可直接复制使用（例如 `?printer=default&path=cache/xxx.gcode`）。
- 进入目录、刷新时显示「正在读取存储卡…」；空目录 / 读取失败有单独提示，失败时给「重试」「返回根目录」。演示模式会提示「演示模式不读取存储卡」。
- 深色 / 亮色主题、手机宽度均已适配（窄屏把大小与时间收进名称下方的小字，右侧只留「打开 / 下载」按钮；排序用下拉、分页栏居中显示且无横向溢出）；亮色下激活表头为品牌深绿、当前页码浅绿底，暗色下当前页码为橙色。

**总览 `/`**

- 状态卡：状态胶囊（待机 / 准备中 / 打印中 / 已暂停 / 已完成 / 失败）、任务名、进度条与百分比；十格指标：喷头温度、热床温度、层数、预计剩余、当前阶段、速度档位、模型风扇、喉管风扇、喷嘴直径、Wi-Fi 信号；AMS 行（有 AMS 时显示温湿度与耗材）；报错框（`print_error` / HMS）。
- 温度曲线：与温度计同源，另以底色块标注每个打印时段，悬停显示任务名；右上角区间切换与 CSV 导出。
- 运行统计：今日打印 / 非打印时长、今日最高 / 平均喷头、今日采样数；近 14 天每日打印 / 非打印时长柱状图。
- 打印任务：最近 7 天任务表；结果为「完成 / 中断 / 失败 / 进行中」，并给出时长、最高喷头 / 热床温度、层数。
- 告警记录：进行中的告警会在页面顶部以红色（严重）/ 黄色（提醒）横幅展示；记录列表保留最近 15 条及恢复时间。卡片右上角「开启桌面通知」可授权浏览器弹通知（需要页面保持打开；HTTPS 或 localhost 下可用，局域网 HTTP 视浏览器而定）。
- 操作日志（页面最下方）：标题旁标注「仅当前打印机 · 最近 N 条」，右上角「刷新」；每条记录状态圆点（失败为红点）、摘要、合并次数（`×N 次`）或按住移动步数、失败原因（红色「原因：…」）、成功 / 失败标签与时间。首次进入、切换打印机或切回标签页时自动加载最近 20 条；还有更早的记录时底部出现「加载更多」，点击后按游标追加下一页（自动去重）。没有记录时显示引导文案（在控制页执行操作或在管理里增改打印机后就会出现）。记录范围与合并规则见上文「1. 它能做什么 → 操作日志」。
- 顶部状态点与横幅逻辑同温度计。

### 8.2 HTTP 接口

所有数据接口都支持 `?printer=<id>` 指定打印机；**不传时默认第一台**。还没添加打印机时返回 `{"no_printers": true, ...}`；`printer` 指向不存在的 id 时返回 `404 {"error": "...", "code": "printer_not_found"}`。

| 接口 | 说明 |
| --- | --- |
| `GET /api/printers` | 打印机列表（`id / name / title / model_code / model_name / ip / serial / poll_interval / status / connected / has_access_code / demo`），不返回访问码 |
| `POST /api/printers` | 添加打印机，JSON：`name`（可选）、`ip`、`serial`、`access_code`（可选 `poll_interval`）；返回 `201 {printer, printers}`，校验失败 `400 {error}` |
| `PUT /api/printers/<id>` | 修改名称或连接信息（`access_code` 留空 = 保持原值）；只改名称不断开连接，改了 IP / 序列号 / 访问码会自动重启该台连接 |
| `DELETE /api/printers/<id>[?purge=1]` | 删除打印机；`purge=1` 同时删除它的历史采样、告警记录与操作日志（不留删除日志）；不带 `purge` 时历史数据与操作日志保留在库中，并写入一条「删除打印机（历史数据保留）」日志 |
| `POST /api/printers/test` | 只读测试连接（字段同上，编辑时可带 `id` 以在访问码留空时用已保存的值）；返回 `{ok, stage, message, model_code, model_name, nozzle, bed, gcode_state}` |
| `GET /api/latest?printer=id` | 该台当前完整状态（全部字段 + 连接状态 + 打印机名称 / 型号 + 进行中的告警 `alerts`） |
| `GET /api/overview?printer=id&hours=24&days=14&job_days=7` | 总览页聚合：`latest / history(含 segments) / stats / jobs / daily / alerts / today` |
| `GET /api/history?printer=id&hours=24&points=1200` | 历史曲线（分桶平均），附 `segments` 打印时段；`hours=all` 表示全部 |
| `GET /api/history?printer=id&hours=24&points=1200&ambient=1` | **室温模式**：过滤掉打印与降温尾温后的曲线，附 `anomalies` 异常段、`excluded` 被屏蔽采样数 |
| `GET /api/stats?printer=id&hours=24` | 区间内喷头 / 热床的最低、平均、最高 |
| `GET /api/jobs?printer=id&hours=168` | 打印任务列表（由采样推导） |
| `GET /api/daily?printer=id&days=14` | 按天汇总：打印 / 非打印秒数、温度均值与极值 |
| `GET /api/alerts?printer=id&limit=50` | 进行中（`active`）与历史（`recent`）告警 |
| `GET /api/operations?printer=id&limit=20&before=<id>` | **操作日志**：按时间倒序返回该台打印机的操作记录，`limit` 1–100（默认 20，越界自动夹紧）；`before` 为上页最后一条的 `id`，返回更早的一页（不传或非法值 = 从最新开始）；响应 `{operations:[{id, ts, category, action, summary, ok, detail, code, count, steps}], has_more, printer_id}`，`has_more=true` 表示还有更早的记录；未知 `printer` 返回 `404 printer_not_found` |
| `GET /api/sdcard?printer=id&path=<相对路径>` | **存储卡列目录**（只读）：经打印机 FTPS（990）列出 `path`（不传或空 = 卡根目录；支持中文 / 空格 / 逗号，拒绝 `..` 与空字节）；响应 `{printer_id, path, entries:[{name, path, is_dir, size, ts}], total, truncated, limit}`，`ts` 为秒级时间戳，RTC 未校时的 1980 年时间为 `null`；接口按默认顺序返回：文件夹在前（名称自然升序）、文件按 `ts` 降序（并列按名称升序）；页面的排序与分页在浏览器内完成（一次读取后本地排序、每页 100 项，翻页与切换排序不重复连接打印机）；单目录最多返回 500 项（超出时 `entries` 截断、`truncated=true`，`total` 仍为实际数量，页面最多 5 页）。错误：`400 bad_path`、`400 demo`、`404 not_found`（子目录不存在）、`404 no_sdcard`（根目录读不到，未插卡 / 未挂载）、`502 auth_failed`（访问码错误）、`502 ftp_unreachable` / `504 ftp_timeout`（连不上 / 超时）、`502 list_failed` |
| `GET /api/sdcard/download?printer=id&path=<相对路径>` | **存储卡下载**（只读）：流式转发单个文件，响应头 `Content-Disposition: attachment`（`filename*` 保留中文原名）、`Content-Length`、`application/octet-stream`；文件不存在 `404 not_found`、目录 `400 is_dir`、非法路径 `400 bad_path`、演示模式 `400 demo`、访问码 / 连接错误同上 |
| `GET /api/export?printer=id&hours=24` | 导出该台 CSV（文件名 `bambu-<id>-<hours>h.csv`；含状态、任务、进度、层数、风扇、Wi-Fi、AMS 等列；`hours=all` 导出全部） |
| `GET /api/discover` | **扫描局域网**：返回 `{devices, subnets, elapsed}`，每台设备含 `ip / model / model_name / serial / name / via / added`；`added=true` 表示该 IP 已在打印机列表里。演示模式 `400`，上一次扫描未结束 `409`；结果不写入任何配置，只有点「添加所选」才会 `POST /api/printers` |
| `GET /api/control?printer=id` | **控制页状态**：`{enabled, demo, no_printers, limits:{max_nozzle, max_bed}, fans, homed, printer_id, controllable, model_name}`；`fans` 为该机型可调风扇键（`part` / `aux` / `chamber`）；不存在的 `printer` 返回 `404 printer_not_found` |
| `POST /api/control` | 开关控制功能，JSON `{enabled: true/false}`，写回 `config.json → control.enabled`；返回 `{enabled}`。演示模式 `400` |
| `POST /api/printers/<id>/control` | 下发一条控制指令，JSON `{action, ...}`（见下表）；成功返回 `{ok: true, action, result, echo}` |

**控制指令 `POST /api/printers/<id>/control`**（错误统一返回 `{error, code}`，HTTP 状态见括号）：

| `action` | 附加字段 | 说明 / 约束 |
| --- | --- | --- |
| `pause` / `resume` / `stop` | — | 暂停仅 `RUNNING`；继续仅 `PAUSE`；停止 `RUNNING` 或 `PAUSE`；否则 `409 bad_state` |
| `speed` | `level`: 1–4 | 静音 / 标准 / 运动 / 狂暴（`print_speed`）；打印中也可用 |
| `light` | `on`: true/false | 机箱灯 / 工作灯（`ledctrl`，节点取上报的 `lights_report`，默认 `chamber_light`） |
| `option` | `key`, `value`: true/false | `key` ∈ `sound_enable / auto_recovery / filament_tangle_detect / air_print_detect / nozzle_blob_detect`（`print_option`） |
| `temp` | `nozzle`, `bed`（至少一个，单位 ℃，0 = 关闭加热） | `0 ≤ nozzle ≤ max_nozzle`，`0 ≤ bed ≤ max_bed`；仅空闲状态（`IDLE / FINISH / FAILED`），打印中 `409 busy`；对应 `M104 S..` / `M140 S..` |
| `fan` | `part`, `aux`, `chamber`（0–100，至少一个） | 仅空闲；键必须在机型可用风扇内（A1 / A1 mini 只有 `part`，否则 `400 bad_param`）；对应 `M106 P<1/2/3> S<pct×255/100>` |
| `home` | — | 仅空闲；`G28` 后再停靠到热床中央上方（`G90`、`G1 Z20`、`G1 X128 Y128`）；成功后记为已回零，响应含停靠坐标 `pos` |
| `move` | `axis`: `x/y/z/e`，`distance`（mm），可选 `feed`、`quiet` | 仅空闲且已回零（否则 `409 not_homed`）；X / Y 单次 ≤ 30 mm，Z 上升 ≤ 30 / 下降 ≤ 5 mm，E ≤ 20 mm；E 轴需喷头 ≥ 170 ℃（否则 `409 cold_extruder`）；正数正向、负数反向。`quiet: true` 时成功路径不写启动日志（按住连续点动每秒会发多步，避免刷屏；失败仍记录）；`feed` 限制 60–6000 mm/min（默认 X / Y 3000、Z / E 900）。软限位（X 4–252 / Y 4–252 / Z 2–248 mm，随机型）：越界步进截断为剩余行程并返回 `clamped: true`、`moved`（实际距离）、`requested`；已到边返回 `409 at_limit`；位置未知（打印过 / 别处移动过）返回 `409 no_pos`；成功响应含最新 `pos`（`{x, y, z}`） |

其它错误码：`403 control_disabled`（控制未开启）、`409 not_connected` / `unknown_state`（未连接或尚未收到状态）、`504 timeout`（5 秒内没等到回执）、`502 rejected`（打印机回执非 success，`error` 里带原因）、`400 bad_param / bad_action`、`400 demo`（演示模式）。

`/api/discover` 示例（真实 A1，尚未添加时）：

```json
{ "devices": [ { "ip": "192.168.1.50", "model": "", "model_name": "A1", "serial": "039000000000000",
                 "name": "3DP-000-000", "via": "ssdp", "added": false } ],
  "subnets": ["192.168.1.0/24"], "elapsed": 1.8 }
```

`/api/latest` 示例（节选）：

```json
{
  "server_time": 1798090276, "status": "connected", "connected": true,
  "printer_id": "p-73b79431", "name": "客厅 A1", "title": "客厅 A1",
  "model_code": "N2S", "model_name": "A1", "ip": "192.168.1.50",
  "last_report_at": 1798090274, "poll_interval": 15, "store_interval": 30, "samples": 42,
  "latest": { "nozzle": 26.0, "nozzle_target": 0.0, "bed": 26.9, "bed_target": 0.0, "chamber": 5.0, "gcode_state": "FINISH", "..." : "..." },
  "alerts": []
}
```

`/api/history?...&ambient=1` 的 `anomalies` 示例：

```json
{ "points": [[1798085700000, 25.1, 26.3, null], [1798086480000, null, null, null], ...],
  "bucket": 72, "excluded": 314, "samples": 2562,
  "anomalies": [ { "id": "high-1798091400", "kind": "high", "start": 1798091400000, "end": 1798092300000, "peak": 78.4, "samples": 30 } ] }
```

`/api/operations` 示例（真实 A1，节选；`ok=false` 的记录 `detail` 为失败原因、`code` 为错误码）：

```json
{ "printer_id": "default", "has_more": true,
  "operations": [
    { "id": 16, "ts": 1798128465, "category": "control", "action": "fan",  "summary": "调节风扇：模型冷却风扇 0%", "ok": true,  "detail": "", "code": "", "count": 1, "steps": 1 },
    { "id": 5,  "ts": 1798128368, "category": "control", "action": "home", "summary": "回零", "ok": false, "detail": "控制功能未开启：请先到「控制」页面开启控制。", "code": "control_disabled", "count": 2, "steps": 1 },
    { "id": 2,  "ts": 1798128366, "category": "control", "action": "jog",  "summary": "X 轴正转，按住移动 20 mm（4 步）", "ok": true, "detail": "", "code": "", "count": 1, "steps": 4 }
  ] }
```

`/api/sdcard` 示例（真实 A1 的卡根目录，节选）：

```json
{ "printer_id": "default", "path": "", "total": 11, "truncated": false, "limit": 500,
  "entries": [
    { "name": "cache", "is_dir": true, "size": 0, "ts": 1773676800, "path": "cache" },
    { "name": "model", "is_dir": true, "size": 0, "ts": 1753804800, "path": "model" },
    { "name": "timelapse", "is_dir": true, "size": 0, "ts": null, "path": "timelapse" },
    { "name": "小型卡扣收纳盒.gcode.3mf", "is_dir": false, "size": 2211853, "ts": 1798129260, "path": "小型卡扣收纳盒.gcode.3mf" },
    { "name": "page_1.gcode", "is_dir": false, "size": 64342, "ts": 1773763200, "path": "page_1.gcode" }
  ] }
```

错误响应示例：`400 {"error": "路径不合法。", "code": "bad_path"}`、`404 {"error": "目录不存在或无法访问（可能已在打印机上被删除或重命名）。", "code": "not_found"}`、`502 {"error": "存储卡登录被拒绝：访问码不正确（请在打印机「设置 → 仅局域网」核对访问码，并在本程序的管理里更新）。", "code": "auth_failed"}`。

`category` 取值：`control`（控制指令，`action` 为具体动作或 `jog`）、`system`（`control_on / control_off`）、`printer`（`add / update / remove`）。`count` 为失败合并次数，`steps` 为按住移动合并的步数。

---

## 9. 常见问题

**Q：第一次运行，网页说「还没有添加打印机」，怎么开始？**
这是正常的：新版不要求先填配置文件。点页面上的「＋ 添加打印机」，在弹窗里填打印机屏幕上的 IP、访问码和序列号（名称可选），建议先点「测试连接」看是否成功（成功会显示识别到的型号和当前温度），再点「保存并连接」。程序会自动写入 `config.json` 并开始采集，几秒到十几秒内首页就会显示实时数据。

**Q：左上角为什么不显示「A1」而是我的名字 / 为什么显示「拓竹打印机」？**
左上角优先显示你给这台打印机起的名称；起了名时旁边的小标签显示型号。没起名就显示实时识别到的型号（A1 / A1 mini / P1S 等），型号在连接成功后由固件 `get_version` 的 `project_name` 识别，通常几秒内出现；还没连上或还没识别出来时临时显示「拓竹打印机」，之后会自动更新。把名称清空保存即可回到显示型号。

**Q：我有多台打印机，怎么添加和切换？**
每台都在同一台主机上添加一次（每台各自的 IP、序列号、访问码），顶部下拉即可切换；图表、统计、任务、告警、室温模式、导出全部按当前所选打印机隔离。告警推送标题会带打印机名称。历史数据存在同一个数据库里，按 `printer_id` 区分。

**Q：型号识别可靠吗？支持哪些机型？**
从固件 `get_version` 响应读取 `project_name` 后按常见代码映射：`N2S` / `N2` → A1，`N1` → A1 mini，`C11` → P1P，`C12` → P1S，`C13` → X1E，`N7` → P2S，`N6` → X2D，`BL-P001` → X1 Carbon，`BL-P002` → X1，`O1D` / `O1E` / `O1S` / `O1C2` → H2D / H2D Pro / H2S / H2C；个别固件在 `print.machine` 里直接带型号代码也会读取。未收录的新机型会原样显示固件代码；拿不到代码时按序列号前缀兜底（`039…` → A1，`030…` → A1 mini）。映射在 `app.py` 顶部的 `MACHINE_NAMES` 里，可自行补充。

**Q：点「扫描局域网」扫不到设备，或者扫到了但缺序列号 / 访问码？**
先在确认打印机已开机、主机和打印机在同一个 Wi-Fi / 局域网（不需要外网；扫描会对已添加打印机所在网段、`lan_ip()` 所在网段，以及 Linux / OpenWrt 上其他私有网卡（如 `br-lan`）所在网段逐个尝试 TCP 8883 端口，约 0.35 秒一台，同时听 SSDP，整体 2–6 秒；虚拟网卡 / 容器 / VPN 隧道网段不扫，最多 6 个 `/24` 网段）。扫不到常见原因：打印机和主机在不同网段或被 AP 隔离（访客 Wi-Fi / VLAN）、主机没有到打印机网段的路由、SSDP 组播被路由或无线设置过滤（不影响 TCP 8883 探测）、打印机没开「仅局域网模式」。扫到的设备会带出 IP、设备名（`3DP-000-000` 这类）和型号（按序列号前缀推断），**序列号**通常能从 SSDP 响应里读到，读不到就需要按打印机 设置 → 设备 填写；**访问码**不会在局域网里广播，必须在打印机屏幕 设置 → 网络 → 仅局域网模式 查看后手填。把缺的项在对应设备下方输入框补上，再点「添加所选（N 台）」即可（缺项会标红并阻止提交）。

**Q：控制页为什么只有一张说明卡、按钮都是灰的？怎么开启？**
控制默认关闭，这是有意的：未开启时所有控制接口返回 `403 control_disabled`。在 `/control` 页点「开启控制」并确认后即可使用，开启状态写入 `config.json → control.enabled`；想关回去点页面右上角「关闭控制」。注意开启后**局域网内任何能打开这个页面的设备都能操作你的打印机**（没有登录 / 权限校验），请只在可信的家庭网络使用。演示模式（`--demo`）下控制不可用。

**Q：为什么有些控制按钮点不了 / 提示「当前状态不支持」？**
按打印机实时状态做了保护：暂停只在打印中可用、继续只在已暂停可用、停止只在打印中 / 已暂停可用；温度、风扇、回零、点动只在空闲（`IDLE / FINISH / FAILED`，也就是页面上的「待机 / 已完成 / 失败」）时可用，打印中会被接口以 `409 busy` 拒绝；点动必须先回零（`G28`）；挤出 / 回抽要求喷头 ≥ 170 ℃。另外打印机上报状态比指令回执晚 1–3 秒，刚点完按钮时另一组按钮可能还停留在旧状态，稍等一两秒或页面自动刷新后再操作。

**Q：点了控制按钮，页面提示「打印机没有响应（等待回执超时）」或「打印机拒绝」？**
控制指令和只读采集走同一条本地 MQTT 连接（`device/<序列号>/request`），5 秒内没收到打印机回执就报超时。先确认：① 打印机处于「仅局域网模式」——部分固件在云模式下限制本地控制（只读能否用可跑 `python app.py --check`）；② 打印机在线、没被 Bambu Studio / Handy 占用连接；③ 看启动窗口的 `控制：… → 成功 / 失败` 日志与具体报错。失败不会写入任何历史数据，也不会重试。

**Q：打印选项（提示音 / 缠料检测等）为什么显示「未回报」？**
A1 等机型的固件不上报 `print_option` 各项的当前值，所以页面无法知道它是开是关：对没点过的项显示「未回报」，点选后只记录你这次设置的值并标「已设为 开 / 关」。实际状态以打印机屏幕或 Bambu Studio 为准。

**Q：为什么 A1 的风扇卡片只有一个「模型冷却风扇」？**
按机型开放：A1 / A1 mini 硬件上只有模型冷却风扇（`M106 P1`）；P1 / X1 系列还有辅助风扇（P2）与腔体风扇（P3），界面会自动按机型列出。直接调用接口给 A1 下发 `aux` / `chamber` 会被拒绝（`400 bad_param`）。另外 A1 的 `cooling_fan_speed` 上报值和下发百分比不是一一对应（固件内部换算），以页面显示的当前值为参考即可。

**Q：回零和点动安全吗？按住方向键一直走是怎么回事？**
回零（`G28`）会让 X / Y / Z 三轴回到机械原点并探测热床，和打印机菜单里的「回零」相同：请先确认打印平台上没有已打印好的模型、废料或其它遮挡物，喷头附近无杂物。完成后程序会把喷头停到热床中央上方 20 mm，并从这一点按每次移动量推算位置：点动有软限位（A1：X / Y 4–252 mm、Z 距热床 2–248 mm），越界会截断到剩余行程并自动停下，不会顶到机械限位；程序只在空闲状态允许回零 / 点动，单步距离限制 X / Y ≤ 30 mm、Z 上升 ≤ 30 mm / 下降 ≤ 5 mm、挤出 ≤ 20 mm；打印过程中这些接口一律拒绝。重新连接打印机、开始过打印任务后需要重新回零（程序不会假定轴位置）；在打印机屏幕 / Bambu Studio 里手动移动过轴后也请重新回零，以免估算位置失准。

**Q：按住方向键持续移动是怎么实现的？松开后还会继续走吗？**
页面在你按住方向键（或键盘方向键、手柄摇杆 / 十字键）期间，按当前步长一步一步连续下发短距离移动（X / Y 3000 mm/min、Z 900 mm/min，所以 10 mm 步长大约 5 步 / 秒、1 mm 步长最快约 15~20 步 / 秒），每一步都等打印机回执再发下一步；一松开就停止下发，打印机手里最多只有正在执行的那一步（≤ 1 个步长），不会把「剩下的路」走完。按住时切换步长按钮是禁用的（松开后生效）；一次按住最多 300 mm 或 12 秒自动停止并提示；按住期间暂停 / 温度 / 风扇等其他按钮会暂时禁用（页面直接拦住不下发），窗口失焦或切到后台也会自动停。

**Q：为什么长时间按住时偶尔会停顿约 1 秒？**
A1 固件对每条本地 MQTT 连接只处理约 20 条 `gcode_line`，超过后这条连接就不再回执（重连即恢复）。程序累计成功 15 条后会自动换一条新连接，所以停一会儿再按、或一次按住 15 步以内都感觉不到；只有**一次连续按住超过约 15 步**时，中途换连接会有约 0.9~1 秒的停顿，然后继续走（位置和「已回零」状态不受影响）。这是打印机固件的限制，换连接后又会满额 15 步。10 mm / 30 mm 步长下 15 步相当于按住 3 秒 / 9 秒，1 mm 步长下约 0.8 秒。

另外，松开约 2.4 秒后如果已累计满 10 步，程序会在空闲时提前换好连接（约 0.9 秒）；如果恰好这时又开始按住方向键，第一步会等连接换好再走（停顿约 1 秒以内），之后正常连续移动，不会出现「未连接」报错。

**Q：手柄连上了没反应？**
手柄需先连到电脑并被浏览器识别（Xbox 手柄蓝牙 / USB 均可，按手柄上的 Xbox 键唤醒）。插上或配对后按任意键 / 摇杆，页面右下角胶囊会从「手柄未连接」变成「Xbox 手柄已连接」（PS 手柄 / Switch 手柄同理）。映射：左摇杆前后左右 = Y / X 轴，右摇杆上下 = Z 轴，十字键 = X / Y 轴（与左摇杆等效）；摇杆推过一半行程即触发，回中即停。浏览器要求页面在前台且获得过焦点；未回零 / 非空闲时推摇杆不会移动，并会提示原因。注意手柄方向按 Xbox 习惯定义（摇杆上 = Y+ / 喷头向里，下 = Y−）；若开启了「打印板」（Y 轴反转）开关，手柄的 Y 方向同样会反转（上推 = Y−）。

**Q：开启控制会改变原来的温度计 / 采样数据吗？**
不会。控制指令不写入历史采样表；你手动加热或开风扇后，温度曲线会如实记录打印机的新状态（和真实打印一样），仅此而已。「关闭控制」也不会改变打印机当前状态（正在打印的任务、已设定的温度与风扇都不受影响），只是页面与接口不再下发指令。

**Q：双击 `start.bat` 一闪而过，8080 打不开？**
正常时窗口会停住并显示内容（哪怕出错也会 `pause` 等你按键）。如果还是一闪而过，属于 cmd 解析脚本失败，请确认用的是当前版本的 `start.bat`（纯 ASCII + CRLF 换行）。另外「配置不完整就退出」的旧行为已取消：没有任何打印机时程序也会正常启动并打印访问地址，进页面添加即可。若窗口提示找不到 Python，请从 python.org 安装 3.9+ 并勾选 **Add python.exe to PATH**。

**Q：添加时提示「访问码被拒绝」或「连接被拒绝（code=5）」？**
先点弹窗里的「测试连接」看具体原因，再按顺序排查：① 访问码是否为当前值（打印机 设置 → 网络；编辑打印机时访问码留空表示沿用原来的）；② 关掉 Bambu Studio / OrcaSlicer / Handy 的实时页面（打印机只支持 2~3 个本地客户端）；③ 若打印机处于**云模式**，可能是当前固件限制本地连接——命令行 `python app.py --check` 看结论（见 3.1），必要时开「仅局域网模式」；④ 必要时再打开「开发者模式」；⑤ 重启打印机。测试连接返回失败时**不会**保存，修改正确后再保存即可。

**Q：提示「无法连接 …:8883」/「打印机未连上」？**
确认打印机开机、和主机在同一网段（不是访客 Wi-Fi / 不同 VLAN），IP 填写正确，电脑能 `ping` 通它；编辑打印机核对 IP。程序每 20 秒自动重连，恢复后无需重启。

**Q：页面显示「已连接 · 等待数据」、顶部有黄色提示？**
说明 MQTT 登录成功，但没收到温度回复。最常见的是云模式下固件限制 `pushall` 轮询；先关掉 Handy / Studio 再等 30 秒，仍无数据就运行 `python app.py --check`，或开启「仅局域网模式」。序列号填错也会这样（订阅不到 report 主题），可用「测试连接」快速确认。

**Q：为什么温度十几秒才跳一次？**
打印机空闲时基本不主动推送变化，读数由 `poll_interval` 的 `pushall` 触发，所以页面刷新节奏 ≈ `poll_interval`（默认 15 秒，页面每 3 秒拉一次最新快照）。想更快可把 `config.json` 里的 `poll_interval` 改成 5~10 秒，但没必要。

**Q：读数比房间温度高 2 ℃ 正常吗？**
正常。喷头组件在机内，靠近主板、电机和热床，待机时整体比环境高 1~3 ℃，且刚打印完会有一段降温余温。可以同时看热床温度（通常更接近室温）来对照。

**Q：打印时曲线被 200 ℃ 的尖峰压扁了？**
正常。切到 1 小时 / 6 小时或打印结束数小时后再看 24 小时图，待机段就会展开；也可以开室温模式。统计行的「最低 / 平均 / 最高」是真实值，不受坐标轴影响。

**Q：数据存在哪？会丢吗？可以清掉某台的数据吗？**
`data/temperatures.db`（SQLite，WAL 模式；Linux 一键安装为 `/var/lib/bambu-thermo/temperatures.db`，OpenWrt 为 `/etc/bambu-thermo/temperatures.db`），所有打印机共用，按 `printer_id` 隔离。里面三张表：`readings` 温度 / 状态采样（默认 30 秒一条：一天 2880 条、一年约 105 万条，实测每条约 114 字节、每台约 0.31 MB / 天）、`alerts` 告警、`operations` 操作日志（每台最多 2000 条，几百 KB 量级）。默认永久保留，可在 `config.json` 里设 `retention_days`（如 30）让程序自动删除更早的采样、已恢复告警和操作日志（OpenWrt 安装脚本默认 14 天）。删除打印机时默认**保留**历史数据与操作日志（不再显示），在删除确认里勾选「同时删除它的历史温度数据」（API `/api/printers/<id>?purge=1`）即可彻底清掉该台的采样、告警与操作日志；删掉整个数据库文件则清空所有历史。换主机时拷贝整个数据库文件（以及 `config.json`）即可迁移；停止服务时程序会把 WAL 合并回主库，运行中主库旁最多有一个约 4 MB 的 `-wal` 临时文件。

**Q：为什么总览页没有操作日志，或提示「操作日志暂不可用：请重启程序（更新后端；Windows 重新运行 start.bat，Linux 重启服务）后刷新页面」？**
这通常是从旧版本升级后没有重启后端：操作日志表 `operations`、`/api/operations` 接口与主题静态资源都在 `app.py` 里。只刷新页面能看到新卡片，但拿不到日志、也没有亮色主题资源；Windows 关掉启动窗口重新双击 `start.bat`，Linux 执行 `sudo systemctl restart bambu-thermo`，OpenWrt 执行 `/etc/init.d/bambu-thermo restart`，然后再刷新页面。操作日志表在启动时自动创建，只新增表、不改动已有的 `readings` / `alerts`，无需手动迁移、没有额外依赖；升级前发生的操作没有日志（不会回填），从升级后开始记录。

**Q：为什么打开是亮色？想用回原来的暗色怎么办？**
新用户默认亮色（拓竹白底 + 浅绿）。点页面右上角的「暗色」即可切回原来的深色界面，按钮会变成「亮色」；选择记在当前浏览器的 `localStorage`（键 `bambu-thermo.theme`），同一浏览器四个页面通用；换浏览器、无痕窗口或清除网站数据后会回到默认亮色。这个主题只影响页面配色，不影响采集、控制和数据。

**Q：操作日志里为什么有的操作只有一条、有的显示 ×N 次或很多步？**
按住方向键连续移动（或手柄 / 键盘连发）每 0.1–0.2 秒就发一步，程序按「同一轴、同一方向、间隔 ≤ 20 秒」合并成一条并累计实际距离和步数（例如「X 轴正转，按住移动 20 mm（4 步）」），到软限位被截断时追加说明并结束本次合并。失败记录按「15 秒内同一动作、同一原因」合并为一条并标注 `×N 次`（面向误触连点或反复被拒）；成功、失败、不同动作或不同原因之间不会合并。日志只作记录，不改变任何控制行为。

**Q：室温模式为什么把某段高温删掉了？会不会误删？**
室温模式剔除两类：① 打印状态（`RUNNING/PREPARE/PAUSE/SLICING`）的采样；② 打印结束后从高温一路回落到打印前基线附近的降温尾温（按时间连续衰减判断，回到基线后自动恢复采入）。若打印机在非打印时段出现**不衰减**的高温（例如待机喷嘴烧到 78 ℃ 而状态仍是待机或已完成），它不会当作尾温删掉，而是识别为「异常高温段」，由你决定显示还是屏蔽。阈值可在 `config.json → thermo` 调整。

**Q：异常升温段是怎么判定的？屏蔽后数据还在吗？**
两类：非打印状态下温度高于 `room_ceiling`（默认 45 ℃）且不呈降温趋势的段，记为「异常高温」；室温样本相邻采样上升超过 `jump_up`（默认 5 ℃）并维持高位的段，记为「异常升温」。屏蔽只是页面绘图与统计时跳过该时间段，数据库原始采样不变，点一下开关即可恢复显示。

**Q：告警会弹到哪里？为什么我没收到？**
默认只在页面显示（顶部横幅 + 告警记录）。要推到手机，在 `config.json → alerts.webhook_url` 填企业微信 / 钉钉 / 飞书群机器人地址（或任意能收 POST 的地址），程序会按域名自动匹配消息格式；需要邮件就再配 `smtp`。推送失败会在启动窗口打印原因（网络、机器人关键词校验等）。浏览器桌面通知需在总览页点「开启桌面通知」授权一次，且页面保持打开。多台打印机时每条告警都带打印机名称，方便区分是哪台。

**Q：打印任务和每日统计是从哪来的？重启会丢吗？**
全部由采样表里的 `gcode_state`、`subtask_name`、`layer_num` 等字段按时间分段推导（并且按 `printer_id` 分开算），不依赖内存状态，所以重启、断电、升级都不会丢任务记录；开始记录前的旧采样只有温度，不参与任务 / 打印时长统计。

**Q：Bambu Studio / Handy 在仅局域网模式下看不了存储卡文件，这个页面是怎么做到的？**
官方软件在仅局域网模式下关闭了存储卡页面（就是那条「在仅局域网模式下不支持浏览存储中的文件」的提示），但打印机自带的 FTPS 服务（端口 990、隐式 TLS、用户名 `bblp`、密码 = 访问码）在局域网里仍然可用，根目录 `/` 就是 microSD 卡。本项目新增的 `/files` 页由后端直连 FTPS 列目录、下载文件，不经过云端，也不用改打印机设置；访问码就是添加打印机时填的那个，改动过的话到「管理」里更新即可。

**Q：存储卡页能上传文件、删除文件或直接从卡开始打印吗？**
目前是**只读**：只能列目录和下载，不提供上传 / 重命名 / 删除 / 从卡直接打印，避免误删模型或误触发打印运动；要往卡里放入文件，仍可用 Bambu Studio 的「发送」。从卡直接发起打印属于另一套 MQTT 指令，需要时再单独评估。

**Q：存储卡页怎么翻页和排序？排序为什么和印在表头上的箭头不完全一致？**
每页固定 100 项，超过一页时列表底部分页栏可以「首页 / 上一页 / 下一页 / 末页」或直接点页码，翻页后自动回到列表顶部；只有 1 页时不显示分页栏。排序点表头「名称 / 大小 / 修改时间」（手机端用列表上方的「排序」下拉），再点同一列切换升序 / 降序，选择的排序会记在浏览器里，刷新或切换目录后保持。规则是**文件夹永远在前**，然后才是文件，两者在各自组内按所选字段排序；没有大小或未知时间的条目固定排在同组最后，不会因为切换升序 / 降序跑到前面；并列时按名称升序。所以如果一列里上面全是文件夹、箭头只对文件生效，这是有意的分组方式。排序与分页一次读取后在页面内完成，不再重复连接打印机，所以点表头 / 翻页都是即时的。单目录最多列出前 500 项（最多 5 页）。

**Q：存储卡读取失败，或者文件时间显示「—」是怎么回事？**
按页面提示处理：提示访问码不正确 → 到「管理」里更新访问码；提示连接不到 / 超时 → 确认打印机已开机、与电脑在同一局域网；提示没有识别到存储卡 → 检查 microSD 卡是否插好并挂载；演示模式不连接真实打印机。文件时间显示 `—` 表示打印机没给出可信时间（例如刚上电 RTC 还是 1980 年），不影响下载。下载大文件时保持页面打开直到浏览器保存完成；若刚在打印机上删过文件，点「刷新」重新读取。

**Q：Linux 上 `./start.sh` 提示 externally-managed-environment，或装不上 paho-mqtt？**
Debian 12 / Ubuntu 23.04 之后的系统 Python 禁止直接 `pip install`。最省事是用 `sudo sh deploy/linux/install.sh`：它会把依赖装进 `/opt/bambu-thermo/.venv` 独立虚拟环境，不动系统 Python。若想手动前台运行，三种办法任选：① 自建虚拟环境：`python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && .venv/bin/python app.py`；② 安装 `python3-venv`（`sudo apt install -y python3-venv`）或 `python3-pip` 后重跑 `./start.sh`（脚本会自动加 `--break-system-packages` 重试）；③ `python3 -m pip install --user paho-mqtt`。注意需要 **paho-mqtt 2.x**：发行版自带的 `python3-paho-mqtt` 若还是 1.x，启动后连接日志会提示「paho-mqtt 版本过旧」，请用 pip 安装 2.x。

**Q：Linux 安装脚本提示失败 / 服务起不来，怎么查？**
脚本在不动手前会检查：是否 root、是否为 systemd 系统、Python 是否 ≥ 3.9、标准库模块是否齐全。失败时按提示处理：没有 `python3-venv` / `python3-pip` 就 `sudo apt install -y python3-venv python3-pip` 后重跑；无法联网装 paho-mqtt 时手动下载 2.x 的 wheel 离线安装。服务起不来看 `journalctl -u bambu-thermo -n 50 --no-pager`；8080 被占用时用 `--port` 重新运行安装脚本，或改 `/var/lib/bambu-thermo/config.json` 的 `port` 后 `sudo systemctl restart bambu-thermo`。容器 / Alpine 等没有 systemd 的环境请直接用 `./start.sh`。

**Q：OpenWrt 安装时提示缺包，或找不到 `python3-paho-mqtt`？**
先 `opkg update`（OpenWrt 25.12+ 用 `apk update`），并确认固件 ≥ 21.02（Python 3.9+）。需要的软件包：`python3-light python3-openssl python3-sqlite3 python3-paho-mqtt`（paho 包会自动带上 `python3-urllib`、`python3-logging`、`python3-uuid`）。官方 packages 源里有 `python3-paho-mqtt`（2.2.0）；若你的源被裁剪或版本较旧没有这个包，安装脚本会自动回退 `python3-pip` + `pip install paho-mqtt`。可手动验证模块是否齐全：`python3 -c "import ssl, sqlite3, paho.mqtt.client as m; print(m.CallbackAPIVersion)"`。安装前用 `df -h /overlay` 确认 overlay 剩余空间足够（Python 相关包加程序约 25–45 MB）；空间不够可先清缓存或做 extroot / 挂 U 盘。

**Q：OpenWrt 上服务起不来，或 8080 打不开？**
先看日志：`logread -e bambu-thermo`（或 `/etc/init.d/bambu-thermo restart` 的即时输出）；看进程：`pgrep -af bambu-thermo`；看端口：`netstat -lnt | grep 8080`（或 `ss -lnt`）。常见原因：① 端口被其他服务占用——在 `/etc/config/bambu-thermo` 里设 `option port '8081'` 后 `/etc/init.d/bambu-thermo restart`；② UCI 里 `option enabled` 被设为 `0`；③ 改过防火墙规则，LAN 区不能访问路由器的 8080——用 `uci show firewall` 检查，默认配置无需改动；④ 缺模块或 Python 版本过低——按上一条验证。

**Q：OpenWrt 上点「扫描局域网」找不到打印机？**
扫描范围是：已添加打印机所在的 `/24`、`lan_ip()` 所在 `/24`，以及 Linux / OpenWrt 上所有私有网卡（如 `br-lan`）所在 `/24`（虚拟网卡、容器、VPN 隧道不扫，最多 6 个网段）。路由器默认路由在 WAN 口（哪怕是公网 IP 或 100.64 CGNAT）不影响扫描——`lan_ip()` 会优先返回 `br-lan` / `lan*` 网口的地址。仍然扫不到时检查：打印机是否在访客 Wi-Fi / 其他 VLAN 且没有路由、AP 是否开启了客户端隔离、主机与打印机是否二层可达。SSDP 组播在部分路由器 / 无线设置下会被过滤，但 TCP 8883 探测仍能发现设备；实在扫不到就手动填 IP、序列号、访问码添加。

**Q：OpenWrt 闪存会被数据库占满或写坏吗？**
每台打印机每 30 秒一条，实测约 114 字节/条、0.31 MB/天。OpenWrt 安装脚本默认写入 `retention_days: 14`，即 1 台约 4–5 MB、2 台约 9 MB，远小于常见的 overlay 空间；程序每半小时检查一次，启动后几秒先清理一次，删除过期采样、已恢复告警和操作日志并 `wal_checkpoint(TRUNCATE)`。WAL 最多约 4 MB，正常停止服务时合并回主库。想更省：把 `config.json` 的 `store_interval` 改成 `60`（体积减半）、`retention_days` 改小，或在 `/etc/config/bambu-thermo` 把 `db` 指到 U 盘；`retention_days: 0` 为永久保留。改完都会在下次启动 / 下次清理时生效（`restart` 服务）。

**Q：服务停止或断电时数据会丢吗？**
正常停止（`Ctrl+C`、`systemctl stop`、`/etc/init.d/bambu-thermo stop`）会先停采集线程和网页服务，再做 `wal_checkpoint(TRUNCATE)` 把 WAL 合并回主库，数据完整。直接断电或 `kill -9` 也不会丢已提交的数据——WAL 模式下次启动会自动恢复，只是 `-wal` 文件会留到下次正常退出才合并。若怀疑数据库损坏，先停服务并把 `temperatures.db` 及其 `-wal` / `-shm` 一起备份，再排查磁盘空间。

**Q：Linux / OpenWrt 上怎么跑演示模式或临时测试实例？**
Linux：`./start.sh --demo`（或 `python3 app.py --demo --port 8081 --config test.json --db data/test.db`）。OpenWrt：`uci set bambu-thermo.main.extra_args='--demo' && uci commit bambu-thermo && /etc/init.d/bambu-thermo restart`，用完执行 `uci delete bambu-thermo.main.extra_args` 并重启。演示模式不连接真实打印机、不保存配置修改；同一台打印机本地同时只支持 2~3 个客户端，测试时不要与正式实例同时连同一台打印机。

**Q：升级后旧配置和旧数据还在吗？**
在。旧版 `config.json`（顶层 `ip / serial / access_code`）首次启动会先备份为 `config.json.bak-<时间戳>.json`，再迁入 `printers` 列表（那台打印机的 `id` 为 `default`，名称留空，左上角显示识别到的型号）。旧数据库会先备份为 `data/temperatures.bak-<时间戳>.db`，再把采样表重建为 `(printer_id, ts)` 联合主键的多打印机结构并补齐字段；旧采样归到这台迁移出来的打印机（如果旧数据对应的打印机已被删除、库里只剩未归属数据，则归给之后添加的第一台打印机），历史曲线和统计全部保留。

**Q：能同时开两个实例吗（比如临时测试）？**
可以：`python app.py --port 8081 --config test-config.json --db data/test.db` 使用独立配置与数据库；注意同一台打印机本地同时只支持 2~3 个 MQTT 客户端，测试时不要和正式实例同时连同一台打印机。

**Q：能在打印机上直接跑吗？**
不能。打印机固件不开放第三方程序运行环境，需要一台常开的主机做采集与网页服务。

**Q：除了这个方案还有别的吗？**
如果主机上已经跑了 Home Assistant，可以用 HACS 的 Bambu Lab 集成（或官方云集成）直接得到温度实体并复用 HA 的历史图表，适合想要「全屋智能联动」的场景；本项目的优势是不依赖 Home Assistant、部署轻、多打印机集中看板、页面和采样间隔都可控，而且提供 CSV 与 JSON 接口。注意 HA 的本地集成同样依赖仅局域网模式。

---

## 10. 安全与注意事项

- **默认只读采集**：未开启控制时，程序只向 `device/<sn>/request` 发 `pushall`（请求状态）与 `get_version`（查询型号），不发送任何控制类命令。
- **控制功能默认关闭、风险自负**：在 `/control` 页手动开启后，局域网内**任何能打开该页面的设备**（无登录 / 无权限校验）都能暂停 / 停止打印、加热喷头与热床、开关风扇、回零与移动轴、挤出耗材。界面有二次确认与状态保护（打印中禁止调温 / 风扇 / 回零 / 点动、点动前必须回零、挤出需 ≥ 170 ℃），但仍请只在可信网络开启，不要暴露到公网；出门前建议点「关闭控制」。「关闭控制」不改变打印机正在进行的任务与已设定的温度 / 风扇。
- **存储卡浏览只读**：`/files` 以及 `/api/sdcard*` 只调用 FTPS 的登录、列目录与下载（`LIST / CWD / SIZE / RETR`），不会发送上传、删除、重命名等修改指令。访问码与 MQTT 共用，明文保存在本机 `config.json`；与网页其它功能一样没有登录校验，局域网内任何能打开页面的人都能浏览并下载存储卡里的文件（可能包含模型、延时视频等），请只在可信网络使用，不要把 `8080` 映射到公网。
- **扫描局域网**只做只读探测：对本网段尝试 TCP 8883 连接、监听 SSDP 广播、必要时读取设备描述，不会登录打印机、不修改任何配置；只有点「添加所选」才会用你填写的访问码保存并连接。
- **访问码明文保存**在 `config.json` 中（由网页添加 / 编辑时自动写入，旧版备份 `config.json.bak-*.json` 里也含访问码），请不要把该文件或备份分享、提交到公开仓库；本目录已含 `.gitignore`（`data/`、`config.json`）。
- **网页可添加 / 删除打印机**：接口没有登录鉴权，仅面向家庭局域网。任何能打开网页的人都能查看数据、修改或删除打印机配置（但 `/api/printers` 与 `/api/latest` 不会把访问码回显给页面）。不要做端口映射暴露到公网；需要外网访问请用 Tailscale 等组网或反代加认证，并注意旧版备份文件里包含凭据。
- **告警推送会把提示内容发到你配置的 Webhook / 邮箱**（内容仅含打印机名称、温度、状态与时间，不含访问码）；不配置则完全只在本机。`smtp` 的密码 / 授权码同样以明文保存在 `config.json`，注意不要泄露。
- **非官方接口**：依赖拓竹本地 MQTT 协议与字段（`nozzle_temper`、`bed_temper` 等长期稳定字段，型号来自 `get_version` 的 `project_name`），固件升级后行为可能变化，与拓竹官方无关，使用风险自担。
- **服务与权限（Linux / OpenWrt）**：Linux 一键安装以专用系统用户 `bambu-thermo` 运行，systemd 单元启用 `NoNewPrivileges`、`ProtectSystem=strict`、`ProtectHome`、`PrivateTmp`、`RestrictAddressFamilies` 等加固，只有 `/var/lib/bambu-thermo` 可写（`config.json` 0600、目录 0750）。OpenWrt 的 procd 服务按 OpenWrt 惯例以 root 运行，只监听局域网地址，依赖 OpenWrt 防火墙拒绝 WAN 入站——**切勿把 8080 端口转发到公网，也不要关闭 WAN 区入站拒绝**；`/etc/bambu-thermo` 目录权限 0700、`config.json` 0600。两个平台都沿用程序内的只读采集、控制默认关闭策略；服务器 / 路由器上若还有其他本机用户，请注意 `config.json` 内的访问码权限。
- 打印机长时间空转待机会有少量功耗和机械磨损（本程序只用传感器，不运动电机）；若长期不用打印，也可考虑把喷头抬离热床以便更接近环境温度。

---

## 目录结构

```
bambu-thermo/
├── app.py                  # 多打印机采集（MQTT）+ 控制指令 + 存储（SQLite）+ 告警 + 局域网扫描发现 + 网页服务，单文件（--check 诊断，--demo 演示，--db/--port/--config 可多实例）
├── config.json             # 由网页自动维护：printers 列表（名称 / IP / 序列号 / 访问码 / 型号）、采样参数、retention_days 保留期、alerts 告警、thermo 室温模式、control 控制开关
├── requirements.txt        # 仅 paho-mqtt（其余用标准库）
├── start.bat               # Windows 启动脚本（首次自动装依赖，出错会停住显示原因）
├── demo.bat                # Windows 演示模式（两台模拟打印机，不需要真机）
├── start.sh                # Linux / 树莓派 / NAS / OpenWrt 前台启动脚本（检查 Python 3.9+ 与标准库模块，缺 paho-mqtt 2.x 时尝试 pip 安装并给出各发行版安装命令）
├── deploy/
│   ├── linux/
│   │   ├── install.sh                 # systemd 一键安装：程序到 /opt/bambu-thermo、数据到 /var/lib/bambu-thermo、缺依赖时建 .venv 虚拟环境、创建系统用户、写入并启用服务
│   │   ├── uninstall.sh               # 卸载：停服务、删程序；默认保留数据，--purge 连数据与系统用户一起删
│   │   └── bambu-thermo.service.in    # systemd 服务模板（install.sh 替换 Python 路径 / 目录 / 用户后写入 /etc/systemd/system/bambu-thermo.service）
│   └── openwrt/
│       ├── install.sh                 # OpenWrt 一键安装：opkg / apk 装 Python 依赖（缺 paho 包回退 pip）、复制程序、写 init 与 UCI、启动并等待端口就绪
│       ├── uninstall.sh               # 卸载：停服务、删程序；默认保留配置与数据，--purge 全清
│       ├── bambu-thermo.init          # procd 服务脚本（复制为 /etc/init.d/bambu-thermo，开机自启、崩溃自动拉起、日志进 logd）
│       ├── bambu-thermo.uci           # UCI 服务配置模板（/etc/config/bambu-thermo：开关、config / 数据库路径、可选端口与监听地址、额外参数）
│       └── config.seed.json           # OpenWrt 首次安装的种子 config.json（retention_days=14）
├── static/
│   ├── index.html          # 总览页（状态卡 / 曲线+打印标注 / 运行统计 / 任务 / 告警 / 操作日志 / 打印机切换）
│   ├── thermo.html         # 温度计页（大字温度 / 曲线 / 室温模式 + 异常段开关 / 打印机切换）
│   ├── control.html        # 控制页（默认关闭的开启说明 / 左栏：打印控制·温度·风扇 / 右栏：灯光与选项·回零与移动轴（十字键 + 回零 + Z 键 + 打印板 / Y 轴反转开关 + 位置 / 软限位））
│   ├── files.html          # 存储卡页（只读浏览 microSD 卡：面包屑 / 刷新 / 可点击排序表头 / 分页栏 / 下载；手机端排序下拉；加载、空、错误状态；亮暗主题与手机适配）
│   ├── files.js            # 存储卡页脚本（目录切换、名称自然排序 / 大小 / 时间升降序与空值末尾、排序记忆、每页 100 项分页与翻页滚动、下载、错误重试、连接状态；依赖 /api/sdcard、printers.js）
│   ├── control.js          # 控制页脚本（状态渲染、二次确认、按住持续移动 / 键盘 / 手柄、打印板 Y 轴反转、软限位显示与截断、指令下发与回执提示）
│   ├── printers.js         # 多打印机共用模块：顶部切换器 + 添加 / 管理弹窗 + 局域网扫描结果列表 + 品牌名同步
│   ├── theme.css           # 亮色主题样式（全部写在 html[data-theme="light"] 下，暗色不改动；含弹窗、方向键、操作日志、存储卡页、滑块的亮色覆盖）
│   ├── theme.js            # 主题管理（在 <head> 同步加载先写 data-theme 防闪烁；localStorage 记忆；图表取色 BambuTheme.chartColors()；派发 bambu-theme-change）
│   └── echarts.min.js      # 本地化的 ECharts 5.5.1，离线可用
├── docs/                   # 预览截图 + deploy-linux-openwrt.md（Linux / OpenWrt 部署指南：手动安装、UCI 选项、存储规划、升级、卸载、排错）
└── data/                   # 运行时生成（Linux 安装为 /var/lib/bambu-thermo，OpenWrt 为 /etc/bambu-thermo）：temperatures.db（SQLite：readings 采样 / alerts 告警 / operations 操作日志；演示模式为 demo.db）；迁移前备份 temperatures.bak-*.db；retention_days>0 时自动清理过期数据
```
