/*!
 * 局域网多3D打印机管理系统 · 登录状态兜底
 * 页面本身未登录访问由后端 302 到登录页；本脚本只处理「页面开着时登录过期」：
 * 接口返回 401（code: login_required）就跳回登录页，登录后回到当前页面。
 * 需在页面其它业务脚本之前加载（<head> 中 theme.js 之后）。
 */
(function () {
  'use strict';
  if (window.__bambuAuthWrapped || typeof window.fetch !== 'function') return;
  window.__bambuAuthWrapped = true;

  var origFetch = window.fetch.bind(window);
  var redirecting = false;

  function toLogin() {
    if (redirecting) return;
    if (location.pathname === '/login' || location.pathname === '/login.html') return;
    redirecting = true;
    var next = location.pathname + location.search;
    location.replace('/login?next=' + encodeURIComponent(next));
  }

  window.fetch = function (input, init) {
    var url = '';
    if (typeof input === 'string') url = input;
    else if (input && typeof input.url === 'string') url = input.url;
    var isAuthApi = url.indexOf('/api/auth/') !== -1;
    return origFetch(input, init).then(function (res) {
      if (res.status === 401 && !isAuthApi && url.indexOf('/api/') !== -1) {
        // clone 后读 JSON，避免消费业务代码还要读取的响应体；非 JSON（如下载）不处理
        res.clone().json().then(function (d) {
          if (d && d.code === 'login_required') toLogin();
        }).catch(function () { /* 忽略 */ });
      }
      return res;
    });
  };
})();
