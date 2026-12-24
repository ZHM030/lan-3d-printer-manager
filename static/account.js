/*!
 * 局域网多3D打印机管理系统 · 账户页脚本
 *  - 读取 /api/auth/status：显示是否已设置访问密码
 *  - 设置密码（尚未设置时无需原密码）/ 修改密码（需要原密码）→ POST /api/auth/password
 *  - 退出登录 → POST /api/auth/logout 后回到登录页
 *  - 未登录（401 login_required）时跳转登录页；主题切换由 theme.js 负责
 */
(function () {
  'use strict';

  function $(id) { return document.getElementById(id); }

  var state = null;
  var busy = false;

  function p2(n) { return n < 10 ? '0' + n : '' + n; }
  function tickClock() {
    var d = new Date();
    var el = $('clock');
    if (el) el.textContent = p2(d.getHours()) + ':' + p2(d.getMinutes()) + ':' + p2(d.getSeconds());
  }

  function setMsg(id, text, ok) {
    var box = $(id);
    if (!text) { box.hidden = true; box.textContent = ''; return; }
    box.textContent = text;
    box.className = 'auth-msg' + (ok ? ' ok' : '');
    box.hidden = false;
  }

  function toLogin() {
    location.replace('/login?next=' + encodeURIComponent('/account'));
  }

  function clearPwInputs() {
    ['oldPw', 'newPw', 'newPw2'].forEach(function (id) {
      var el = $(id);
      el.value = '';
      el.type = 'password';
      var eye = document.querySelector('[data-eye="' + id + '"]');
      if (eye) { eye.textContent = '显示'; eye.setAttribute('aria-label', '显示密码'); }
    });
  }

  function render() {
    var set = !!(state && state.password_set);
    var min = (state && state.min_password) || 6;
    $('pwState').hidden = true;
    $('pwForm').hidden = false;
    $('pwBadge').textContent = set ? '已设置' : '尚未设置';
    $('pwBadge').className = 'acc-badge ' + (set ? 'ok' : 'warn');
    var desc = set
      ? '访问密码已设置。修改密码需要先输入原密码；修改后其他设备上的登录会全部失效，当前浏览器保持登录。'
      : '当前还没有设置访问密码，首次登录无需密码。设置后，下次打开本系统需要输入密码才能进入；建议使用 8 位以上的字母、数字组合。';
    if (state && state.demo) desc += ' 演示模式下密码只保存在本次运行的内存中，重启后失效。';
    $('pwDesc').textContent = desc;
    $('setupBanner').hidden = set;
    $('oldField').hidden = !set;
    $('pwSubmit').textContent = set ? '修改密码' : '设置密码';
    $('newPw').placeholder = set ? '至少 ' + min + ' 个字符' : '至少 ' + min + ' 个字符（建议 8 位以上）';
    // 地址栏去掉 ?setup=1，刷新时保持干净
    if (location.search && window.history && history.replaceState) {
      try { history.replaceState(null, '', '/account'); } catch (e) { /* 忽略 */ }
    }
    if (!set) setTimeout(function () { $('newPw').focus(); }, 30);
  }

  function load() {
    fetch('/api/auth/status', { cache: 'no-store' }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) { return d; });
    }).then(function (d) {
      if (!d || !d.authenticated) { toLogin(); return; }
      state = d;
      render();
    }).catch(function () {
      $('pwState').textContent = '读取登录状态失败，请检查本地服务后刷新页面重试。';
    });
  }

  function submit(ev) {
    ev.preventDefault();
    if (busy || !state) return;
    var set = !!(state && state.password_set);
    var min = state.min_password || 6;
    var max = state.max_password || 128;
    var oldPw = $('oldPw').value;
    var newPw = $('newPw').value;
    var newPw2 = $('newPw2').value;
    setMsg('pwMsg', '');
    if (set && !oldPw) { setMsg('pwMsg', '请输入原密码'); $('oldPw').focus(); return; }
    if (newPw.length < min) { setMsg('pwMsg', '新密码至少需要 ' + min + ' 个字符'); $('newPw').focus(); return; }
    if (newPw.length > max) { setMsg('pwMsg', '新密码不能超过 ' + max + ' 个字符'); $('newPw').focus(); return; }
    if (!newPw.trim()) { setMsg('pwMsg', '新密码不能全是空格'); $('newPw').focus(); return; }
    if (newPw !== newPw2) { setMsg('pwMsg', '两次输入的新密码不一致'); $('newPw2').focus(); return; }
    if (set && oldPw === newPw) { setMsg('pwMsg', '新密码不能与原密码相同'); $('newPw').focus(); return; }

    busy = true;
    var btn = $('pwSubmit');
    var label = btn.textContent;
    btn.disabled = true;
    btn.textContent = set ? '保存中…' : '设置中…';
    fetch('/api/auth/password', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ old_password: oldPw, new_password: newPw }),
      cache: 'no-store'
    }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) {
        if (!r.ok) {
          var e = new Error((d && d.error) || ('保存失败（HTTP ' + r.status + '）'));
          e.status = r.status;
          e.code = d && d.code;
          throw e;
        }
        return d;
      });
    }).then(function (d) {
      busy = false;
      btn.disabled = false;
      btn.textContent = label;
      clearPwInputs();
      state.password_set = true;
      state.updated = d && d.updated;
      var was = set;
      render();
      setMsg('pwMsg', was ? '密码已修改，其他设备上的登录已失效，请使用新密码重新登录。' : '访问密码已设置，下次打开系统需要输入密码登录。', true);
      $('pwSubmit').textContent = '修改密码';
    }).catch(function (err) {
      busy = false;
      btn.disabled = false;
      btn.textContent = label;
      if (err && err.code === 'login_required') { toLogin(); return; }
      setMsg('pwMsg', (err && err.message) || '保存失败，请重试');
    });
  }

  function logout() {
    if (busy) return;
    busy = true;
    var btn = $('logoutBtn');
    btn.disabled = true;
    btn.textContent = '正在退出…';
    setMsg('logoutMsg', '');
    fetch('/api/auth/logout', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}', cache: 'no-store' })
      .then(function (r) {
        if (!r.ok) throw new Error('退出失败（HTTP ' + r.status + '）');
        location.replace('/login');
      })
      .catch(function (err) {
        busy = false;
        btn.disabled = false;
        btn.textContent = '退出登录';
        setMsg('logoutMsg', (err && err.message) || '退出失败，请检查本地服务后重试');
      });
  }

  function wire() {
    $('pwForm').addEventListener('submit', submit);
    $('pwForm').addEventListener('input', function () { setMsg('pwMsg', ''); });
    $('logoutBtn').addEventListener('click', logout);
    var eyes = document.querySelectorAll('[data-eye]');
    for (var i = 0; i < eyes.length; i++) {
      eyes[i].addEventListener('click', function () {
        var inp = $(this.getAttribute('data-eye'));
        var show = inp.type === 'password';
        inp.type = show ? 'text' : 'password';
        this.textContent = show ? '隐藏' : '显示';
        this.setAttribute('aria-label', show ? '隐藏密码' : '显示密码');
        inp.focus();
      });
    }
    tickClock();
    setInterval(tickClock, 1000);
    load();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', wire);
  else wire();
})();
