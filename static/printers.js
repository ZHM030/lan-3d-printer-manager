/*!
 * 拓竹温度计 · 多打印机管理（总览 / 温度计 两个页面共用）
 *  - 顶部工具栏：切换打印机（select）、＋ 添加 / 管理 按钮
 *  - 弹窗：打印机列表（编辑 / 删除）+ 添加表单（含「测试连接」）
 *  - 左上角品牌名：自定义名称优先，否则显示实时识别到的型号
 * 依赖页面 DOM：#brandName #brandModel #printerSel #pselectWrap #addPrinterBtn #managePrinterBtn
 */
(function () {
  'use strict';

  var LS_KEY = 'bambu-printer-id';
  var state = { list: [], demo: false, current: null, selectedId: null, loaded: false };
  var opts = { kind: '温度计', onChange: null };
  var editingId = null;
  var deleteArmId = null;
  var busy = false;
  var built = false;
  var lastSelSig = '';
  var scan = { loading: false, devices: [], token: 0 };
  var SCAN_HINT = '自动查找同一 Wi-Fi / 局域网里已开机的拓竹打印机；扫到的设备默认勾选，缺的序列号 / 访问码再在对应设备下手动补填。';

  function $(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s === null || s === undefined ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  var CSS = `
  .bm-model-chip{display:inline-flex;align-items:center;font-size:10.5px;font-weight:600;letter-spacing:.04em;
    padding:2px 8px;border-radius:999px;color:#9fd8ff;background:rgba(63,184,255,.10);
    border:1px solid rgba(63,184,255,.30);white-space:nowrap;flex:none}
  .bm-model-chip.muted{color:var(--faint,#5f6b7a);background:rgba(255,255,255,.04);border-color:rgba(255,255,255,.10);font-weight:500}

  /* ---------- 顶部打印机工具栏 ---------- */
  .pbar{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin:0 2px 14px}
  .pbar-label{font-size:11.5px;color:var(--faint,#5f6b7a);letter-spacing:.1em;flex:none}
  .pselect-wrap{position:relative;min-width:0}
  .pselect-wrap::after{content:"";position:absolute;right:13px;top:50%;width:7px;height:7px;
    border-right:1.6px solid var(--muted,#8d9aa9);border-bottom:1.6px solid var(--muted,#8d9aa9);
    transform:translateY(-70%) rotate(45deg);pointer-events:none}
  .pselect{appearance:none;-webkit-appearance:none;-moz-appearance:none;color-scheme:dark;
    font:inherit;font-size:13px;font-weight:550;color:var(--text,#eef2f6);
    background:rgba(255,255,255,.055);border:1px solid var(--line-strong,rgba(255,255,255,.12));
    border-radius:11px;padding:8px 34px 8px 13px;min-width:130px;max-width:min(360px,64vw);
    cursor:pointer;outline:none;text-overflow:ellipsis}
  .pselect:hover{border-color:rgba(255,255,255,.22)}
  .pselect:focus-visible{outline:2px solid rgba(63,184,255,.6);outline-offset:2px}
  .pselect option{background:#121923;color:#eef2f6}
  .pbtn{appearance:none;font:inherit;font-size:12.5px;font-weight:550;color:var(--muted,#9aa7b6);
    background:transparent;border:1px solid var(--line,rgba(255,255,255,.09));border-radius:10px;
    padding:8px 12px;cursor:pointer;white-space:nowrap;transition:color .18s,border-color .18s,background .18s}
  .pbtn:hover{color:var(--text,#eef2f6);border-color:var(--line-strong,rgba(255,255,255,.16));background:rgba(255,255,255,.04)}
  .pbtn.primary{color:#ffd9bd;border-color:rgba(255,138,61,.45);background:rgba(255,138,61,.12)}
  .pbtn.primary:hover{color:#fff;border-color:rgba(255,138,61,.7);background:rgba(255,138,61,.18)}
  .pbar .pbtn{display:inline-flex;align-items:center;gap:4px}

  /* ---------- 空状态引导 ---------- */
  .onboard{margin-top:8px;padding:46px 28px 40px;text-align:center}
  .onboard .ob-icon{width:66px;height:66px;margin:0 auto 16px;border-radius:20px;display:flex;align-items:center;
    justify-content:center;background:rgba(255,138,61,.12);border:1px solid rgba(255,138,61,.3)}
  .onboard h2{margin:0 0 8px;font-size:20px;font-weight:650;letter-spacing:.01em}
  .onboard p{margin:0 auto 20px;max-width:470px;color:var(--muted,#8d9aa9);font-size:13px;line-height:1.8}
  .onboard .ob-btn{appearance:none;font:inherit;font-size:14px;font-weight:650;color:#1a0f07;
    background:linear-gradient(180deg,#ffa25c,#ff8a3d);border:0;border-radius:12px;padding:11px 24px;cursor:pointer;
    box-shadow:0 10px 26px -10px rgba(255,138,61,.6)}
  .onboard .ob-btn:hover{filter:brightness(1.06)}
  .onboard .ob-hint{margin:16px auto 0;font-size:12px;color:var(--faint,#5f6b7a)}

  /* ---------- 弹窗 ---------- */
  .pm-mask{position:fixed;inset:0;z-index:2000;background:rgba(4,7,12,.74);
    -webkit-backdrop-filter:blur(6px);backdrop-filter:blur(6px);
    display:flex;align-items:flex-start;justify-content:center;padding:5vh 14px 28px;overflow-y:auto}
  .pm-dialog{width:min(640px,100%);background:linear-gradient(180deg,#131b25,#0f151d);
    border:1px solid rgba(255,255,255,.13);border-radius:20px;box-shadow:0 30px 90px -20px rgba(0,0,0,.9);
    color:var(--text,#eef2f6);margin:auto 0;line-height:1.5}
  .pm-head{display:flex;align-items:center;gap:12px;padding:18px 20px 14px;border-bottom:1px solid rgba(255,255,255,.07)}
  .pm-head h3{margin:0;font-size:16px;font-weight:650;letter-spacing:.02em;flex:1;color:var(--text,#eef2f6)}
  .pm-x{appearance:none;background:transparent;border:0;color:var(--muted,#8d9aa9);font-size:24px;line-height:1;
    width:32px;height:32px;border-radius:9px;cursor:pointer;flex:none}
  .pm-x:hover{color:#fff;background:rgba(255,255,255,.07)}
  .pm-body{padding:16px 20px 20px}
  .pm-demo-tip{padding:11px 13px;border-radius:11px;background:rgba(255,190,61,.08);
    border:1px solid rgba(255,190,61,.28);color:#ffe1a8;font-size:12px;line-height:1.65;margin-bottom:12px}
  .pm-list{display:flex;flex-direction:column;gap:8px}
  .pm-empty{font-size:12.5px;color:var(--faint,#5f6b7a);padding:4px 2px 2px}
  .pm-item{border:1px solid rgba(255,255,255,.085);background:rgba(255,255,255,.03);border-radius:13px;padding:11px 12px}
  .pm-item-row{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
  .pm-item-main{flex:1 1 200px;min-width:0}
  .pm-item-name{display:flex;align-items:center;gap:8px;font-size:14px;font-weight:600;flex-wrap:wrap;overflow-wrap:anywhere}
  .pm-item-sub{margin-top:3px;font-size:11.5px;color:var(--faint,#5f6b7a);overflow-wrap:anywhere;
    font-variant-numeric:tabular-nums}
  .pm-item-acts{display:flex;gap:6px;flex:none;margin-left:auto}
  .pm-delconfirm{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-top:10px;padding-top:10px;
    border-top:1px dashed rgba(255,255,255,.1);font-size:12px;color:var(--muted,#8d9aa9)}
  .pm-check{display:inline-flex;align-items:center;gap:6px;cursor:pointer;user-select:none;flex:1 1 auto;min-width:0}
  .pm-check input{width:14px;height:14px;accent-color:#ff8a3d;margin:0;flex:none}
  .pm-form{margin-top:16px;padding-top:16px;border-top:1px solid rgba(255,255,255,.07)}
  .pm-form h4{margin:0 0 6px;font-size:13.5px;font-weight:650;letter-spacing:.02em;color:var(--text,#eef2f6)}
  .pm-tip{margin:0 0 12px;font-size:11.5px;line-height:1.75;color:var(--faint,#5f6b7a)}
  .pm-row{display:flex;align-items:center;gap:10px;margin-bottom:9px}
  .pm-row label{flex:none;width:76px;font-size:12.5px;color:var(--muted,#8d9aa9)}
  .pm-row input{flex:1;min-width:0;font:inherit;font-size:13px;color:var(--text,#eef2f6);
    background:rgba(255,255,255,.045);border:1px solid rgba(255,255,255,.11);border-radius:10px;
    padding:9px 12px;outline:none;color-scheme:dark;transition:border-color .18s,background .18s}
  .pm-row input::placeholder{color:#5b6675}
  .pm-row input:focus{border-color:rgba(255,138,61,.6);background:rgba(255,255,255,.06)}
  .pm-msg{margin:10px 0 0;padding:9px 12px;border-radius:10px;font-size:12px;line-height:1.65;overflow-wrap:anywhere;
    background:rgba(255,255,255,.04);border:1px solid rgba(255,255,255,.09);color:var(--muted,#8d9aa9)}
  .pm-msg.ok{color:#a9f0cd;background:rgba(49,209,139,.09);border-color:rgba(49,209,139,.3)}
  .pm-msg.err{color:#ffc2c2;background:rgba(255,93,93,.09);border-color:rgba(255,93,93,.3)}
  .pm-msg.info{color:#cfe3f5;background:rgba(63,184,255,.08);border-color:rgba(63,184,255,.25)}
  .pm-actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-top:14px}
  .pm-spacer{flex:1}
  .pm-btn{appearance:none;font:inherit;font-size:12.5px;font-weight:550;padding:9px 15px;border-radius:10px;
    border:1px solid rgba(255,255,255,.12);background:rgba(255,255,255,.04);color:var(--muted,#aab6c4);
    cursor:pointer;white-space:nowrap;transition:color .18s,border-color .18s,background .18s}
  .pm-btn:hover{color:#fff;border-color:rgba(255,255,255,.22)}
  .pm-btn:disabled{opacity:.55;cursor:default}
  .pm-btn.primary{color:#1c1008;background:linear-gradient(180deg,#ffa25c,#ff8a3d);border-color:transparent;font-weight:650}
  .pm-btn.primary:hover{filter:brightness(1.06);color:#1c1008}
  .pm-btn.danger{color:#ffd0d0;background:rgba(255,93,93,.16);border-color:rgba(255,93,93,.45)}
  .pm-btn.danger:hover{color:#fff;background:rgba(255,93,93,.26);border-color:rgba(255,93,93,.65)}
  .pm-btn.ghost.danger-text{color:#ff9f9f}
  .pm-btn.ghost.danger-text:hover{color:#ffd0d0;border-color:rgba(255,93,93,.4)}

  /* ---------- 局域网扫描 ---------- */
  .pm-scan{margin:0 0 14px;padding:12px;border:1px solid rgba(63,184,255,.22);background:rgba(63,184,255,.045);border-radius:13px}
  .pm-scan-head{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
  .pm-scan-head .pm-btn{flex:none}
  .pm-scan-hint{font-size:11.5px;color:var(--faint);line-height:1.65;flex:1 1 170px;min-width:0}
  .pm-scan-hint.ok{color:#a9f0cd}
  .pm-scan-hint.warn{color:#ffd9a8}
  .pm-scan-hint.err{color:#ffc2c2}
  .pm-scan-list{margin-top:10px;display:flex;flex-direction:column;gap:8px}
  .pm-dev{border:1px solid rgba(255,255,255,.09);background:rgba(255,255,255,.035);border-radius:12px;padding:9px 10px}
  .pm-dev.added{opacity:.6}
  .pm-dev-top{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
  .pm-dev-check{display:inline-flex;align-items:center;flex:none}
  .pm-dev-check input{width:15px;height:15px;accent-color:#ff8a3d;margin:0}
  .pm-dev-ip{font-size:13.5px;font-weight:650;font-variant-numeric:tabular-nums;color:var(--text,#eef2f6)}
  .pm-dev-name{font-size:12px;color:var(--muted,#8d9aa9);overflow-wrap:anywhere}
  .pm-dev-badge{margin-left:auto;font-size:11px;padding:2px 8px;border-radius:999px;color:var(--muted,#8d9aa9);
    border:1px solid rgba(255,255,255,.1);background:rgba(255,255,255,.04);white-space:nowrap;flex:none}
  .pm-dev-fields{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px}
  .pm-dev-fields input{flex:1 1 150px;min-width:0;font:inherit;font-size:12.5px;color:var(--text,#eef2f6);
    background:rgba(255,255,255,.045);border:1px solid rgba(255,255,255,.11);border-radius:9px;padding:8px 10px;outline:none;color-scheme:dark}
  .pm-dev-fields input::placeholder{color:#5b6675}
  .pm-dev-fields input:focus{border-color:rgba(255,138,61,.6)}
  .pm-dev-fields input.miss{border-color:rgba(255,93,93,.65);background:rgba(255,93,93,.06)}
  .pm-dev-meta{margin-top:6px;font-size:11.5px;color:var(--faint,#5f6b7a);line-height:1.6;overflow-wrap:anywhere}
  .pm-dev-meta.err{color:#ffc2c2}
  .pm-dev-meta.ok{color:#a9f0cd}
  .pm-scan-actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-top:10px}
  .pm-scan-note{font-size:11.5px;color:var(--faint,#5f6b7a);flex:1 1 auto;min-width:0}
  .pm-scan-note.err{color:#ffc2c2}
  .pm-btn:disabled{opacity:.45;cursor:not-allowed;filter:none}

  @media (max-width:560px){
    .pm-mask{padding:12px 10px 20px}
    .pm-dialog{border-radius:16px}
    .pm-head{padding:14px 14px 12px}
    .pm-body{padding:12px 14px 16px}
    .pm-row{flex-wrap:wrap;gap:4px}
    .pm-row label{width:100%}
    .pm-item-acts{margin-left:0}
    .pselect{max-width:56vw}
    .pbar{gap:8px}
    .onboard{padding:34px 18px 30px}
  }`;

  function injectCss() {
    if ($('bm-style')) return;
    var st = document.createElement('style');
    st.id = 'bm-style';
    st.textContent = CSS;
    document.head.appendChild(st);
  }

  /* ---------------- 基础工具 ---------------- */
  function api(url, o) {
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
          throw e;
        }
        return d;
      });
    });
  }
  function findById(list, id) {
    for (var i = 0; i < list.length; i++) if (list[i].id === id) return list[i];
    return null;
  }
  function urlPrinter() {
    var m = /[?&]printer=([^&#]+)/.exec(location.search);
    return m ? decodeURIComponent(m[1]) : '';
  }
  function storedId() { try { return localStorage.getItem(LS_KEY) || ''; } catch (e) { return ''; } }
  function remember(id) { try { if (id) localStorage.setItem(LS_KEY, id); else localStorage.removeItem(LS_KEY); } catch (e) { /* 忽略 */ } }
  function pickCurrent(list, prefer) {
    if (!list || !list.length) return null;
    var cand = [prefer, state.selectedId, urlPrinter(), storedId()];
    for (var i = 0; i < cand.length; i++) {
      if (!cand[i]) continue;
      var p = findById(list, cand[i]);
      if (p) return p;
    }
    return list[0];
  }
  function statusZh(st) {
    return {
      connecting: '连接中', starting: '启动中', reconnecting: '重连中', auth_failed: '访问码被拒绝',
      refused: '连不上', error: '连接异常', stopped: '未连接'
    }[st] || '';
  }
  function optionText(p) {
    return p.title + (p.name && p.model_name ? ' · ' + p.model_name : '');
  }

  /* ---------------- 顶部工具栏 / 品牌名 ---------------- */
  function renderUI() {
    var cur = state.current, list = state.list;
    var sel = $('printerSel');
    if (sel) {
      var sig = list.map(function (p) { return p.id + '|' + optionText(p); }).join('~');
      if (sig !== lastSelSig) {
        lastSelSig = sig;
        sel.innerHTML = list.map(function (p) {
          return '<option value="' + esc(p.id) + '">' + esc(optionText(p)) + '</option>';
        }).join('');
      }
      if (cur) sel.value = cur.id;
      sel.hidden = !list.length;
      var wrap = $('pselectWrap');
      if (wrap) wrap.hidden = !list.length;
    }
    var addBtn = $('addPrinterBtn');
    if (addBtn) addBtn.textContent = list.length ? '＋ 添加' : '＋ 添加打印机';
    var mgBtn = $('managePrinterBtn');
    if (mgBtn) mgBtn.hidden = !list.length;
    var bn = $('brandName'), bm = $('brandModel');
    if (bn) bn.textContent = cur ? cur.title : '局域网多3D打印机管理系统';
    if (bm) {
      var showModel = !!(cur && cur.name && cur.model_name);
      bm.hidden = !showModel;
      if (showModel) bm.textContent = cur.model_name;
    }
    document.title = (cur ? cur.title : '局域网多3D打印机管理系统') + ' · ' + opts.kind;
  }

  /* ---------------- 弹窗 ---------------- */
  function buildModal() {
    if (built) return;
    built = true;
    var mask = document.createElement('div');
    mask.id = 'pmMask';
    mask.className = 'pm-mask';
    mask.hidden = true;
    mask.innerHTML =
      '<div class="pm-dialog" role="dialog" aria-modal="true" aria-labelledby="pmTitle">' +
        '<div class="pm-head">' +
          '<h3 id="pmTitle">管理打印机</h3>' +
          '<button type="button" class="pm-x" id="pmClose" aria-label="关闭">×</button>' +
        '</div>' +
        '<div class="pm-body">' +
          '<div class="pm-demo-tip" id="pmDemoTip" hidden>演示模式：这里的打印机是模拟数据。正式运行（Windows 双击 start.bat；Linux 运行 start.sh 或系统服务）后即可在页面上添加、重命名或删除真实打印机。</div>' +
          '<div class="pm-list" id="pmList"></div>' +
          '<div class="pm-form" id="pmForm">' +
            '<h4 id="pmFormTitle">添加打印机</h4>' +
            '<div class="pm-scan" id="pmScan">' +
              '<div class="pm-scan-head">' +
                '<button type="button" class="pm-btn" id="pmScanBtn">扫描局域网</button>' +
                '<span class="pm-scan-hint" id="pmScanHint">' + SCAN_HINT + '</span>' +
              '</div>' +
              '<div class="pm-scan-list" id="pmScanList" hidden></div>' +
              '<div class="pm-scan-actions" id="pmScanActions" hidden>' +
                '<button type="button" class="pm-btn primary" id="pmScanAddBtn">添加所选</button>' +
                '<span class="pm-scan-note" id="pmScanNote"></span>' +
              '</div>' +
            '</div>' +
            '<p class="pm-tip" id="pmFormTip">扫到了但缺序列号或访问码，直接在上面对应设备下补填即可；也可以手动填写：在打印机屏幕上查看 设置 → 网络 → 仅局域网模式（页面上的 IP 与访问码），序列号在 设置 → 设备。保存后会自动连接并显示实时数据。</p>' +
            '<div class="pm-row"><label for="pmName">名称</label><input id="pmName" maxlength="24" placeholder="例如：客厅 A1（留空则显示型号）" autocomplete="off"></div>' +
            '<div class="pm-row"><label for="pmIp">IP 地址</label><input id="pmIp" placeholder="192.168.1.50" autocomplete="off" inputmode="decimal" spellcheck="false"></div>' +
            '<div class="pm-row"><label for="pmSerial">序列号</label><input id="pmSerial" placeholder="例如 03900D..." autocomplete="off" spellcheck="false"></div>' +
            '<div class="pm-row"><label for="pmCode">访问码</label><input id="pmCode" type="password" placeholder="8 位访问码（打印机屏幕上查看）" autocomplete="new-password" spellcheck="false"></div>' +
            '<div class="pm-msg" id="pmMsg" hidden></div>' +
            '<div class="pm-actions">' +
              '<button type="button" class="pm-btn ghost" id="pmTestBtn">测试连接</button>' +
              '<span class="pm-spacer"></span>' +
              '<button type="button" class="pm-btn ghost" id="pmCancelBtn" hidden>取消编辑</button>' +
              '<button type="button" class="pm-btn primary" id="pmSaveBtn">保存并连接</button>' +
            '</div>' +
          '</div>' +
        '</div>' +
      '</div>';
    document.body.appendChild(mask);
    $('pmClose').addEventListener('click', close);
    mask.addEventListener('mousedown', function (e) { if (e.target === mask && !busy) close(); });
    document.addEventListener('keydown', function (e) {
      if ((e.key === 'Escape' || e.key === 'Esc') && !mask.hidden && !busy) close();
    });
    $('pmSaveBtn').addEventListener('click', save);
    $('pmTestBtn').addEventListener('click', testConn);
    $('pmCancelBtn').addEventListener('click', function () { deleteArmId = null; renderList(); setForm('add'); });
    $('pmList').addEventListener('click', onListClick);
    $('pmScanBtn').addEventListener('click', doScan);
    $('pmScanAddBtn').addEventListener('click', addScanned);
    $('pmScanList').addEventListener('change', function (e) {
      var cb = e.target;
      if (!cb || !cb.classList || !cb.classList.contains('pm-dev-cb')) return;
      var idx = parseInt(cb.getAttribute('data-idx'), 10);
      var d = scan.devices[idx];
      if (d && !d.added) d.checked = !!cb.checked;
      updateScanActions();
    });
    $('pmScanList').addEventListener('input', function (e) {
      var el = e.target;
      if (!el || el.tagName !== 'INPUT' || el.type === 'checkbox') return;
      el.classList.remove('miss');
      var idx = parseInt(el.getAttribute('data-idx'), 10);
      var f = el.getAttribute('data-f');
      var d = scan.devices[idx];
      if (d && f) d[f] = el.value.trim();
    });
    ['pmName', 'pmIp', 'pmSerial', 'pmCode'].forEach(function (id) {
      $(id).addEventListener('keydown', function (e) {
        if (e.key === 'Enter') { e.preventDefault(); save(); }
      });
    });
  }

  /* ---------------- 局域网扫描 ---------------- */
  function scanHint(kind, text) {
    var h = $('pmScanHint');
    if (!h) return;
    h.className = 'pm-scan-hint' + (kind ? ' ' + kind : '');
    h.textContent = text || '';
  }

  function resetScan() {
    scan.token++;
    scan.loading = false;
    scan.devices = [];
    var box = $('pmScan');
    if (!box) return;
    box.hidden = !!editingId || !!state.demo;
    $('pmScanBtn').disabled = false;
    $('pmScanBtn').textContent = '扫描局域网';
    scanHint('', SCAN_HINT);
    var list = $('pmScanList');
    list.hidden = true;
    list.innerHTML = '';
    $('pmScanActions').hidden = true;
    $('pmScanNote').textContent = '';
    $('pmScanAddBtn').disabled = true;
  }

  function doScan() {
    if (scan.loading || busy || state.demo) return;
    scan.loading = true;
    var token = ++scan.token;
    var btn = $('pmScanBtn');
    btn.disabled = true;
    btn.textContent = '扫描中…';
    scanHint('', '正在扫描局域网里的拓竹打印机（约 2–5 秒）…');
    var list = $('pmScanList');
    list.hidden = true;
    list.innerHTML = '';
    $('pmScanActions').hidden = true;
    $('pmScanAddBtn').disabled = true;
    api('/api/discover')
      .then(function (res) {
        if (token !== scan.token) return;
        scan.loading = false;
        btn.disabled = !!busy;
        btn.textContent = '重新扫描';
        scan.devices = (res.devices || []).map(function (d) {
          return {
            ip: d.ip || '', model: d.model || '', model_name: d.model_name || '',
            serial: d.serial || '', name: d.name || '', access_code: d.access_code || '',
            via: d.via || '', added: !!d.added, checked: !d.added, err: ''
          };
        });
        var fresh = scan.devices.filter(function (d) { return !d.added; });
        var miss = fresh.filter(function (d) { return !d.ip || !d.serial || !d.access_code; });
        if (!scan.devices.length) {
          scanHint('warn', '扫描完成，没有发现拓竹打印机。请确认打印机已开机、与本机连在同一个 Wi-Fi / 局域网（只需要开启仅局域网模式即可），也可以在下方手动填写。');
        } else if (!fresh.length) {
          scanHint('ok', '扫描完成（用时 ' + (res.elapsed || 0) + ' 秒）：发现 ' + scan.devices.length + ' 台，都已在打印机列表里，无需重复添加。');
        } else {
          scanHint('ok', '扫描完成（用时 ' + (res.elapsed || 0) + ' 秒）：发现 ' + scan.devices.length + ' 台，已默认勾选 ' + fresh.length + ' 台'
            + (miss.length ? '；其中 ' + miss.length + ' 台缺少序列号或访问码，请在对应设备下补填后再添加。' : '，信息齐全，可直接点「添加所选」。'));
        }
        renderScan();
        if (fresh.length) {
          var first = list.querySelector('input.pm-dev-cb:not(:disabled)');
          if (first) { try { first.scrollIntoView({ block: 'nearest' }); } catch (e) { /* 忽略 */ } }
        }
      })
      .catch(function (err) {
        if (token !== scan.token) return;
        scan.loading = false;
        btn.disabled = !!busy;
        btn.textContent = '重新扫描';
        scanHint('err', '扫描失败：' + ((err && err.message) || '网络错误') + '。可以稍后重试，或在下方手动填写打印机信息。');
      });
  }

  function renderScan() {
    var list = $('pmScanList'), acts = $('pmScanActions');
    if (!scan.devices.length) {
      list.hidden = true;
      list.innerHTML = '';
      acts.hidden = true;
      updateScanActions();
      return;
    }
    list.innerHTML = scan.devices.map(function (d, i) {
      var needSerial = !d.added && !d.serial;
      var needCode = !d.added && !d.access_code;
      var showSerial = !d.added && (needSerial || !!d.err);
      var showCode = !d.added && (needCode || !!d.err);
      var fields = '';
      if (showSerial || showCode) {
        fields = '<div class="pm-dev-fields">' +
          (showSerial ? '<input type="text" data-idx="' + i + '" data-f="serial" value="' + esc(d.serial) + '" placeholder="序列号（打印机 设置 → 设备）" autocomplete="off" spellcheck="false">' : '') +
          (showCode ? '<input type="password" data-idx="' + i + '" data-f="access_code" value="' + esc(d.access_code) + '" placeholder="访问码（打印机 设置 → 网络 → 仅局域网模式）" autocomplete="new-password" spellcheck="false">' : '') +
        '</div>';
      }
      var badge = d.added ? '已添加' : (d.model_name ? '型号 ' + esc(d.model_name) : '型号待识别');
      var metaCls = 'pm-dev-meta', metaText = '';
      if (d.err) {
        metaCls += ' err';
        metaText = d.err;
      } else if (d.added) {
        metaCls += ' ok';
        metaText = '已加入打印机列表。';
      } else {
        var miss = [];
        if (!d.ip) miss.push('IP 地址');
        if (needSerial) miss.push('序列号');
        if (needCode) miss.push('访问码');
        metaText = miss.length
          ? '已发现设备，还需补填：' + miss.join('、') + '（可直接在上面输入）'
          : '信息齐全，可直接添加';
      }
      return '<div class="pm-dev' + (d.added ? ' added' : '') + '" data-idx="' + i + '">' +
        '<div class="pm-dev-top">' +
          '<label class="pm-dev-check"><input type="checkbox" class="pm-dev-cb" data-idx="' + i + '"' +
            (d.added ? ' disabled' : (d.checked ? ' checked' : '')) + '></label>' +
          '<span class="pm-dev-ip">' + esc(d.ip || '未知 IP') + '</span>' +
          (d.name ? '<span class="pm-dev-name">' + esc(d.name) + '</span>' : '') +
          '<span class="pm-dev-badge">' + badge + '</span>' +
        '</div>' + fields +
        '<div class="' + metaCls + '" data-meta="' + i + '">' + esc(metaText) + '</div>' +
      '</div>';
    }).join('');
    list.hidden = false;
    acts.hidden = false;
    updateScanActions();
  }

  function updateScanActions() {
    var btn = $('pmScanAddBtn'), note = $('pmScanNote');
    if (!btn || !note) return;
    var pick = scan.devices.filter(function (d) { return d.checked && !d.added; });
    btn.textContent = '添加所选' + (pick.length ? '（' + pick.length + ' 台）' : '');
    btn.disabled = busy || scan.loading || !pick.length;
    note.className = 'pm-scan-note';
    if (!scan.devices.length) note.textContent = '';
    else if (!scan.devices.some(function (d) { return !d.added; })) note.textContent = '扫描到的设备都已在列表里，无需重复添加。';
    else if (!pick.length) note.textContent = '请勾选要添加的设备。';
    else note.textContent = '已勾选 ' + pick.length + ' 台；缺序列号 / 访问码的补填后才会提交。';
  }

  function addScanned() {
    if (busy || scan.loading || state.demo) return;
    var pick = scan.devices.filter(function (d) { return d.checked && !d.added; });
    if (!pick.length) { updateScanActions(); return; }
    var list = $('pmScanList');
    var firstBad = null, badCount = 0;
    pick.forEach(function (d) {
      var idx = scan.devices.indexOf(d);
      ['serial', 'access_code'].forEach(function (f) {
        var inp = list.querySelector('input[data-idx="' + idx + '"][data-f="' + f + '"]');
        if (inp) {
          d[f] = inp.value.trim();
          inp.classList.remove('miss');
          if (!d[f]) {
            inp.classList.add('miss');
            if (!firstBad) firstBad = inp;
          }
        }
      });
      var miss = [];
      if (!d.ip) miss.push('IP 地址');
      if (!d.serial) miss.push('序列号');
      if (!d.access_code) miss.push('访问码');
      var meta = list.querySelector('[data-meta="' + idx + '"]');
      if (miss.length) {
        badCount++;
        if (meta) { meta.className = 'pm-dev-meta err'; meta.textContent = '请补填：' + miss.join('、'); }
      } else if (meta && !d.err) {
        meta.className = 'pm-dev-meta';
        meta.textContent = '信息齐全，准备添加…';
      }
    });
    if (firstBad) {
      scanHint('err', '有 ' + badCount + ' 台设备还缺序列号或访问码（已用红框标出），补全后再点「添加所选」；也可以取消勾选跳过它。');
      try { firstBad.focus(); } catch (e) { /* 忽略 */ }
      return;
    }

    setBusy(true, '添加中…');
    var added = 0, failed = 0, firstId = null;
    var chain = Promise.resolve();
    pick.forEach(function (d) {
      chain = chain.then(function () {
        var idx = scan.devices.indexOf(d);
        var meta = list.querySelector('[data-meta="' + idx + '"]');
        if (meta) { meta.className = 'pm-dev-meta'; meta.textContent = '正在连接并添加…'; }
        return api('/api/printers', { method: 'POST', body: { name: '', ip: d.ip, serial: d.serial, access_code: d.access_code } })
          .then(function (res) {
            state.list = res.printers || state.list;
            state.loaded = true;
            d.added = true;
            d.checked = false;
            d.err = '';
            added++;
            if (!firstId && res.printer && res.printer.id) firstId = res.printer.id;
          })
          .catch(function (err) {
            failed++;
            d.err = '添加失败：' + ((err && err.message) || '未知错误');
          });
      });
    });
    chain.then(function () {
      setBusy(false);
      if (firstId) {
        state.selectedId = firstId;
        remember(firstId);
        state.current = pickCurrent(state.list, firstId);
      }
      lastSelSig = '';
      renderUI();
      renderList();
      renderScan();
      if (added) {
        scanHint(failed ? 'warn' : 'ok', '已添加 ' + added + ' 台' + (failed ? '，' + failed + ' 台失败（原因见对应设备下方，可修改后重试）' : '') + '，正在后台连接打印机。');
        fire(state.current, { select: true });
      } else {
        scanHint('err', '添加失败：' + (pick[0] && pick[0].err ? pick[0].err.replace(/^添加失败：/, '') : '请检查填写的信息') + '。');
      }
    });
  }

  function renderList() {
    var box = $('pmList');
    if (!state.list.length) {
      box.innerHTML = '<div class="pm-empty">还没有打印机' + (state.demo ? '' : '，填写下面的信息即可添加第一台') + '。</div>';
      return;
    }
    box.innerHTML = state.list.map(function (p) {
      var chip = '';
      if (p.name && p.model_name) chip = '<span class="bm-model-chip">' + esc(p.model_name) + '</span>';
      else if (!p.model_name) chip = '<span class="bm-model-chip muted">型号待识别</span>';
      var sub = esc(p.ip) + ' · ' + esc(p.serial);
      if (!p.connected && p.status && p.status !== 'connected') {
        var zh = statusZh(p.status);
        if (zh) sub += ' · ' + esc(zh);
      }
      var rowActs = '', confirm = '';
      if (!state.demo) {
        if (deleteArmId === p.id) {
          confirm = '<div class="pm-delconfirm">' +
            '<label class="pm-check"><input type="checkbox" id="pmPurge"> 同时删除它的历史温度数据</label>' +
            '<button type="button" class="pm-btn danger" data-act="del-confirm" data-id="' + esc(p.id) + '">确认删除</button>' +
            '<button type="button" class="pm-btn ghost" data-act="del-cancel">取消</button>' +
          '</div>';
        } else {
          rowActs = '<div class="pm-item-acts">' +
            '<button type="button" class="pm-btn ghost" data-act="edit" data-id="' + esc(p.id) + '">编辑</button>' +
            '<button type="button" class="pm-btn ghost danger-text" data-act="del" data-id="' + esc(p.id) + '">删除</button>' +
          '</div>';
        }
      }
      return '<div class="pm-item">' +
        '<div class="pm-item-row">' +
          '<div class="pm-item-main">' +
            '<div class="pm-item-name">' + esc(p.title) + chip + '</div>' +
            '<div class="pm-item-sub">' + sub + '</div>' +
          '</div>' + rowActs +
        '</div>' + confirm +
      '</div>';
    }).join('');
  }

  function setForm(mode, p) {
    editingId = (mode === 'edit' && p) ? p.id : null;
    var model = p && p.model_name;
    $('pmFormTitle').textContent = editingId ? ('编辑打印机：' + (p ? p.title : '')) : '添加打印机';
    $('pmName').value = editingId ? (p.name || '') : '';
    $('pmName').placeholder = model ? ('例如：客厅 ' + model + '（留空则显示型号）') : '例如：客厅 A1（留空则显示型号）';
    $('pmIp').value = editingId ? (p.ip || '') : '';
    $('pmSerial').value = editingId ? (p.serial || '') : '';
    $('pmCode').value = '';
    $('pmCode').placeholder = editingId ? '留空 = 保持原访问码' : '8 位访问码（打印机屏幕上查看）';
    $('pmSaveBtn').textContent = editingId ? '保存修改' : '保存并连接';
    $('pmCancelBtn').hidden = !editingId;
    $('pmMsg').hidden = true;
    $('pmMsg').className = 'pm-msg';
    resetScan();
  }

  function showMsg(kind, text) {
    var el = $('pmMsg');
    el.hidden = false;
    el.className = 'pm-msg' + (kind ? ' ' + kind : '');
    el.textContent = text || '';
  }

  function setBusy(on, label) {
    busy = !!on;
    var sv = $('pmSaveBtn'), ts = $('pmTestBtn');
    if (sv) {
      sv.disabled = !!on;
      if (on) sv.textContent = label || '处理中…';
      else sv.textContent = editingId ? '保存修改' : '保存并连接';
    }
    if (ts) ts.disabled = !!on;
    var sb = $('pmScanBtn');
    if (sb) {
      sb.disabled = !!on || scan.loading;
      sb.textContent = scan.loading ? '扫描中…' : (scan.devices.length ? '重新扫描' : '扫描局域网');
    }
    if ($('pmScanAddBtn')) updateScanActions();
  }

  function open(mode) {
    buildModal();
    if (!state.loaded) return;
    deleteArmId = null;
    $('pmDemoTip').hidden = !state.demo;
    $('pmForm').hidden = !!state.demo;
    $('pmTitle').textContent = state.list.length ? '管理打印机' : '添加打印机';
    setForm('add');
    renderList();
    $('pmMask').hidden = false;
    document.documentElement.style.overflow = 'hidden';
    setTimeout(function () {
      if (state.demo) return;
      var el = $('pmIp');
      if (el) el.focus();
    }, 30);
  }

  function close() {
    var m = $('pmMask');
    if (m) m.hidden = true;
    document.documentElement.style.overflow = '';
    deleteArmId = null;
    editingId = null;
    busy = false;
    scan.token++;
    scan.loading = false;
  }

  function collect() {
    return {
      name: $('pmName').value.trim(),
      ip: $('pmIp').value.trim(),
      serial: $('pmSerial').value.trim(),
      access_code: $('pmCode').value.trim()
    };
  }

  function onListClick(e) {
    var btn = e.target.closest('button[data-act]');
    if (!btn || busy) return;
    var act = btn.getAttribute('data-act');
    var id = btn.getAttribute('data-id');
    if (act === 'edit') {
      var p = findById(state.list, id);
      if (!p) return;
      deleteArmId = null;
      renderList();
      setForm('edit', p);
      $('pmName').focus();
    } else if (act === 'del') {
      deleteArmId = id;
      renderList();
    } else if (act === 'del-cancel') {
      deleteArmId = null;
      renderList();
    } else if (act === 'del-confirm') {
      var pg = $('pmPurge');
      doDelete(id, !!(pg && pg.checked));
    }
  }

  function save() {
    if (busy || state.demo) return;
    var editing = editingId;
    var data = collect();
    if (editing) data.id = editing;
    setBusy(true, editing ? '保存中…' : '正在连接…');
    api(editing ? '/api/printers/' + encodeURIComponent(editing) : '/api/printers',
        { method: editing ? 'PUT' : 'POST', body: data })
      .then(function (res) {
        state.list = res.printers || [];
        // 编辑保持当前选中不变；新增则自动切到新添加的打印机
        var sel = editing ? (state.current ? state.current.id : editing)
                          : ((res.printer && res.printer.id) || state.selectedId);
        state.selectedId = sel;
        remember(sel);
        state.current = pickCurrent(state.list, sel);
        state.loaded = true;
        deleteArmId = null;
        setBusy(false);
        renderUI();
        close();
        fire(state.current, { select: true });
      })
      .catch(function (err) {
        setBusy(false);
        showMsg('err', err.message || '保存失败');
      });
  }

  function testConn() {
    if (busy || state.demo) return;
    var data = collect();
    if (editingId) data.id = editingId;
    setBusy(true);
    showMsg('info', '正在测试连接（最多约 12 秒）…');
    api('/api/printers/test', { method: 'POST', body: data })
      .then(function (res) {
        setBusy(false);
        if (res && res.ok) {
          var extra = '';
          if (res.nozzle !== null && res.nozzle !== undefined) extra += ' · 喷头 ' + Number(res.nozzle).toFixed(1) + ' ℃';
          if (res.bed !== null && res.bed !== undefined) extra += ' / 热床 ' + Number(res.bed).toFixed(1) + ' ℃';
          showMsg('ok', (res.message || '连接成功') + extra);
          if (res.model_name && !$('pmName').value.trim()) {
            $('pmName').placeholder = '例如：客厅 ' + res.model_name + '（留空则显示型号）';
          }
        } else {
          showMsg('err', (res && res.message) || '连接失败');
        }
      })
      .catch(function (err) {
        setBusy(false);
        showMsg('err', err.message || '测试失败');
      });
  }

  function doDelete(id, purge) {
    if (busy) return;
    setBusy(true, '删除中…');
    api('/api/printers/' + encodeURIComponent(id) + (purge ? '?purge=1' : ''), { method: 'DELETE' })
      .then(function (res) {
        state.list = res.printers || [];
        deleteArmId = null;
        var prefer = (state.current && state.current.id !== id) ? state.current.id : null;
        state.current = pickCurrent(state.list, prefer);
        state.selectedId = state.current ? state.current.id : null;
        remember(state.selectedId);
        if (editingId === id) setForm('add');
        setBusy(false);
        renderUI();
        renderList();
        fire(state.current, { select: true });
      })
      .catch(function (err) {
        setBusy(false);
        showMsg('err', err.message || '删除失败');
      });
  }

  function fire(p, meta) {
    if (typeof opts.onChange !== 'function') return;
    try { opts.onChange(p, meta || {}); } catch (e) { if (window.console) console.error(e); }
  }

  /* ---------------- 加载 / 同步 / 绑定 ---------------- */
  function load(preferId) {
    return api('/api/printers').then(function (d) {
      state.list = d.printers || [];
      state.demo = !!d.demo;
      state.current = pickCurrent(state.list, preferId || state.selectedId);
      state.selectedId = state.current ? state.current.id : null;
      state.loaded = true;
      if (state.selectedId) remember(state.selectedId);
      lastSelSig = '';
      renderUI();
      return state.current;
    });
  }

  function reload() {
    var keep = state.current ? state.current.id : null;
    return load(keep).then(function (cur) {
      renderUI();
      if (built && !$('pmMask').hidden) renderList();
      fire(cur, { select: true });
      return cur;
    }).catch(function () { /* 下次轮询再试 */ });
  }

  function sync(snap) {
    if (!snap || !snap.printer_id) return;
    var cur = state.current;
    if (!cur || cur.id !== snap.printer_id) return;
    var changed = false;
    ['title', 'name', 'model_name', 'model_code', 'status', 'connected'].forEach(function (k) {
      if (snap[k] !== undefined && cur[k] !== snap[k]) { cur[k] = snap[k]; changed = true; }
    });
    if (changed) renderUI();
  }

  function bindBar() {
    var sel = $('printerSel');
    if (sel) sel.addEventListener('change', function () {
      var p = findById(state.list, sel.value);
      state.current = p || null;
      state.selectedId = p ? p.id : null;
      remember(state.selectedId);
      lastSelSig = '';
      renderUI();
      fire(state.current, { select: true });
    });
    var add = $('addPrinterBtn');
    if (add) add.addEventListener('click', function () { open('add'); });
    var mg = $('managePrinterBtn');
    if (mg) mg.addEventListener('click', function () { open('manage'); });
  }

  function init(o) {
    opts.kind = (o && o.kind) || '温度计';
    opts.onChange = (o && o.onChange) || null;
    injectCss();
    buildModal();
    bindBar();
    load().then(function (cur) {
      fire(cur, { init: true, select: true });
    }).catch(function () {
      fire(null, { init: true, select: true, error: true });
    });
  }

  window.BambuPrinters = {
    init: init,
    open: open,
    reload: reload,
    sync: sync,
    current: function () { return state.current; },
    list: function () { return state.list.slice(); }
  };
})();
