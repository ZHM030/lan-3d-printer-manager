/*!
 * 拓竹温度计 · 控制台前端
 *  - 控制总开关（默认关闭，在页面确认后开启；开启后所有控制 API 才生效）
 *  - 打印控制：暂停 / 继续 / 停止、速度档位
 *  - 灯光与打印选项：机箱灯、提示音、丢步恢复、缠料 / 空气打印 / 喷嘴异物检测
 *  - 温度：喷嘴 / 热床目标温度（仅空闲可用）
 *  - 风扇：按机型显示可调风扇（仅空闲可用）
 *  - 回零与移动轴：十字方向键（中间回零 G28）、Z 升降、步长、挤出 / 回抽
 *    按住方向键 / 键盘方向键 / PageUp·PageDown / Xbox 手柄摇杆与十字键可连续移动，松开即停
 * 依赖 /api/control、/api/latest、/api/printers/<id>/control；工具栏与弹窗复用 printers.js
 */
(function () {
  'use strict';

  var STATE_ZH = { IDLE: '待机', PREPARE: '准备中', RUNNING: '打印中', PAUSE: '已暂停', FINISH: '已完成', FAILED: '失败', SLICING: '切片中', UNKNOWN: '未知' };
  var STATE_CLASS = { RUNNING: 'running', PREPARE: 'running', SLICING: 'running', IDLE: 'idle', PAUSE: 'pause', FINISH: 'finish', FAILED: 'failed' };
  var IDLE_STATES = ['IDLE', 'FINISH', 'FAILED'];
  var SPEED_ZH = { 1: '静音', 2: '标准', 3: '运动', 4: '狂暴' };
  var FAN_DEFS = {
    part: { label: '模型冷却风扇', cur: 'cooling_fan' },
    aux: { label: '辅助风扇', cur: 'aux_fan' },
    chamber: { label: '腔体风扇', cur: 'chamber_fan' }
  };
  var OPTS = [
    { key: 'sound_enable', name: '提示音', desc: '开机、打印开始与结束时的提示音' },
    { key: 'auto_recovery', name: '丢步自动恢复', desc: '检测到丢步后重新定位并继续打印' },
    { key: 'filament_tangle_detect', name: '缠料检测', desc: '耗材缠绕、阻力过大时自动暂停' },
    { key: 'air_print_detect', name: '空气打印检测', desc: '检测空打、堵料并暂停' },
    { key: 'nozzle_blob_detect', name: '喷嘴异物检测', desc: 'AI 检测喷嘴结块（部分机型支持）' }
  ];
  var EXTRUDE_MIN_TEMP = 170;

  var pid = null;
  var ctl = null;              // GET /api/control
  var snap = null;             // GET /api/latest
  var busy = false;            // 有指令正在下发
  var tempDirty = { nozzle: false, bed: false };
  var fanDirty = {};
  var optPicked = {};          // 本次会话里已成功下发的选项值（固件不回报当前值）
  var fanSig = '';
  var step = 10;
  var Y_INVERT_KEY = 'bambu-thermo.yInvert';
  var yInvert = false;          // 打印板模式：Y 轴反转（只影响本页方向键 / 键盘 / 手柄的 Y 输入方向，记住在本浏览器）
  try { yInvert = localStorage.getItem(Y_INVERT_KEY) === '1'; } catch (e) { yInvert = false; }
  var cfResolve = null;
  var built = false;

  /* 连续点动（按住持续移动，松开停止） */
  var KEY_DIR = {
    ArrowLeft: ['x', -1], ArrowRight: ['x', 1],
    ArrowUp: ['y', 1], ArrowDown: ['y', -1],
    PageUp: ['z', 1], PageDown: ['z', -1]
  };
  var JOG_FEED = { x: 3000, y: 3000, z: 900 };   // mm/min：X/Y 50 mm/s，Z 15 mm/s
  var JOG_MAX_MM = 300;                           // 单次按住累计上限，防止一直撞限位
  var JOG_MAX_MS = 12000;
  var JOG_PAD_DZ = 0.5;                           // 手柄摇杆死区
  var STOP_ZH = { release: '松开', cap: '达到上限', limit: '到达软限位', state: '状态变化', hide: '界面切换', err: '出错', blur: '窗口失焦', hidden: '页面切走' };
  var jog = { active: null, run: false, lastStop: null, resetTimer: null, flash: null, flashTimer: null };
  var heldKeys = {};
  var padInfo = { connected: false, name: '', warned: false };

  function $(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s === null || s === undefined ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function fmt1(v) { return (v === null || v === undefined) ? '—' : Number(v).toFixed(1); }
  function fmt0(v) { return (v === null || v === undefined) ? '—' : String(Math.round(Number(v))); }
  function clampNum(v, lo, hi, fallback) {
    var n = (typeof v === 'number') ? v : parseInt(v, 10);
    if (isNaN(n)) n = fallback;
    if (n === undefined || isNaN(n)) n = lo;
    return Math.max(lo, Math.min(hi, n));
  }
  function setDisabled(el, dis) { if (el) el.disabled = !!dis; }
  function eachBtn(segId, fn) {
    var seg = $(segId);
    if (!seg) return;
    var bs = seg.querySelectorAll('button');
    for (var i = 0; i < bs.length; i++) fn(bs[i]);
  }

  /* ------------------------------ 基础请求 / 提示 ------------------------------ */
  function apiJson(url, o) {
    o = o || {};
    var init = { method: o.method || 'GET', cache: 'no-store', headers: {} };
    if (o.body !== undefined) {
      init.headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(o.body);
    }
    return fetch(url, init).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) {
        if (!r.ok) {
          var e = new Error((d && d.error) || ('请求失败（HTTP ' + r.status + '）'));
          e.status = r.status;
          e.code = d && d.code;
          throw e;
        }
        return d;
      });
    }, function () {
      var e = new Error('连接不到本地服务，请确认电脑上的 app.py 正在运行。');
      e.net = true;
      throw e;
    });
  }

  function setConn(kind, text) {
    $('dot').className = 'dot ' + kind;
    $('statusText').textContent = text;
  }
  function showBanner(title, msg, kind) {
    var el = $('banner');
    if (!msg) { el.hidden = true; return; }
    el.hidden = false;
    el.className = 'banner' + (kind ? ' ' + kind : '');
    $('bannerTitle').textContent = title || '提示';
    $('bannerMsg').textContent = msg;
  }
  function toast(kind, text) {
    var el = $('ctlMsg');
    if (!text) { el.hidden = true; return; }
    el.hidden = false;
    el.className = 'banner ' + (kind || 'info');
    $('ctlMsgTitle').textContent = { ok: '已执行', err: '未执行', info: '提示', warn: '注意' }[kind || 'info'] || '提示';
    $('ctlMsgText').textContent = text;
  }
  function tickClock() {
    var d = new Date();
    function p2(n) { return n < 10 ? '0' + n : '' + n; }
    $('clock').textContent = p2(d.getHours()) + ':' + p2(d.getMinutes()) + ':' + p2(d.getSeconds());
  }

  /* ------------------------------ 确认弹窗 ------------------------------ */
  function confirmBox(o) {
    if (jog.active) stopJog('hide', true);
    return new Promise(function (resolve) {
      cfResolve = resolve;
      $('cfTitle').textContent = o.title || '确认操作';
      $('cfMsg').textContent = o.message || '';
      var ok = $('cfOk');
      ok.textContent = o.okText || '确认';
      ok.className = 'cf-btn ' + (o.danger ? 'danger' : 'primary');
      $('cfMask').hidden = false;
      setTimeout(function () { try { ok.focus(); } catch (e) { /* 忽略 */ } }, 30);
    });
  }
  function closeConfirm(ok) {
    $('cfMask').hidden = true;
    var r = cfResolve;
    cfResolve = null;
    if (r) r(!!ok);
  }

  /* ------------------------------ 静态结构 ------------------------------ */
  function buildStatic() {
    if (built) return;
    built = true;
    $('optList').innerHTML = OPTS.map(function (o) {
      return '<div class="opt" data-key="' + o.key + '">' +
          '<div class="o-main"><span class="o-name">' + esc(o.name) + '</span><span class="o-desc">' + esc(o.desc) + '</span></div>' +
          '<div class="seg sm" role="group" aria-label="' + esc(o.name) + '">' +
            '<button type="button" data-oval="1">开</button><button type="button" data-oval="0">关</button>' +
          '</div>' +
          '<span class="o-state">未回报</span>' +
        '</div>';
    }).join('');
    $('fanRows').innerHTML = '';
    fanSig = '';
  }

  /* ------------------------------ 加载 / 轮询 ------------------------------ */
  function isFresh(d) {
    if (!d || d.status !== 'connected') return false;
    var poll = Number(d.poll_interval) || 15;
    var age = d.last_report_at ? Math.max(0, d.server_time - d.last_report_at) : null;
    return age !== null && age <= poll * 3 + 25;
  }
  function stateLabel(L) {
    if (!L.gcode_state) return '--';
    var s = STATE_ZH[L.gcode_state] || L.gcode_state;
    if ((L.gcode_state === 'RUNNING' || L.gcode_state === 'PAUSE') && L.mc_percent !== null && L.mc_percent !== undefined) {
      s += ' ' + L.mc_percent + '%';
    }
    return s;
  }

  function fetchState() {
    if (!pid) return Promise.resolve();
    var at = pid;
    return Promise.all([
      apiJson('/api/control?printer=' + encodeURIComponent(at)),
      apiJson('/api/latest?printer=' + encodeURIComponent(at))
    ]).then(function (arr) {
      if (at !== pid) return;
      var c = arr[0], d = arr[1];
      if (d && (d.no_printers || (d.printer_id && d.printer_id !== at))) { BambuPrinters.reload(); return; }
      ctl = c;
      snap = d;
      BambuPrinters.sync(d);
      renderAll();
    }).catch(function (err) {
      if (err && (err.code === 'printer_not_found' || err.status === 404)) { BambuPrinters.reload(); return; }
      if (err && err.net) { setConn('bad', '本地服务未运行'); showBanner('本地服务未运行', err.message); }
    });
  }

  function onPrinterChange(cur, meta) {
    if (jog.active) stopJog('hide', true);
    heldKeys = {};
    jog.lastStop = null;
    jog.flash = null;
    if (jog.flashTimer) { clearTimeout(jog.flashTimer); jog.flashTimer = null; }
    if (jog.resetTimer) { clearTimeout(jog.resetTimer); jog.resetTimer = null; }
    pid = cur ? cur.id : null;
    ctl = null;
    snap = null;
    busy = false;
    tempDirty = { nozzle: false, bed: false };
    fanDirty = {};
    optPicked = {};
    fanSig = '';
    $('controlView').hidden = !pid;
    $('ctlGate').hidden = true;
    $('ctlBody').hidden = true;
    $('onboard').hidden = !!pid;
    $('ctlMsg').hidden = true;
    if (!pid) {
      $('dot').className = 'dot';
      $('statusText').textContent = '未添加打印机';
      if (meta && meta.error) {
        $('onboard').hidden = true;
        showBanner('本地服务未运行', '连接不到本地服务，请确认电脑上的 app.py 正在运行。');
      } else {
        showBanner(null);
      }
      return;
    }
    renderAll();
    fetchState();
  }

  /* ------------------------------ 渲染：顶栏状态 ------------------------------ */
  function renderConn(d) {
    var L = d.latest || {};
    var poll = Number(d.poll_interval) || 15;
    var age = d.last_report_at ? Math.max(0, d.server_time - d.last_report_at) : null;
    var st = stateLabel(L);
    if (d.status === 'connected') {
      if (age !== null && age <= poll * 3 + 25) {
        setConn('ok', '实时连接 · ' + st);
        showBanner(null);
      } else {
        setConn('warn', '已连接 · 等待数据');
        if (age === null) {
          if (d.server_time - (d.started_at || 0) > poll + 15) {
            showBanner('已连上，但没收到数据', '打印机接受了连接，却没有回应状态请求（pushall）。可运行 python app.py --check 诊断，或确认打印机开启了「仅局域网模式」。', 'warn');
          } else {
            showBanner(null);
          }
        } else {
          showBanner('数据已停止更新', '打印机仍保持连接，但已 ' + age + ' 秒没有新的状态上报。', 'warn');
        }
      }
    } else if (d.status === 'connecting' || d.status === 'reconnecting' || d.status === 'starting') {
      setConn('warn', d.status === 'reconnecting' ? '重连中…' : '连接打印机中…');
      showBanner(null);
    } else {
      var label = { auth_failed: '访问码被拒绝', refused: '打印机未连上', error: '连接异常' }[d.status] || '未连接';
      setConn('bad', label);
      showBanner(label, d.error || '无法连接打印机，请检查 IP、访问码（点上方「管理」修改）与打印机网络状态。');
    }
  }

  /* ------------------------------ 渲染：门禁（未开启 / 演示） ------------------------------ */
  function renderGate() {
    var gate = $('ctlGate'), body = $('ctlBody');
    if (!ctl) { gate.hidden = true; body.hidden = true; return; }
    var demo = !!ctl.demo;
    if (!demo && ctl.enabled) { gate.hidden = true; body.hidden = false; return; }
    gate.hidden = false;
    body.hidden = true;
    var enableBtn = $('gateEnable'), hint = $('gateHint'), warn = $('gateWarn');
    if (demo) {
      $('gateTitle').textContent = '演示模式不支持控制';
      $('gateText').textContent = '演示模式（--demo / demo.bat）只回放模拟数据、不连接真实打印机，因此无法下发控制指令。正式运行（Windows 双击 start.bat；Linux 运行 start.sh 或已安装的系统服务）并连上真实打印机后，可以在这里开启控制：暂停 / 继续 / 停止打印、速度档位与机箱灯、打印选项、喷嘴与热床温度、风扇、回零与移动轴。';
      enableBtn.hidden = true;
      hint.hidden = true;
      warn.hidden = true;
      return;
    }
    enableBtn.hidden = false;
    hint.hidden = false;
    warn.hidden = false;
    $('gateTitle').textContent = '控制功能未开启';
    $('gateText').textContent = '本工具默认只读：只向打印机发送状态查询（pushall / get_version），不发送任何控制指令。开启控制后，可以在本页对当前打印机：暂停 / 继续 / 停止打印、切换速度档位、开关机箱灯、设置打印选项、设定喷嘴与热床温度、调节风扇、回零与点动各轴。控制指令需要打印机处于「仅局域网模式」，且这台电脑与打印机在同一局域网。';
    warn.textContent = '开启后，局域网内任何能打开本页面的设备（手机 / 电脑）都可以操作打印机——本工具没有登录与权限校验。请只在可信的家庭 / 办公网络里开启；不用时可以随时点「关闭控制」，打印机保持当前状态不变。';
  }

  /* ------------------------------ 渲染：控制台主体 ------------------------------ */
  function setBadge(el, ok, live, okText, offText, warnText) {
    if (!live) { el.textContent = '未连接'; el.className = 'c-badge off'; return; }
    if (ok) { el.textContent = okText || '空闲可用'; el.className = 'c-badge ok'; return; }
    if (warnText) { el.textContent = warnText; el.className = 'c-badge off'; return; }
    el.textContent = offText || '仅空闲可用';
    el.className = 'c-badge off';
  }

  /* 滑块进度（亮色主题下自绘轨道用 --sl-p 表示已填充比例；暗色仍用原生 accent-color） */
  function syncSlider(rg) {
    if (!rg || rg.type !== 'range') return;
    var min = Number(rg.min), max = Number(rg.max);
    if (!isFinite(min)) min = 0;
    if (!isFinite(max) || max <= min) max = min + 100;
    var v = Number(rg.value);
    if (!isFinite(v)) v = min;
    var p = Math.max(0, Math.min(100, (v - min) / (max - min) * 100));
    rg.style.setProperty('--sl-p', p.toFixed(2) + '%');
  }

  function syncSliders(root) {
    var list = (root || document).querySelectorAll('.sl input[type=range]');
    for (var i = 0; i < list.length; i++) syncSlider(list[i]);
  }

  function setPair(rngId, numId, v) {
    var rg = $(rngId), nm = $(numId);
    if (rg) { rg.value = v; syncSlider(rg); }
    if (nm) nm.value = v;
  }

  function renderFanRows(fans, L, idle) {
    var sig = fans.join(',');
    var box = $('fanRows');
    if (sig !== fanSig) {
      fanSig = sig;
      box.innerHTML = fans.map(function (k) {
        var d = FAN_DEFS[k];
        return '<div class="sl" data-fan="' + k + '">' +
            '<span class="s-name">' + esc(d.label) + '</span>' +
            '<input type="range" min="0" max="100" step="1" aria-label="' + esc(d.label) + '">' +
            '<input type="number" min="0" max="100" step="1" inputmode="numeric" aria-label="' + esc(d.label) + '数值">' +
            '<span class="s-unit">%</span><span class="s-cur">当前 —</span>' +
          '</div>';
      }).join('');
      fans.forEach(function (k) {
        var row = box.querySelector('.sl[data-fan="' + k + '"]');
        var rg = row.querySelector('input[type=range]');
        var nm = row.querySelector('input[type=number]');
        rg.addEventListener('input', function () { fanDirty[k] = true; nm.value = rg.value; });
        nm.addEventListener('input', function () {
          fanDirty[k] = true;
          var v = parseInt(nm.value, 10);
          if (!isNaN(v)) rg.value = Math.max(0, Math.min(100, v));
        });
      });
    }
    fans.forEach(function (k) {
      var row = box.querySelector('.sl[data-fan="' + k + '"]');
      if (!row) return;
      var cur = L[FAN_DEFS[k].cur];
      var curNum = (cur === null || cur === undefined) ? null : Math.round(Number(cur));
      row.querySelector('.s-cur').textContent = curNum === null ? '当前 —' : ('当前 ' + curNum + '%');
      if (!fanDirty[k]) {
        var v = clampNum(curNum === null ? 0 : curNum, 0, 100, 0);
        row.querySelector('input[type=range]').value = v;
        row.querySelector('input[type=number]').value = v;
      }
      var dis = !idle || hardBusy();
      row.querySelector('input[type=range]').disabled = dis;
      row.querySelector('input[type=number]').disabled = dis;
      syncSlider(row.querySelector('input[type=range]'));
    });
  }

  function renderBody() {
    var d = snap || {};
    var L = d.latest || {};
    var st = L.gcode_state || null;
    var zh = st ? (STATE_ZH[st] || st) : '状态未知';
    var pct = (L.mc_percent === null || L.mc_percent === undefined) ? null : Math.round(Number(L.mc_percent));
    var live = isFresh(d);
    var hard = hardBusy();
    var idle = live && st !== null && IDLE_STATES.indexOf(st) >= 0;
    var running = live && st === 'RUNNING';
    var paused = live && st === 'PAUSE';
    var canPause = running, canResume = paused, canStop = running || paused;
    var nzTemp = (L.nozzle === null || L.nozzle === undefined) ? null : Number(L.nozzle);
    if (!idle) { tempDirty = { nozzle: false, bed: false }; fanDirty = {}; }

    /* 状态条 */
    var pill = $('stPill');
    pill.textContent = zh + ((running || paused) && pct !== null ? ' ' + pct + '%' : '');
    pill.className = 'pill' + (STATE_CLASS[st] ? ' ' + STATE_CLASS[st] : '');
    var task = $('stTask');
    if (running || paused) {
      task.innerHTML = L.subtask_name ? ('任务：<b>' + esc(L.subtask_name) + '</b>') : '打印任务进行中';
    } else if (st === 'FINISH' && L.subtask_name) {
      task.innerHTML = '已完成：<b>' + esc(L.subtask_name) + '</b>';
    } else if (st === 'FAILED') {
      task.innerHTML = '上次打印失败' + (L.subtask_name ? '：<b>' + esc(L.subtask_name) + '</b>' : '');
    } else if (st === 'IDLE') {
      task.textContent = '空闲中，没有打印任务';
    } else if (st === 'PREPARE') {
      task.textContent = '准备中（预热 / 校准等）…';
    } else if (!live) {
      task.textContent = '打印机未连接';
    } else {
      task.textContent = '状态：' + zh;
    }

    /* 打印控制 */
    setDisabled($('btnPause'), !canPause || hard);
    setDisabled($('btnResume'), !canResume || hard);
    setDisabled($('btnStop'), !canStop || hard);
    eachBtn('speedSeg', function (b) {
      var lv = Number(b.getAttribute('data-level'));
      var cur = (L.spd_lvl === null || L.spd_lvl === undefined) ? null : Number(L.spd_lvl);
      b.classList.toggle('active', cur !== null && cur === lv);
      b.disabled = !live || hard;
    });
    var ph = $('printHint');
    if (!live) ph.textContent = '打印机未连接：恢复连接后才能下发指令。';
    else if (running) ph.textContent = '打印中' + (pct !== null ? '（' + pct + '%）' : '') + '：可暂停或停止；温度、风扇与运动控制在打印结束后才可用。';
    else if (paused) ph.textContent = '已暂停：可继续或停止打印。';
    else if (idle) ph.textContent = '空闲中：所有控制项可用。';
    else ph.textContent = '当前状态「' + zh + '」：打印控制与运动类暂不可用。';
    ph.classList.toggle('warn', live && !idle && !running && !paused);

    /* 灯光 */
    var lights = (L.lights && L.lights.length) ? L.lights : [];
    var mode = lights.length ? String(lights[0].mode || '') : '';
    var lightOn = mode === 'on' || mode === 'flashing';
    eachBtn('lightSeg', function (b) {
      var want = b.getAttribute('data-on') === '1';
      b.classList.toggle('active', mode ? (want === lightOn) : false);
      b.disabled = !live || hard;
    });
    var ls = $('lightState');
    ls.textContent = mode ? (mode === 'off' ? '当前：关' : '当前：' + mode) : '未回报';
    ls.classList.toggle('on', lightOn);

    /* 打印选项 */
    OPTS.forEach(function (o) {
      var row = $('optList').querySelector('.opt[data-key="' + o.key + '"]');
      if (!row) return;
      var picked = optPicked[o.key];
      var bs = row.querySelectorAll('button[data-oval]');
      for (var i = 0; i < bs.length; i++) {
        var v = bs[i].getAttribute('data-oval') === '1';
        bs[i].classList.toggle('active', picked !== undefined && v === picked);
        bs[i].disabled = !live || hard;
      }
      var stEl = row.querySelector('.o-state');
      stEl.textContent = picked === undefined ? '未回报' : ('已设为 ' + (picked ? '开' : '关'));
      stEl.classList.toggle('on', picked === true);
    });

    /* 温度 */
    var limits = (ctl && ctl.limits) || {};
    var maxNz = Math.round(Number(limits.max_nozzle) || 300);
    var maxBed = Math.round(Number(limits.max_bed) || 100);
    $('rngNozzle').max = maxNz;
    $('inNozzle').max = maxNz;
    $('rngBed').max = maxBed;
    $('inBed').max = maxBed;
    var tNz = (L.nozzle_target === null || L.nozzle_target === undefined) ? 0 : Math.round(Number(L.nozzle_target));
    var tBed = (L.bed_target === null || L.bed_target === undefined) ? 0 : Math.round(Number(L.bed_target));
    if (tempDirty.nozzle && String(tNz) === String($('inNozzle').value).trim()) tempDirty.nozzle = false;
    if (tempDirty.bed && String(tBed) === String($('inBed').value).trim()) tempDirty.bed = false;
    if (!tempDirty.nozzle) setPair('rngNozzle', 'inNozzle', clampNum(tNz, 0, maxNz, 0));
    if (!tempDirty.bed) setPair('rngBed', 'inBed', clampNum(tBed, 0, maxBed, 0));
    $('tempCur').textContent = '当前：喷嘴 ' + fmt1(L.nozzle) + ' ℃（目标 ' + fmt0(L.nozzle_target) + ' ℃） · 热床 ' + fmt1(L.bed) + ' ℃（目标 ' + fmt0(L.bed_target) + ' ℃）';
    var tempDis = !idle || hard;
    ['rngNozzle', 'inNozzle', 'rngBed', 'inBed', 'btnTempApply', 'btnHeatOff'].forEach(function (id) { setDisabled($(id), tempDis); });
    setBadge($('tempBadge'), idle, live, '空闲可用', null);
    var th = $('tempHint');
    if (!live) th.textContent = '打印机未连接。';
    else if (!idle) th.textContent = '仅空闲时可用：打印期间不能手动设定温度，避免干扰当前任务。';
    else th.textContent = '空闲时可用；0 ℃ 表示关闭对应加热。范围 0–' + maxNz + ' ℃ / 0–' + maxBed + ' ℃。已升温的部件会自然冷却。';

    /* 风扇 */
    var fans = (ctl && ctl.fans) || [];
    if (fans.length) {
      renderFanRows(fans, L, idle);
      $('fanBadge').hidden = false;
      setBadge($('fanBadge'), idle, live, '空闲可用', null);
      setDisabled($('btnFanApply'), !idle || hard);
      setDisabled($('btnFanRestore'), !idle || hard);
      var fh = $('fanHint');
      if (!live) fh.textContent = '打印机未连接。';
      else if (!idle) fh.textContent = '仅空闲时可用：打印期间不能手动调节风扇。';
      else fh.textContent = '按该机型可调的风扇显示；拖动滑块后点「应用风扇」下发（0% = 关闭）；点「还原」把所有可调风扇恢复为默认（0%）。';
    } else {
      setDisabled($('btnFanApply'), true);
      setDisabled($('btnFanRestore'), true);
    }

    /* 回零与移动轴（十字方向键 + 按住连续移动） */
    var homedOK = !!(ctl.homed && (ctl.pos || !ctl.axis_box));
    var liveIdleHomed = live && idle && homedOK;
    var canMove = liveIdleHomed && !hardBusy();
    setDisabled($('btnHome'), !idle || hard);
    var hs = $('homeState');
    hs.textContent = ctl.homed ? (ctl.pos || !ctl.axis_box ? '已回零' : '位置未知') : '尚未回零';
    hs.className = 'mv-state' + (homedOK ? ' on' : '');
    /* 徽标：已回零 / 需先回零 / 仅空闲可用 / 未连接 */
    if (!live) { $('moveBadge').textContent = '未连接'; $('moveBadge').className = 'c-badge off'; }
    else if (!idle) { $('moveBadge').textContent = '仅空闲可用'; $('moveBadge').className = 'c-badge off'; }
    else if (homedOK) { $('moveBadge').textContent = '已回零'; $('moveBadge').className = 'c-badge ok'; }
    else { $('moveBadge').textContent = ctl.homed ? '需重新回零' : '需先回零'; $('moveBadge').className = 'c-badge off'; }
    /* 方向键不跟随 busy 禁用：按住期间按钮若被 disabled 会丢失松开事件；是否可移动由 jogBaseOK 在按下 / 每步前校验 */
    var jogBtns = document.querySelectorAll('#cardMove button[data-jog]');
    for (var j = 0; j < jogBtns.length; j++) {
      jogBtns[j].disabled = !liveIdleHomed;
      // 软限位：该方向剩余行程为 0 时按钮显示为虚线（仍可按下以在状态行看到原因）
      var jAxis = jogBtns[j].getAttribute('data-jog');
      var jDir = mapDir(jAxis, Number(jogBtns[j].getAttribute('data-dir')) || 1);   // 打印板模式下 Y 反向
      var jRem = liveIdleHomed ? travelLeft(jAxis, jDir) : null;
      jogBtns[j].classList.toggle('at-limit', jRem !== null && jRem <= 0.02);
    }
    /* 位置估算 + 软限位范围 */
    renderAxisPos();
    renderYInvert();
    var hot = nzTemp !== null && nzTemp >= EXTRUDE_MIN_TEMP;
    var canE = canMove && hot;
    setDisabled($('btnExtrude'), !canE);
    setDisabled($('btnRetract'), !canE);
    $('extrudeCur').textContent = nzTemp === null ? '喷头温度未知' : ('喷头 ' + nzTemp.toFixed(1) + ' ℃' + (hot ? '' : '（低于 ' + EXTRUDE_MIN_TEMP + ' ℃ 已禁用）'));
    eachBtn('stepSeg', function (b) {
      b.classList.toggle('active', Number(b.getAttribute('data-step')) === step);
      b.disabled = jog.run;
    });
    var mh = $('moveHint');
    if (!live) mh.textContent = '打印机未连接。';
    else if (!idle) mh.textContent = '仅空闲时可用：回零与移动轴在打印期间禁用。';
    else if (!ctl.homed) mh.textContent = '先点十字键中间的「回零」（G28）确认运动轴已归零；回零后喷头会停在热床中央上方，之后才能用方向键移动。回零前请确认打印平台上没有模型或杂物。';
    else if (!homedOK) mh.textContent = '位置未知（可能刚打印过或在别处移动过）：请重新点「回零」（G28）后再移动。';
    else mh.textContent = (yInvert ? '打印板模式（Y 轴反转）已开启：▲ / ↑ 发送 Y−、▼ / ↓ 发送 Y+；' : '')
      + '每步 ' + step + ' mm（Z 下降单步最多 5 mm）；按住持续移动、松开即停，也可用键盘或手柄。软限位到边会自动停下并截断，不会顶到机械限位；位置按回零后的移动量估算，若在打印机屏幕 / Bambu Studio 里移动过请重新回零。挤出要求喷头 ≥ ' + EXTRUDE_MIN_TEMP + ' ℃。';
    updateJogLive();
  }

  function renderAll() {
    if (!pid) return;
    if (snap) renderConn(snap);
    if (!ctl) { if (jog.active) stopJog('hide', true); $('ctlGate').hidden = true; $('ctlBody').hidden = true; return; }
    if (ctl.enabled && !ctl.demo) { $('ctlGate').hidden = true; $('ctlBody').hidden = false; renderBody(); return; }
    if (jog.active) stopJog('hide', true);
    $('ctlBody').hidden = true;
    renderGate();
  }

  /* ------------------------------ 下发指令 ------------------------------ */
  function act(body, cf, okText, after) {
    if (busy || jog.run || !pid || !ctl || !ctl.enabled) return Promise.resolve(false);
    var first = cf ? confirmBox(cf) : Promise.resolve(true);
    return first.then(function (yes) {
      if (!yes) return false;
      busy = true;
      renderAll();
      var at = pid;
      return apiJson('/api/printers/' + encodeURIComponent(at) + '/control', { method: 'POST', body: body })
        .then(function () {
          busy = false;
          if (after) { try { after(); } catch (e) { /* 忽略 */ } }
          toast('ok', okText + '（打印机已确认）');
          return fetchState().then(function () { return true; });
        })
        .catch(function (err) {
          busy = false;
          toast('err', (err && err.message) || '操作失败');
          if (err && err.code === 'printer_not_found') { BambuPrinters.reload(); return false; }
          renderAll();
          return false;
        });
    });
  }

  function applyTemp() {
    if (!ctl || busy) return;
    var limits = ctl.limits || {};
    var maxNz = Math.round(Number(limits.max_nozzle) || 300);
    var maxBed = Math.round(Number(limits.max_bed) || 100);
    var nz = clampNum($('inNozzle').value, 0, maxNz, 0);
    var bd = clampNum($('inBed').value, 0, maxBed, 0);
    var lines = ['将向打印机下发：', '· 喷嘴目标 ' + nz + ' ℃' + (nz === 0 ? '（关闭加热）' : ''), '· 热床目标 ' + bd + ' ℃' + (bd === 0 ? '（关闭加热）' : '')];
    if (nz > 200 || bd > 70) lines.push('', '注意：属于高温设定，请确认喷头与热床周围没有易燃物，并保持有人看管。');
    setPair('rngNozzle', 'inNozzle', nz);
    setPair('rngBed', 'inBed', bd);
    act({ action: 'temp', nozzle: nz, bed: bd },
        { title: '设定温度', message: lines.join('\n'), okText: '下发温度' },
        '温度指令已下发：喷嘴 ' + nz + ' ℃ / 热床 ' + bd + ' ℃');
  }

  function heatOff() {
    if (!ctl || busy) return;
    setPair('rngNozzle', 'inNozzle', 0);
    setPair('rngBed', 'inBed', 0);
    act({ action: 'temp', nozzle: 0, bed: 0 },
        { title: '停止加热', message: '将把喷嘴与热床的目标温度都设为 0 ℃（关闭加热）。\n已升温的部件会自然冷却，不会立即降温。', okText: '停止加热' },
        '已关闭喷嘴与热床加热');
  }

  function applyFan() {
    if (!ctl || busy) return;
    var fans = ctl.fans || [];
    if (!fans.length) return;
    var body = { action: 'fan' };
    var lines = ['将向打印机下发：'];
    var desc = [];
    for (var i = 0; i < fans.length; i++) {
      var k = fans[i];
      var row = $('fanRows').querySelector('.sl[data-fan="' + k + '"]');
      if (!row) continue;
      var v = clampNum(row.querySelector('input[type=number]').value, 0, 100, 0);
      row.querySelector('input[type=number]').value = v;
      row.querySelector('input[type=range]').value = v;
      syncSlider(row.querySelector('input[type=range]'));
      body[k] = v;
      lines.push('· ' + FAN_DEFS[k].label + ' ' + v + '%');
      desc.push(FAN_DEFS[k].label + ' ' + v + '%');
    }
    act(body, { title: '设定风扇转速', message: lines.join('\n'), okText: '下发风扇' },
        '风扇指令已下发：' + desc.join('、'));
  }

  function restoreFan() {
    if (!ctl || busy) return;
    var fans = ctl.fans || [];
    if (!fans.length) return;
    var body = { action: 'fan' };
    var lines = ['将把所有可调风扇恢复为空闲默认状态（0%，停止转动）：'];
    var desc = [];
    for (var i = 0; i < fans.length; i++) {
      var k = fans[i];
      body[k] = 0;
      lines.push('· ' + FAN_DEFS[k].label + ' 0%');
      desc.push(FAN_DEFS[k].label + ' 0%');
    }
    lines.push('', '打印任务开始后，风扇会由打印机固件按切片设置自动控制。');
    act(body, { title: '还原风扇', message: lines.join('\n'), okText: '还原风扇' },
        '风扇已还原为默认：' + desc.join('、'),
        function () { fanDirty = {}; });     // 清除未应用的滑块改动，让界面跟随打印机回报
  }

  /* ------------------------------ 连续点动（按住移动 / 键盘 / 手柄） ------------------------------ */
  function hardBusy() { return busy || jog.run; }

  function isEditable(el) {
    if (!el || !el.tagName) return false;
    var t = el.tagName.toUpperCase();
    if (t === 'INPUT' || t === 'TEXTAREA' || t === 'SELECT') return true;
    return !!el.isContentEditable;
  }

  function jogBaseOK() {
    if (!pid || !ctl || !ctl.enabled || ctl.demo) return false;
    if (busy || !snap) return false;
    if ($('ctlBody').hidden) return false;
    var cf = $('cfMask'), pm = $('pmMask');
    if (cf && !cf.hidden) return false;
    if (pm && !pm.hidden) return false;
    var st = (snap.latest || {}).gcode_state || null;
    if (!isFresh(snap) || st === null || IDLE_STATES.indexOf(st) < 0) return false;
    if (!ctl.homed) return false;
    if (!ctl.pos) return false;          // 位置估算缺失（例如打印过 / 别处移动过）：必须重新回零
    return true;
  }

  function jogBlockReason() {
    if (!ctl || !ctl.enabled) return '控制功能未开启';
    if (ctl.demo) return '演示模式不支持控制';
    if ($('ctlBody').hidden) return '';
    if (busy) return '正在执行其他指令，请稍候再移动';
    if (!snap) return '正在读取打印机状态，请稍候';
    if (!isFresh(snap)) return '打印机未连接，无法移动';
    var st = (snap.latest || {}).gcode_state || null;
    if (st === null || IDLE_STATES.indexOf(st) < 0) return '当前「' + (STATE_ZH[st] || st || '未知') + '」：仅空闲时才能移动';
    if (!ctl.homed) return '请先点中间「回零」（G28）后再移动';
    if (!ctl.pos) return '位置未知，请重新点「回零」（G28）后再移动';
    return '';
  }

  /* 软限位：位置按“回零停靠点 + 每次成功移动”估算（后端同样校验并截断） */
  function posBox() {
    if (!ctl || !ctl.axis_box || !ctl.pos) return null;
    var b = ctl.axis_box, p = ctl.pos;
    if (!b.x || !b.y || !b.z || b.x.length < 2 || b.y.length < 2 || b.z.length < 2) return null;
    if (!isFinite(Number(p.x)) || !isFinite(Number(p.y)) || !isFinite(Number(p.z))) return null;
    return { box: b, pos: p };
  }

  function travelLeft(axis, dir) {
    var ab = posBox();
    if (!ab) return null;
    var lim = ab.box[axis], cur = Number(ab.pos[axis]);
    if (!lim) return null;
    return dir > 0 ? (Number(lim[1]) - cur) : (cur - Number(lim[0]));
  }

  function renderAxisPos() {
    var ap = $('axisPos');
    if (!ap || !ctl) return;
    var ab = posBox(), bx = ctl.axis_box;
    var boxTxt = bx ? ('软限位 X ' + bx.x[0] + '–' + bx.x[1] + ' · Y ' + bx.y[0] + '–' + bx.y[1] + ' · Z ' + bx.z[0] + '–' + bx.z[1] + ' mm（Z 为喷嘴距热床高度）') : '';
    if (ab) ap.textContent = '位置（估算）：X ' + fmt1(ab.pos.x) + ' · Y ' + fmt1(ab.pos.y) + ' · Z ' + fmt1(ab.pos.z) + ' mm　·　' + boxTxt;
    else if (bx) ap.textContent = '位置（估算）：尚未回零（回零后停在热床中央上方）　·　' + boxTxt;
    else ap.textContent = '位置（估算）：—';
  }

  function limitMsg(axis, dir) {
    var A = String(axis || '').toUpperCase();
    var ab = posBox();
    var end = axis === 'x' ? (dir > 0 ? '右端' : '左端') : axis === 'y' ? (dir > 0 ? '后端' : '前端') : (dir > 0 ? '上端' : '下端');
    var mv = axis === 'x' ? (dir > 0 ? '向右' : '向左') : axis === 'y' ? (dir > 0 ? '向后' : '向前') : (dir > 0 ? '上升' : '下降');
    var where = '';
    if (ab) where = axis === 'z' ? '（喷嘴距热床 ' + fmt1(ab.pos.z) + ' mm）' : '（' + A + ' ' + fmt1(ab.pos[axis]) + ' mm）';
    return A + ' 轴已到' + end + '软限位' + where + '，不能再' + mv + '；请反方向移动或重新回零';
  }

  function jogAxisLabel(axis, dir) {
    var A = String(axis || '').toUpperCase();
    return A + (dir > 0 ? '+' : '−');
  }

  /* 打印板模式（Y 轴反转）：把“屏幕上按的方向”换算成实际下发的机床方向。
     只反转 Y；X / Z 与挤出不受影响。所有输入源（十字键 / 键盘 / 手柄）在下发前都经过这里，
     jog.active.dir 与软限位检查统一使用换算后的实际方向。 */
  function mapDir(axis, dir) {
    return (axis === 'y' && yInvert) ? -dir : dir;
  }

  /* 刷新开关外观、Y 方向键上的方向标签与说明文字（按钮始终显示“实际会走的方向”） */
  function renderYInvert() {
    var sw = $('btnYInvert'), tx = $('yInvertText'), nt = $('yInvertNote');
    if (sw) {
      sw.classList.toggle('on', yInvert);
      sw.setAttribute('aria-checked', yInvert ? 'true' : 'false');
    }
    if (tx) tx.textContent = yInvert ? '开' : '关';
    if (nt) nt.textContent = yInvert ? '已反转：▲ / ↑ 为 Y−（热床向后）' : '未反转：▲ / ↑ 为 Y+（热床向前）';
    var yBtns = document.querySelectorAll('#dpad button[data-jog="y"]');
    for (var i = 0; i < yBtns.length; i++) {
      var b = yBtns[i];
      var raw = Number(b.getAttribute('data-dir')) || 1;
      var eff = mapDir('y', raw);
      var lbl = jogAxisLabel('y', eff);
      var sm = b.querySelector('small');
      if (sm) sm.textContent = lbl;
      var k = raw > 0 ? '↑' : '↓';
      b.title = lbl + '（键盘 ' + k + '）' + (yInvert ? ' · 打印板模式（Y 轴已反转）' : '');
      b.setAttribute('aria-label', '喷头 Y 轴' + (eff > 0 ? '正向（喷头向后 / 热床向前）' : '负向（喷头向前 / 热床向后）'));
    }
  }

  function padShortName(id) {
    var s = String(id || '');
    if (/xbox|xinput/i.test(s)) return 'Xbox 手柄';
    if (/dualsense|dualshock|playstation|ps[345]/i.test(s)) return 'PS 手柄';
    if (/switch|joy-?con|pro controller/i.test(s)) return 'Switch 手柄';
    return '手柄';
  }

  function updateJogLive() {
    var box = $('jogLive'), txt = $('jogLiveText'), pill = $('padState');
    if (!box || !txt) return;
    var cls = 'jog-live', s = '';
    var a = jog.active;
    if (jog.flash) {
      cls += ' err';
      s = jog.flash;
    } else if (a) {
      cls += ' live';
      s = '正在移动 ' + jogAxisLabel(a.axis, a.dir) + ' · 每步 ' + Math.abs(a.dist) + ' mm · 已 ' + a.steps + ' 步（约 ' + Math.round(a.moved) + ' mm）· 松开即停';
    } else if (jog.lastStop) {
      var l = jog.lastStop;
      cls += l.reason === 'cap' ? ' warn' : (l.reason === 'err' ? ' err' : (l.reason === 'release' ? ' ok' : ''));
      var head = l.reason === 'cap' ? '已到单次上限自动停止'
        : l.reason === 'limit' ? '已到软限位自动停止'
        : l.reason === 'err' ? '移动中断' : (l.reason === 'release' ? '已停止' : '已停止（' + (STOP_ZH[l.reason] || l.reason) + '）');
      s = head + '：' + jogAxisLabel(l.axis, l.dir) + ' 共 ' + l.steps + ' 步（约 ' + Math.round(l.moved) + ' mm）';
    } else {
      var why = jogBlockReason();
      if (why) { cls += ' warn'; s = '当前不可移动：' + why; }
      else s = '按住方向键持续移动，松开即停';
    }
    box.className = cls;
    txt.textContent = s;
    if (pill) {
      pill.textContent = padInfo.connected ? padShortName(padInfo.name) + '已连接' : '手柄未连接';
      pill.title = padInfo.connected ? padInfo.name : '连接 Xbox 手柄后按任意键即可识别：左摇杆前后左右、右摇杆上下、十字键前后左右';
      pill.className = 'pad-pill' + (padInfo.connected ? ' on' : '');
    }
    renderAxisPos();   // 按住移动时位置逐拍刷新
  }

  function flashMsg(msg) {
    if (!msg) return;
    jog.flash = msg;
    if (jog.flashTimer) clearTimeout(jog.flashTimer);
    jog.flashTimer = setTimeout(function () { jog.flashTimer = null; jog.flash = null; updateJogLive(); }, 2400);
    updateJogLive();
  }

  function flashJogWhy() { flashMsg(jogBlockReason()); }

  function clearDown() {
    var bs = document.querySelectorAll('#cardMove button[data-jog].is-down');
    for (var i = 0; i < bs.length; i++) bs[i].classList.remove('is-down');
  }

  function findJogBtn(axis, dir) {
    return document.querySelector('#cardMove button[data-jog="' + axis + '"][data-dir="' + dir + '"]');
  }

  function startJog(axis, dir, src, key) {
    if (!jogBaseOK()) { flashJogWhy(); return false; }
    var rem = travelLeft(axis, dir);
    if (rem !== null && rem <= 0.02) { flashMsg(limitMsg(axis, dir)); return false; }
    var cur = jog.active;
    if (cur) {
      if (cur.axis === axis && cur.dir === dir) return true;
      stopJog('switch', true);
    }
    clearDown();
    var dist = step * dir;
    if (axis === 'z' && dist < 0) dist = -Math.min(step, 5);
    var a = {
      axis: axis, dir: dir, dist: dist, src: src, key: key || null,
      steps: 0, moved: 0, startedAt: Date.now(), timer: null, running: true
    };
    jog.active = a;
    jog.run = true;
    jog.lastStop = null;
    if (jog.resetTimer) { clearTimeout(jog.resetTimer); jog.resetTimer = null; }
    var btn = findJogBtn(axis, mapDir(axis, dir));   // 高亮“被按下的那个键”（打印板模式下 Y 的方向标签已经互换）
    if (btn) btn.classList.add('is-down');
    renderAll();
    runJogStep(a);
    return true;
  }

  function runJogStep(a) {
    if (!a.running || jog.active !== a) return;
    if (!jogBaseOK()) { stopJog('state'); return; }
    if (a.moved >= JOG_MAX_MM || Date.now() - a.startedAt >= JOG_MAX_MS) { capJog(a); return; }
    var at = pid;
    var feed = JOG_FEED[a.axis] || 3000;
    var rem = travelLeft(a.axis, a.dir);
    if (rem !== null && rem <= 0.02) {
      // 到软限位：直接停，不再向打印机发会顶到机械限位的指令
      stopJog('limit');
      toast('info', limitMsg(a.axis, a.dir));
      return;
    }
    var sendDist = a.dist;
    if (rem !== null && Math.abs(sendDist) > rem) {
      sendDist = (sendDist > 0 ? 1 : -1) * Math.max(0.01, Math.round(rem * 100) / 100);   // 最后一小步只走到软限位
    }
    var t0 = Date.now();
    apiJson('/api/printers/' + encodeURIComponent(at) + '/control', {
      method: 'POST',
      body: { action: 'move', axis: a.axis, distance: sendDist, feed: feed, quiet: true }
    }).then(function (res) {
      if (!a.running || jog.active !== a) return;
      if (res && res.pos && ctl) ctl.pos = { x: res.pos.x, y: res.pos.y, z: res.pos.z };
      a.steps++;
      a.moved += Math.abs(sendDist);
      if (res && res.clamped) {
        // 后端把这一步截断到软限位：停在这里（松开后画面显示当前位置与已到边的方向）
        stopJog('limit');
        toast('info', limitMsg(a.axis, a.dir));
        return;
      }
      updateJogLive();
      if (a.moved >= JOG_MAX_MM || Date.now() - a.startedAt >= JOG_MAX_MS) { capJog(a); return; }
      // 按进给速度给每一步留出物理运动时间，避免指令在打印机里排队、松手后还在继续走
      var phys = Math.abs(sendDist) / (feed / 60) * 1000;
      var wait = Math.max(phys - (Date.now() - t0), 45);
      a.timer = setTimeout(function () {
        a.timer = null;
        if (a.running && jog.active === a) runJogStep(a);
      }, wait);
    }).catch(function (err) {
      if (!a.running || jog.active !== a) return;
      var msg = (err && err.message) || '移动失败';
      if (err && (err.code === 'at_limit' || err.code === 'no_pos')) {
        stopJog('limit');
        toast('info', msg);
        fetchState();
        return;
      }
      stopJog('err');
      toast('err', msg);
      if (err && err.code === 'printer_not_found') { BambuPrinters.reload(); return; }
      fetchState();
    });
  }

  function capJog(a) {
    var moved = a.moved, steps = a.steps;
    stopJog('cap');
    toast('info', '达到单次连续移动上限（' + steps + ' 步 ≈ ' + Math.round(moved) + ' mm），已自动停下；松开后重新按住可继续。');
  }

  function stopJog(reason, noRender) {
    var a = jog.active;
    if (!a) return;
    a.running = false;
    if (a.timer) { clearTimeout(a.timer); a.timer = null; }
    jog.active = null;
    jog.run = false;
    clearDown();
    var keep = a.steps > 0 && reason !== 'switch' && reason !== 'hide';
    jog.lastStop = keep ? { axis: a.axis, dir: a.dir, step: Math.abs(a.dist), steps: a.steps, moved: a.moved, reason: reason, at: Date.now() } : null;
    if (jog.resetTimer) { clearTimeout(jog.resetTimer); jog.resetTimer = null; }
    if (jog.lastStop) {
      jog.resetTimer = setTimeout(function () {
        jog.resetTimer = null;
        if (!jog.active) { jog.lastStop = null; updateJogLive(); }
      }, 4000);
    }
    if (noRender) updateJogLive();
    else renderAll();
  }

  function readPadDir(pad) {
    var ax = pad.axes || [], bt = pad.buttons || [];
    var lx = ax.length > 0 ? (Number(ax[0]) || 0) : 0;
    var ly = ax.length > 1 ? (Number(ax[1]) || 0) : 0;
    var ry = ax.length > 3 ? (Number(ax[3]) || 0) : 0;
    function pressed(i) { return !!(bt[i] && (bt[i].pressed || Number(bt[i].value) > 0.5)); }
    if (Math.abs(ly) >= JOG_PAD_DZ && Math.abs(ly) >= Math.abs(lx)) return { axis: 'y', dir: ly < 0 ? 1 : -1 };  // 左摇杆上 = Y+ / 下 = Y−
    if (Math.abs(lx) >= JOG_PAD_DZ) return { axis: 'x', dir: lx < 0 ? -1 : 1 };                                  // 左摇杆左 = X− / 右 = X+
    if (Math.abs(ry) >= JOG_PAD_DZ) return { axis: 'z', dir: ry < 0 ? 1 : -1 };                                  // 右摇杆上 = Z+ / 下 = Z−
    if (pressed(12)) return { axis: 'y', dir: 1 };    // 十字键上
    if (pressed(13)) return { axis: 'y', dir: -1 };   // 十字键下
    if (pressed(14)) return { axis: 'x', dir: -1 };   // 十字键左
    if (pressed(15)) return { axis: 'x', dir: 1 };    // 十字键右
    return null;
  }

  function pollGamepad() {
    if (!navigator.getGamepads) return;
    var pads;
    try { pads = navigator.getGamepads(); } catch (e) { return; }
    if (!pads) return;
    var pad = null;
    for (var i = 0; i < pads.length; i++) {
      var p = pads[i];
      if (p && p.connected && p.axes && p.axes.length >= 2) { pad = p; break; }
    }
    var connected = !!pad;
    var name = pad ? String(pad.id || '手柄') : '';
    if (connected !== padInfo.connected || name !== padInfo.name) {
      padInfo.connected = connected;
      padInfo.name = name;
      padInfo.warned = false;
      updateJogLive();
    }
    var want = pad ? readPadDir(pad) : null;
    if (want) want.dir = mapDir(want.axis, want.dir);   // 打印板模式：Y 反转（与 jog.active.dir 同一坐标系）
    var cur = (jog.active && jog.active.src === 'pad') ? jog.active : null;
    if (want) {
      if (cur && cur.axis === want.axis && cur.dir === want.dir) { padInfo.warned = false; return; }
      if (jog.active && jog.active.src !== 'pad') return;   // 键盘 / 鼠标按住时不被摇杆打断
      if (!jogBaseOK()) {
        if (!padInfo.warned) { padInfo.warned = true; flashJogWhy(); }
        return;
      }
      if (startJog(want.axis, want.dir, 'pad', null)) padInfo.warned = false;
    } else {
      padInfo.warned = false;
      if (cur) stopJog('release');
    }
  }

  /* ------------------------------ 事件绑定 ------------------------------ */
  function wire() {
    var ok = $('cfOk'), cancel = $('cfCancel'), mask = $('cfMask');
    ok.addEventListener('click', function () { closeConfirm(true); });
    cancel.addEventListener('click', function () { closeConfirm(false); });
    mask.addEventListener('mousedown', function (e) { if (e.target === mask) closeConfirm(false); });
    document.addEventListener('keydown', function (e) {
      if ((e.key === 'Escape' || e.key === 'Esc') && !mask.hidden) closeConfirm(false);
    });

    $('onboardAdd').addEventListener('click', function () { BambuPrinters.open('add'); });
    $('gateEnable').addEventListener('click', function () {
      if (busy) return;
      confirmBox({
        title: '开启控制功能？',
        message: '开启后，局域网内任何能打开本页面的设备（手机 / 电脑）都可以操作打印机：暂停 / 停止打印、修改温度与风扇、回零和移动轴。\n\n本工具没有登录与权限校验，请只在可信的家庭 / 办公网络里开启。开启状态会写入 config.json，之后可随时在本页点「关闭控制」。\n\n控制指令需要打印机处于「仅局域网模式」（部分固件在云模式下会拒绝本地控制指令）。',
        okText: '确认开启'
      }).then(function (yes) {
        if (!yes) return;
        busy = true;
        renderAll();
        apiJson('/api/control', { method: 'POST', body: { enabled: true } }).then(function () {
          busy = false;
          return fetchState().then(function () { toast('info', '控制功能已开启：只操作你的打印机，用完可随时点右上角「关闭控制」。'); });
        }).catch(function (err) {
          busy = false;
          toast('err', (err && err.message) || '开启失败');
          renderAll();
        });
      });
    });

    $('gateDisable').addEventListener('click', function () {
      if (busy) return;
      confirmBox({
        title: '关闭控制功能？',
        message: '关闭后所有控制按钮立即失效，控制接口一律拒绝指令。\n不会改变打印机当前状态：正在进行的打印、已设定的温度与风扇都不受影响。',
        okText: '关闭控制'
      }).then(function (yes) {
        if (!yes) return;
        busy = true;
        renderAll();
        apiJson('/api/control', { method: 'POST', body: { enabled: false } }).then(function () {
          busy = false;
          optPicked = {};
          return fetchState();
        }).catch(function (err) {
          busy = false;
          toast('err', (err && err.message) || '关闭失败');
          renderAll();
        });
      });
    });

    $('btnPause').addEventListener('click', function () {
      act({ action: 'pause' },
          { title: '暂停打印', message: '打印机会暂停在当前层，之后可以在本页或打印机屏幕上点「继续」。\n如果长时间暂停，请注意喷头余温可能在模型表面留下印记。', okText: '暂停' },
          '已暂停打印');
    });
    $('btnResume').addEventListener('click', function () {
      act({ action: 'resume' }, null, '已继续打印');
    });
    $('btnStop').addEventListener('click', function () {
      act({ action: 'stop' },
          { title: '停止打印', message: '将立即终止当前打印任务，已打印的部分无法续打，需要重新切片打印。\n确定要停止吗？', okText: '停止打印', danger: true },
          '已停止打印');
    });

    $('speedSeg').addEventListener('click', function (e) {
      var b = e.target.closest('button[data-level]');
      if (!b || b.disabled || busy) return;
      var lv = Number(b.getAttribute('data-level'));
      act({ action: 'speed', level: lv }, null, '速度档位已切换到「' + SPEED_ZH[lv] + '」');
    });
    $('lightSeg').addEventListener('click', function (e) {
      var b = e.target.closest('button[data-on]');
      if (!b || b.disabled || busy) return;
      var on = b.getAttribute('data-on') === '1';
      act({ action: 'light', on: on }, null, '机箱灯已' + (on ? '打开' : '关闭'));
    });
    $('optList').addEventListener('click', function (e) {
      var b = e.target.closest('button[data-oval]');
      if (!b || b.disabled || busy) return;
      var row = b.closest('.opt');
      var key = row && row.getAttribute('data-key');
      var o = null;
      OPTS.forEach(function (x) { if (x.key === key) o = x; });
      if (!o) return;
      var val = b.getAttribute('data-oval') === '1';
      act({ action: 'option', key: key, value: val },
          { title: '打印选项：' + o.name, message: '将把「' + o.name + '」设为「' + (val ? '开' : '关') + '」并立即下发。\n部分固件不回报当前值，是否生效以打印机实际为准。', okText: '下发选项' },
          '选项「' + o.name + '」已设为' + (val ? '开' : '关'),
          function () { optPicked[key] = val; });
    });

    /* 温度输入 */
    (function () {
      // 任意滑块 / 数字框改动后同步轨道进度（冒泡阶段执行，此时页面自身的联动已完成）
      document.addEventListener('input', function (e) {
        var t = e.target;
        if (!t || !t.closest) return;
        var row = t.closest('.sl');
        if (row) syncSliders(row);
      });
      var rg = $('rngNozzle'), nm = $('inNozzle');
      rg.addEventListener('input', function () { tempDirty.nozzle = true; nm.value = rg.value; });
      nm.addEventListener('input', function () {
        tempDirty.nozzle = true;
        var v = parseInt(nm.value, 10);
        if (!isNaN(v)) rg.value = Math.max(0, Math.min(Number(rg.max) || 300, v));
      });
      var rg2 = $('rngBed'), nm2 = $('inBed');
      rg2.addEventListener('input', function () { tempDirty.bed = true; nm2.value = rg2.value; });
      nm2.addEventListener('input', function () {
        tempDirty.bed = true;
        var v = parseInt(nm2.value, 10);
        if (!isNaN(v)) rg2.value = Math.max(0, Math.min(Number(rg2.max) || 100, v));
      });
    })();
    $('btnTempApply').addEventListener('click', applyTemp);
    $('btnHeatOff').addEventListener('click', heatOff);
    $('btnFanApply').addEventListener('click', applyFan);
    $('btnFanRestore').addEventListener('click', restoreFan);

    /* 回零 / 点动 / 挤出 */
    $('btnHome').addEventListener('click', function () {
      act({ action: 'home' },
          { title: '回零（G28）', message: '打印头与热床会移动并回到原点，完成后喷头会停在热床中央上方约 20 mm 处（用于软限位与位置跟踪）。\n请确认打印平台上没有刚打印完还没取下的模型、没有杂物，打印机周围没有遮挡，否则回零过程中可能发生碰撞。', okText: '开始回零' },
          '已回零并停到热床中央上方，可以用方向键移动');
    });
    /* 方向键 / 键盘 / 手柄：按住持续移动，松开即停 */
    var padBox = $('cardMove');
    if (padBox) padBox.addEventListener('contextmenu', function (e) {
      if (e.target && e.target.closest && e.target.closest('.dp-btn')) e.preventDefault();
    });
    var jogBtns = document.querySelectorAll('#cardMove button[data-jog]');
    for (var i = 0; i < jogBtns.length; i++) {
      (function (b) {
        b.addEventListener('pointerdown', function (e) {
          if (e.pointerType === 'mouse' && e.button !== 0) return;
          e.preventDefault();
          var axis = b.getAttribute('data-jog');
          var dir = mapDir(axis, Number(b.getAttribute('data-dir')) || 1);
          if (!jogBaseOK()) { flashJogWhy(); return; }
          try { b.setPointerCapture(e.pointerId); } catch (err) { /* 忽略 */ }
          startJog(axis, dir, 'ptr', null);
        });
        b.addEventListener('lostpointercapture', function () {
          if (jog.active && jog.active.src === 'ptr') stopJog('release');
        });
        b.addEventListener('click', function (e) { e.preventDefault(); });
      })(jogBtns[i]);
    }
    window.addEventListener('pointerup', function () {
      if (jog.active && jog.active.src === 'ptr') stopJog('release');
    });
    window.addEventListener('pointercancel', function () {
      if (jog.active && jog.active.src === 'ptr') stopJog('release');
    });

    document.addEventListener('keydown', function (e) {
      if (e.ctrlKey || e.altKey || e.metaKey) return;
      var m = KEY_DIR[e.key];
      if (!m || isEditable(e.target)) return;
      var cf = $('cfMask'), pm = $('pmMask');
      if ((cf && !cf.hidden) || (pm && !pm.hidden)) return;
      if ($('ctlBody').hidden) return;
      e.preventDefault();     // 防止方向键 / PageUp·PageDown 滚动页面
      if (e.repeat || heldKeys[e.key]) return;
      heldKeys[e.key] = true;
      if (!jogBaseOK()) { flashJogWhy(); return; }
      startJog(m[0], mapDir(m[0], m[1]), 'kbd', e.key);
    });
    document.addEventListener('keyup', function (e) {
      if (!heldKeys[e.key]) return;
      delete heldKeys[e.key];
      var a = jog.active;
      if (a && a.src === 'kbd' && a.key === e.key) stopJog('release');
    });
    window.addEventListener('blur', function () {
      heldKeys = {};
      if (jog.active) stopJog('blur');
    });
    document.addEventListener('visibilitychange', function () {
      if (document.hidden) {
        heldKeys = {};
        if (jog.active) stopJog('hidden');
      }
    });
    setInterval(pollGamepad, 65);

    $('btnExtrude').addEventListener('click', function () {
      act({ action: 'move', axis: 'e', distance: 5 }, null, '已挤出 5 mm');
    });
    $('btnRetract').addEventListener('click', function () {
      act({ action: 'move', axis: 'e', distance: -5 }, null, '已回抽 5 mm');
    });
    $('stepSeg').addEventListener('click', function (e) {
      var b = e.target.closest('button[data-step]');
      if (!b || b.disabled || jog.run) return;
      step = Number(b.getAttribute('data-step')) || 10;
      renderAll();
    });
    /* 打印板模式（Y 轴反转）：本地偏好，写入 localStorage；不影响 X / Z / 挤出，也不改变软限位本身 */
    $('btnYInvert').addEventListener('click', function () {
      if (jog.active) stopJog('switch', true);     // 移动中切换：先停下，避免按住途中方向突变
      yInvert = !yInvert;
      try { localStorage.setItem(Y_INVERT_KEY, yInvert ? '1' : '0'); } catch (e) { /* 忽略 */ }
      renderAll();
    });
  }

  function init() {
    buildStatic();
    wire();
    tickClock();
    setInterval(tickClock, 1000);
    BambuPrinters.init({ kind: '控制', onChange: onPrinterChange });
    setInterval(function () { if (pid && !busy) fetchState(); }, 2500);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
