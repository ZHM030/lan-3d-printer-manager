/*!
 * 局域网多3D打印机管理系统 · 登录页脚本
 *  - 读取 /api/auth/status：已设置密码 → 显示密码框；尚未设置密码 → 只显示「进入系统（无需密码）」
 *  - 登录成功：尚未设置密码时先去 /account?setup=1 引导设置访问密码；已设置密码则回到 next 指定的页面
 *  - 登录失败 / 次数过多按后端返回的中文提示就地显示；主题切换由 theme.js 负责
 */
(function () {
  'use strict';

  function $(id) { return document.getElementById(id); }

  var state = null;
  var busy = false;

  function nextUrl() {
    var raw = '';
    try { raw = new URLSearchParams(location.search).get('next') || '/'; } catch (e) { raw = '/'; }
    if (raw.charAt(0) !== '/' || raw.charAt(1) === '/' || raw.charAt(1) === '\\') return '/';
    if (raw.indexOf('/login') === 0) return '/';
    return raw;
  }

  function setMsg(text) {
    var box = $('statusMsg');
    if (!text) { box.hidden = true; box.textContent = ''; return; }
    box.textContent = text;
    box.hidden = false;
  }

  function setLoginMsg(text) {
    var box = $('loginMsg');
    if (!text) { box.hidden = true; box.textContent = ''; return; }
    box.textContent = text;
    box.hidden = false;
  }

  function applyState(d) {
    state = d || {};
    var set = !!state.password_set;
    $('authLoading').hidden = true;
    setMsg('');
    $('retryBtn').hidden = true;
    $('authDemo').hidden = !state.demo;
    $('firstNotice').hidden = set;
    $('pwField').hidden = !set;
    $('loginBtn').textContent = set ? '登录' : '进入系统（无需密码）';
    $('loginHint').hidden = !set;
    $('loginHint').textContent = '登录状态会保留 ' + (state.ttl_days || 7) + ' 天；在「账户」页可以修改密码或退出登录。';
    $('loginForm').hidden = false;
    setLoginMsg('');
    if (!set) $('loginPassword').value = '';
    setTimeout(function () {
      if (set) $('loginPassword').focus();
      else $('loginBtn').focus();
    }, 30);
  }

  function load() {
    $('loginForm').hidden = true;
    $('retryBtn').hidden = true;
    $('authLoading').hidden = false;
    setMsg('');
    fetch('/api/auth/status', { cache: 'no-store' }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) {
        if (!r.ok) throw new Error((d && d.error) || ('HTTP ' + r.status));
        return d;
      });
    }).then(function (d) {
      if (d && d.authenticated) {            // 已经登录：直接去目标页（正常由后端 302 处理，这里兜底）
        location.replace(nextUrl());
        return;
      }
      applyState(d);
    }).catch(function () {
      $('authLoading').hidden = true;
      $('retryBtn').hidden = false;
      setMsg('连接不到本地服务，请确认主机上的程序正在运行，然后重试。');
    });
  }

  function submit(ev) {
    ev.preventDefault();
    if (busy || !state) return;
    var set = !!state.password_set;
    var pw = $('loginPassword').value;
    if (set && !pw) {
      setLoginMsg('请输入访问密码');
      $('loginPassword').focus();
      return;
    }
    busy = true;
    var btn = $('loginBtn');
    var label = btn.textContent;
    btn.disabled = true;
    btn.textContent = set ? '登录中…' : '正在进入…';
    $('loginPassword').disabled = true;
    setLoginMsg('');
    fetch('/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ password: pw }),
      cache: 'no-store'
    }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) {
        if (!r.ok) {
          var e = new Error((d && d.error) || ('登录失败（HTTP ' + r.status + '）'));
          e.code = d && d.code;
          throw e;
        }
        return d;
      });
    }).then(function (d) {
      if (d && d.password_set) location.replace(nextUrl());
      else location.replace('/account?setup=1');    // 首次免密登录：先去账户页设置访问密码
    }).catch(function (err) {
      setLoginMsg((err && err.message) || '登录失败，请重试');
      busy = false;
      btn.disabled = false;
      btn.textContent = label;
      $('loginPassword').disabled = false;
      if (set) { $('loginPassword').focus(); $('loginPassword').select(); }
    });
  }

  function wire() {
    $('loginForm').addEventListener('submit', submit);
    $('retryBtn').addEventListener('click', load);
    $('loginPassword').addEventListener('input', function () { setLoginMsg(''); });
    $('pwEye').addEventListener('click', function () {
      var inp = $('loginPassword');
      var show = inp.type === 'password';
      inp.type = show ? 'text' : 'password';
      this.textContent = show ? '隐藏' : '显示';
      this.setAttribute('aria-label', show ? '隐藏密码' : '显示密码');
      inp.focus();
    });
    load();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', wire);
  else wire();
})();
