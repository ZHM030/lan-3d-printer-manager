/*!
 * 拓竹温度计 · 存储卡文件页
 *  - 只读浏览打印机 microSD 卡（仅局域网模式下由后端直连 FTPS 990 读取）
 *  - 面包屑进入子目录、刷新当前目录、下载单个文件（隐藏 iframe → 浏览器按附件保存）
 *  - 列表每页 100 项，支持按名称 / 大小 / 修改时间升序、降序排序（文件夹始终置顶）；
 *    一次读完目录后在页面内分页排序，翻页与排序不重复连接打印机；排序方式记在浏览器本地
 *  - 不提供上传 / 删除 / 从卡直接打印；依赖 /api/sdcard、/api/sdcard/download
 *  - 工具栏与弹窗复用 printers.js；主题切换由 theme.js 负责
 */
(function () {
  'use strict';

  var STATE_ZH = { IDLE: '待机', PREPARE: '准备中', RUNNING: '打印中', PAUSE: '已暂停', FINISH: '已完成', FAILED: '失败', SLICING: '切片中', UNKNOWN: '未知' };

  var PAGE_SIZE = 100;                       // 每页显示的行数
  var SORT_KEY = 'bambu-thermo.sdSort';      // localStorage：记住排序方式，格式 "字段:方向"
  var SORT_LABELS = { name: '名称', size: '大小', ts: '修改时间' };
  var SORT_FIELDS = { name: 1, size: 1, ts: 1 };
  var sortState = { field: 'ts', order: 'desc' };

  var pid = null;
  var curPath = '';
  var entries = [];
  var sorted = [];
  var total = 0;
  var truncated = false;
  var limit = 500;
  var page = 1;
  var loading = false;
  var seq = 0;
  var msgTimer = null;

  function $(id) { return document.getElementById(id); }

  function esc(s) {
    return String(s === null || s === undefined ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function p2(n) { return n < 10 ? '0' + n : '' + n; }

  /* ------------------------------ 请求 / 提示 ------------------------------ */
  function apiJson(url) {
    return fetch(url, { cache: 'no-store' }).then(function (r) {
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
    $('dot').className = 'dot' + (kind ? ' ' + kind : '');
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

  function flash(kind, text) {
    var el = $('sdMsg');
    if (msgTimer) { clearTimeout(msgTimer); msgTimer = null; }
    if (!text) { el.hidden = true; return; }
    el.hidden = false;
    el.className = 'banner ' + (kind || 'info');
    $('sdMsgTitle').textContent = { ok: '成功', err: '失败', info: '提示', warn: '注意' }[kind || 'info'] || '提示';
    $('sdMsgText').textContent = text;
    msgTimer = setTimeout(function () { el.hidden = true; msgTimer = null; }, 6000);
  }

  function tickClock() {
    var d = new Date();
    $('clock').textContent = p2(d.getHours()) + ':' + p2(d.getMinutes()) + ':' + p2(d.getSeconds());
  }

  /* ------------------------------ 格式化 ------------------------------ */
  function fmtSize(n) {
    if (n === null || n === undefined || !isFinite(n)) return '—';
    n = Number(n);
    if (n < 1024) return n + ' B';
    var units = ['KB', 'MB', 'GB', 'TB'];
    var v = n, i = -1;
    do { v /= 1024; i++; } while (v >= 1024 && i < units.length - 1);
    return (v >= 100 ? v.toFixed(0) : v.toFixed(1)) + ' ' + units[i];
  }

  function fmtTime(ts) {
    if (!ts) return '—';
    var d = new Date(ts * 1000), now = new Date();
    if (isNaN(d.getTime())) return '—';
    var hm = p2(d.getHours()) + ':' + p2(d.getMinutes());
    if (d.toDateString() === now.toDateString()) return '今天 ' + hm;
    if (d.getFullYear() === now.getFullYear()) return p2(d.getMonth() + 1) + '-' + p2(d.getDate()) + ' ' + hm;
    return d.getFullYear() + '-' + p2(d.getMonth() + 1) + '-' + p2(d.getDate());
  }

  function fullTime(ts) {
    if (!ts) return '未知时间';
    var d = new Date(ts * 1000);
    if (isNaN(d.getTime())) return '未知时间';
    return d.getFullYear() + '-' + p2(d.getMonth() + 1) + '-' + p2(d.getDate()) + ' ' + p2(d.getHours()) + ':' + p2(d.getMinutes());
  }

  function iconFor(e) {
    if (e.is_dir) {
      return '<span class="sd-ic dir" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg></span>';
    }
    var n = String(e.name || '').toLowerCase();
    if (/\.(mp4|avi|mov|mkv|webm)$/.test(n)) {
      return '<span class="sd-ic vid" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="5" width="18" height="14" rx="2.5"/><path d="M10 9.2v5.6l4.6-2.8z" fill="currentColor" stroke="none"/></svg></span>';
    }
    return '<span class="sd-ic file" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><polyline points="14 3 14 8 19 8"/></svg></span>';
  }

  function dlHref(e) {
    return '/api/sdcard/download?printer=' + encodeURIComponent(pid || '') + '&path=' + encodeURIComponent(e.path || '');
  }

  function rowHtml(e) {
    var dir = !!e.is_dir;
    var meta = (dir ? '文件夹' : fmtSize(e.size)) + ' · ' + fmtTime(e.ts);
    var nameHtml = dir
      ? '<button type="button" class="sd-open" title="打开文件夹">' + esc(e.name) + '</button>'
      : '<span class="sd-fname" title="' + esc(e.name) + '">' + esc(e.name) + '</span>';
    var ops = dir
      ? '<button type="button" class="btn-sm sd-enter">打开</button>'
      : '<a class="btn-sm sd-dl" href="' + esc(dlHref(e)) + '" target="dlFrame" rel="noopener" title="下载到本机">' +
          '<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3v12"/><polyline points="7 10 12 15 17 10"/><path d="M5 21h14"/></svg>下载</a>';
    return '<div class="sd-row" data-dir="' + (dir ? '1' : '0') + '" data-path="' + esc(e.path || '') + '">' +
        '<div class="sd-name">' + iconFor(e) +
          '<div class="sd-nm">' + nameHtml + '<span class="sd-sub">' + esc(meta) + '</span></div>' +
        '</div>' +
        '<span class="sd-size">' + (dir ? '—' : esc(fmtSize(e.size))) + '</span>' +
        '<span class="sd-time" title="' + esc(fullTime(e.ts)) + '">' + esc(fmtTime(e.ts)) + '</span>' +
        '<span class="sd-ops">' + ops + '</span>' +
      '</div>';
  }

  /* ------------------------------ 排序 ------------------------------ */
  function loadSort() {
    var st = { field: 'ts', order: 'desc' };
    try {
      var kv = (localStorage.getItem(SORT_KEY) || '').split(':');
      if (SORT_FIELDS[kv[0]] && (kv[1] === 'asc' || kv[1] === 'desc')) {
        st.field = kv[0]; st.order = kv[1];
      }
    } catch (e) { /* 隐私模式 / 禁用本地存储：用默认排序 */ }
    return st;
  }

  function saveSort() {
    try { localStorage.setItem(SORT_KEY, sortState.field + ':' + sortState.order); } catch (e) { /* 忽略 */ }
  }

  /* 名称自然排序键：数字块按数值比较（plate_2 在 plate_10 前，忽略大小写） */
  function natKey(s) {
    return String(s === null || s === undefined ? '' : s).toLowerCase().match(/\d+|\D+/g) || [];
  }

  function isDigit(ch) { return ch >= '0' && ch <= '9'; }

  function natCmp(a, b) {
    var n = Math.min(a.length, b.length);
    for (var i = 0; i < n; i++) {
      var x = a[i], y = b[i];
      if (x === y) continue;
      var dx = isDigit(x.charAt(0)), dy = isDigit(y.charAt(0));
      if (dx && dy) {
        var nx = parseInt(x, 10), ny = parseInt(y, 10);
        if (nx !== ny) return nx - ny;
        if (x.length !== y.length) return x.length - y.length;   // 数值相同：a1 在 a01 前
        return x < y ? -1 : 1;
      }
      return x < y ? -1 : 1;      // 数字块在文字块前（同后端自然排序）
    }
    return a.length - b.length;
  }

  function numOrNull(v) {
    if (v === null || v === undefined) return null;
    var n = Number(v);
    return isFinite(n) ? n : null;
  }

  /* 排序规则：文件夹始终排在文件前面；组内按所选字段比较（名称自然排序 / 大小 / 修改时间）。
     未知值（没有大小、未知时间）固定排在组内末尾，不随升降序翻转；比较值并列时按名称升序。 */
  function sortEntries(list) {
    var field = sortState.field, dir = sortState.order === 'asc' ? 1 : -1;
    var dec = [];
    for (var i = 0; i < list.length; i++) dec.push({ e: list[i], i: i, nk: natKey(list[i].name) });
    dec.sort(function (a, b) {
      var A = a.e, B = b.e;
      if (!!A.is_dir !== !!B.is_dir) return A.is_dir ? -1 : 1;
      var c = 0;
      if (field === 'name') {
        c = natCmp(a.nk, b.nk) * dir;
      } else {
        var av = field === 'size' ? (A.is_dir ? 0 : numOrNull(A.size)) : numOrNull(A.ts);
        var bv = field === 'size' ? (B.is_dir ? 0 : numOrNull(B.size)) : numOrNull(B.ts);
        if (av === null && bv !== null) return 1;
        if (bv === null && av !== null) return -1;
        if (av !== null && bv !== null) c = (av - bv) * dir;
        if (c === 0) c = natCmp(a.nk, b.nk);   // 并列 / 文件夹之间：名称升序
      }
      return c !== 0 ? c : a.i - b.i;
    });
    var out = [];
    for (var k = 0; k < dec.length; k++) out.push(dec[k].e);
    return out;
  }

  function updateSortUi() {
    var field = sortState.field, asc = sortState.order === 'asc';
    var btns = document.querySelectorAll('#sdThead .sd-sort');
    for (var i = 0; i < btns.length; i++) {
      var b = btns[i], f = b.getAttribute('data-sort');
      var active = f === field;
      b.classList.toggle('active', active);
      var arrow = b.querySelector('.sd-arrow');
      if (arrow) arrow.textContent = active ? (asc ? '▲' : '▼') : '↕';
      b.title = active
        ? ('按' + SORT_LABELS[f] + (asc ? '升序' : '降序') + '排列，再次点击切换为' + (asc ? '降序' : '升序'))
        : ('按' + SORT_LABELS[f] + '排序');
      var th = b.parentNode;
      if (th && th.setAttribute) th.setAttribute('aria-sort', active ? (asc ? 'ascending' : 'descending') : 'none');
    }
    var sel = $('sdSortSel');
    if (sel) sel.value = field + ':' + sortState.order;
  }

  function setSort(field, order) {
    if (!SORT_FIELDS[field] || (order !== 'asc' && order !== 'desc')) return;
    var changed = sortState.field !== field || sortState.order !== order;
    sortState.field = field; sortState.order = order;
    saveSort();
    updateSortUi();
    if (!changed) return;
    page = 1;
    if (entries.length && !loading) renderList();
  }

  function onSortClick(field) {
    if (!SORT_FIELDS[field]) return;
    var order = 'asc';
    if (sortState.field === field) order = sortState.order === 'asc' ? 'desc' : 'asc';
    setSort(field, order);
  }

  /* ------------------------------ 分页 ------------------------------ */
  function pageCount() { return Math.max(1, Math.ceil(entries.length / PAGE_SIZE)); }

  function pageBtn(n, label, opts) {
    opts = opts || {};
    return '<button type="button" class="btn-sm sd-pg-btn' + (opts.cls ? ' ' + opts.cls : '') + '" data-page="' + n + '"' +
      (opts.disabled ? ' disabled' : '') + (opts.aria ? ' aria-label="' + opts.aria + '"' : '') + '>' + label + '</button>';
  }

  /* 页码序列：≤7 页全部显示，更多时显示「首页 … 当前±1 … 末页」 */
  function pageNums(cur, pages) {
    var out = [], i;
    if (pages <= 7) {
      for (i = 1; i <= pages; i++) out.push(i);
      return out;
    }
    out.push(1);
    var lo = Math.max(2, cur - 1), hi = Math.min(pages - 1, cur + 1);
    if (lo > 2) out.push('…');
    for (i = lo; i <= hi; i++) out.push(i);
    if (hi < pages - 1) out.push('…');
    out.push(pages);
    return out;
  }

  function renderPager(from, count, pages) {
    var pager = $('sdPager');
    if (pages <= 1) {
      pager.hidden = true;
      $('sdPgBtns').innerHTML = '';
      return;
    }
    pager.hidden = false;
    $('sdPgInfo').innerHTML = '第 <b>' + page + '</b> / ' + pages + ' 页 · 每页 ' + PAGE_SIZE + ' 项 · 当前第 ' + (from + 1) + '–' + (from + count) + ' 项';
    var h = [];
    h.push(pageBtn(1, '首页', { cls: 'sd-pg-edge', disabled: page <= 1, aria: '第一页' }));
    h.push(pageBtn(page - 1, '‹ 上一页', { disabled: page <= 1, aria: '上一页' }));
    var nums = pageNums(page, pages);
    for (var i = 0; i < nums.length; i++) {
      var t = nums[i];
      if (t === '…') h.push('<span class="sd-pg-gap" aria-hidden="true">…</span>');
      else if (t === page) h.push('<span class="sd-pg-cur" aria-current="page" aria-label="第 ' + t + ' 页">' + t + '</span>');
      else h.push(pageBtn(t, String(t), { aria: '第 ' + t + ' 页' }));
    }
    h.push(pageBtn(page + 1, '下一页 ›', { disabled: page >= pages, aria: '下一页' }));
    h.push(pageBtn(pages, '末页', { cls: 'sd-pg-edge', disabled: page >= pages, aria: '最后一页' }));
    $('sdPgBtns').innerHTML = h.join('');
  }

  function scrollToListTop() {
    var bar = document.querySelector('.sd-bar');
    var y = bar ? bar.getBoundingClientRect().top + (window.pageYOffset || document.documentElement.scrollTop || 0) - 14 : 0;
    var reduce = false;
    try { reduce = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches); } catch (e) { /* 忽略 */ }
    try { window.scrollTo({ top: Math.max(0, y), behavior: reduce ? 'auto' : 'smooth' }); }
    catch (e) { window.scrollTo(0, Math.max(0, y)); }
  }

  function goPage(n) {
    if (loading || !entries.length) return;
    var pages = pageCount();
    n = Math.min(Math.max(1, parseInt(n, 10) || 1), pages);
    if (n === page) return;
    page = n;
    renderList();
    scrollToListTop();
  }

  /* ------------------------------ 渲染 ------------------------------ */
  function renderCrumbs() {
    var box = $('sdCrumbs');
    box.innerHTML = '';
    var parts = curPath ? curPath.split('/').filter(Boolean) : [];
    function addSep() {
      var s = document.createElement('span');
      s.className = 'sd-sep'; s.textContent = '›';
      box.appendChild(s);
    }
    function addItem(label, path, cur) {
      if (cur) {
        var sp = document.createElement('span');
        sp.className = 'sd-crumb cur'; sp.textContent = label; sp.title = label;
        box.appendChild(sp);
      } else {
        var b = document.createElement('button');
        b.type = 'button'; b.className = 'sd-crumb'; b.textContent = label; b.title = label;
        b.setAttribute('data-crumb', path);
        box.appendChild(b);
      }
    }
    addItem('存储卡', '', parts.length === 0);
    var acc = '';
    for (var i = 0; i < parts.length; i++) {
      acc = acc ? acc + '/' + parts[i] : parts[i];
      addSep();
      addItem(parts[i], acc, i === parts.length - 1);
    }
  }

  function renderLoading() {
    $('sdTable').hidden = true;
    $('sdRows').innerHTML = '';
    $('sdPager').hidden = true;
    $('sdPgBtns').innerHTML = '';
    var st = $('sdState');
    st.hidden = false;
    st.className = 'sd-state loading';
    st.innerHTML = '<b>正在读取存储卡…</b><p>通过局域网 FTPS（端口 990）直连打印机，首次读取通常需要 1–2 秒。</p>';
    $('sdSummary').textContent = '正在读取目录…';
    $('sdNote').textContent = '';
  }

  function renderError(err) {
    entries = []; sorted = []; total = 0; truncated = false;
    $('sdTable').hidden = true;
    $('sdRows').innerHTML = '';
    $('sdPager').hidden = true;
    $('sdPgBtns').innerHTML = '';
    var msg = (err && err.message) || '读取存储卡失败';
    var demo = !!(err && err.code === 'demo');
    var st = $('sdState');
    st.hidden = false;
    st.className = 'sd-state err';
    st.innerHTML = '<b>' + (demo ? '演示模式不读取存储卡' : '读取存储卡失败') + '</b><p>' + esc(msg) + '</p>' +
      (demo ? '' :
        '<div class="st-act"><button type="button" class="btn-sm" data-st-act="retry">重试</button>' +
        (curPath ? '<button type="button" class="btn-sm" data-st-act="root">返回根目录</button>' : '') + '</div>');
    $('sdSummary').textContent = '未读取到目录';
    $('sdNote').textContent = '';
  }

  function renderList() {
    var nd = 0, nf = 0, i;
    for (i = 0; i < entries.length; i++) {
      if (entries[i].is_dir) nd++; else nf++;
    }
    $('sdSummary').innerHTML = '<b>共 ' + total + ' 项</b>（文件夹 ' + nd + ' · 文件 ' + nf + '）';
    $('sdNote').innerHTML = truncated
      ? '<span class="warn">条目较多，仅列出前 ' + limit + ' 项，可切换排序方式查找</span>'
      : '';
    var st = $('sdState');
    if (!entries.length) {
      $('sdTable').hidden = true;
      $('sdPager').hidden = true;
      $('sdPgBtns').innerHTML = '';
      st.hidden = false;
      st.className = 'sd-state';
      st.innerHTML = '<b>这个文件夹是空的</b><p>打印机存储卡的这个位置还没有文件。可以点上方路径换一个文件夹，或点右上角「刷新」。</p>' +
        (curPath ? '<div class="st-act"><button type="button" class="btn-sm" data-st-act="root">返回根目录</button></div>' : '');
      return;
    }
    sorted = sortEntries(entries);
    var pages = pageCount();
    if (page > pages) page = pages;
    if (page < 1) page = 1;
    var from = (page - 1) * PAGE_SIZE;
    var slice = sorted.slice(from, from + PAGE_SIZE);
    var html = [];
    for (i = 0; i < slice.length; i++) html.push(rowHtml(slice[i]));
    st.hidden = true;
    $('sdTable').hidden = false;
    $('sdRows').innerHTML = html.join('');
    updateSortUi();
    renderPager(from, slice.length, pages);
  }

  /* ------------------------------ 加载 ------------------------------ */
  function loadPath(path, opts) {
    if (!pid) return;
    var keepPage = !!(opts && opts.keepPage);   // 刷新当前目录时保留当前页；进入目录回到第 1 页
    var my = ++seq;
    curPath = path || '';
    if (!keepPage) page = 1;
    entries = []; sorted = []; total = 0; truncated = false;
    loading = true;
    renderCrumbs();
    renderLoading();
    $('sdRefresh').disabled = true;
    var q = '/api/sdcard?printer=' + encodeURIComponent(pid) +
            '&path=' + encodeURIComponent(curPath) + '&_=' + Date.now();
    apiJson(q).then(function (d) {
      if (my !== seq) return;
      loading = false;
      $('sdRefresh').disabled = false;
      curPath = d.path || '';
      entries = d.entries || [];
      total = typeof d.total === 'number' ? d.total : entries.length;
      truncated = !!d.truncated;
      limit = d.limit || 500;
      renderCrumbs();
      renderList();
    }).catch(function (err) {
      if (my !== seq) return;
      loading = false;
      $('sdRefresh').disabled = false;
      if (err && err.code === 'printer_not_found') { BambuPrinters.reload(); return; }
      renderError(err);
    });
  }

  /* ------------------------------ 顶部连接状态 ------------------------------ */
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

  function renderConn(d) {
    var L = d.latest || {};
    var poll = Number(d.poll_interval) || 15;
    var age = d.last_report_at ? Math.max(0, d.server_time - d.last_report_at) : null;
    var st = stateLabel(L);
    $('demoBadge').hidden = !d.demo;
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

  function fetchLatest() {
    if (!pid) return;
    var at = pid;
    apiJson('/api/latest?printer=' + encodeURIComponent(at)).then(function (d) {
      if (at !== pid) return;
      if (d && (d.no_printers || (d.printer_id && d.printer_id !== at))) { BambuPrinters.reload(); return; }
      BambuPrinters.sync(d);
      renderConn(d);
    }).catch(function (err) {
      if (at !== pid) return;
      if (err && (err.code === 'printer_not_found' || err.status === 404)) { BambuPrinters.reload(); return; }
      if (err && err.net) { setConn('bad', '本地服务未运行'); showBanner('本地服务未运行', err.message); }
    });
  }

  /* ------------------------------ 打印机切换 ------------------------------ */
  function onPrinterChange(cur, meta) {
    var newPid = cur ? cur.id : null;
    var changed = newPid !== pid;
    pid = newPid;
    if (msgTimer) { clearTimeout(msgTimer); msgTimer = null; }
    $('sdMsg').hidden = true;

    if (!pid) {
      seq++;
      loading = false;
      entries = []; sorted = []; total = 0; truncated = false; curPath = ''; page = 1;
      $('sdRefresh').disabled = false;
      $('filesView').hidden = true;
      $('onboard').hidden = !!(meta && meta.error);
      setConn('', '未添加打印机');
      if (meta && meta.error) showBanner('本地服务未运行', '连接不到本地服务，请确认电脑上的 app.py 正在运行。');
      else showBanner(null);
      return;
    }
    $('onboard').hidden = true;
    $('filesView').hidden = false;
    if (changed || (meta && (meta.select || meta.init))) {
      entries = []; sorted = []; total = 0; truncated = false; page = 1;
      loadPath('');
    }
    fetchLatest();
  }

  /* ------------------------------ 事件绑定 ------------------------------ */
  function wire() {
    $('sdRefresh').addEventListener('click', function () {
      if (!loading && pid) loadPath(curPath, { keepPage: true });
    });
    $('sdCrumbs').addEventListener('click', function (e) {
      var b = e.target.closest ? e.target.closest('[data-crumb]') : null;
      if (!b || loading || !pid) return;
      loadPath(b.getAttribute('data-crumb'));
    });
    $('sdThead').addEventListener('click', function (e) {
      var b = e.target.closest ? e.target.closest('.sd-sort') : null;
      if (!b || loading || !pid) return;
      onSortClick(b.getAttribute('data-sort'));
    });
    $('sdSortSel').addEventListener('change', function () {
      var kv = String(this.value || '').split(':');
      if (!SORT_FIELDS[kv[0]] || (kv[1] !== 'asc' && kv[1] !== 'desc')) { updateSortUi(); return; }
      setSort(kv[0], kv[1]);
    });
    $('sdPager').addEventListener('click', function (e) {
      var b = e.target.closest ? e.target.closest('[data-page]') : null;
      if (!b || b.disabled || loading || !pid) return;
      goPage(b.getAttribute('data-page'));
    });
    $('sdRows').addEventListener('click', function (e) {
      var dl = e.target.closest ? e.target.closest('.sd-dl') : null;
      if (dl) {
        var r0 = dl.closest('.sd-row');
        var nm = r0 ? (r0.querySelector('.sd-open') || r0.querySelector('.sd-fname')) : null;
        flash('info', '已开始下载：' + (nm ? nm.textContent : '文件') + '（保存到本机浏览器的下载目录）');
        return;   // 不阻止默认：由隐藏 iframe 触发附件下载，当前页面不跳转
      }
      var row = e.target.closest ? e.target.closest('.sd-row') : null;
      if (!row || row.getAttribute('data-dir') !== '1' || loading || !pid) return;
      loadPath(row.getAttribute('data-path'));
    });
    $('sdState').addEventListener('click', function (e) {
      var b = e.target.closest ? e.target.closest('[data-st-act]') : null;
      if (!b || loading || !pid) return;
      loadPath(b.getAttribute('data-st-act') === 'root' ? '' : curPath);
    });
    $('onboardAdd').addEventListener('click', function () { BambuPrinters.open('add'); });
  }

  function init() {
    sortState = loadSort();
    wire();
    updateSortUi();
    tickClock();
    setInterval(tickClock, 1000);
    BambuPrinters.init({ kind: '存储卡', onChange: onPrinterChange });
    setInterval(function () { if (pid) fetchLatest(); }, 3000);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
