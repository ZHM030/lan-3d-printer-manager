/*!
 * 拓竹温度计 · 主题（亮色 = 拓竹白底 + 浅绿；暗色 = 原深色）
 * 在 <head> 同步加载：先把 data-theme 写到 <html> 上，避免刷新闪烁；
 * 提供 window.BambuTheme 给页面图表取色，并派发 bambu-theme-change 事件。
 */
(function () {
  'use strict';

  var KEY = 'bambu-thermo.theme';
  var DEFAULT_THEME = 'light';          // 新用户默认使用亮色主题；切到暗色后会记住

  function stored() {
    try {
      var v = localStorage.getItem(KEY);
      return (v === 'light' || v === 'dark') ? v : '';
    } catch (e) { return ''; }
  }
  function current() {
    return document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
  }
  function isLight() { return current() === 'light'; }

  function updateToggles() {
    var light = isLight();
    var list = document.querySelectorAll('#themeToggle, [data-theme-toggle]');
    for (var i = 0; i < list.length; i++) {
      var b = list[i];
      b.textContent = light ? '暗色' : '亮色';
      b.title = light ? '切换到暗色主题' : '切换到亮色主题';
      b.setAttribute('aria-label', b.title);
      b.setAttribute('aria-pressed', light ? 'true' : 'false');
    }
  }

  function apply(theme, persist) {
    var t = theme === 'dark' ? 'dark' : 'light';
    document.documentElement.setAttribute('data-theme', t);
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', t === 'light' ? '#f7fbf8' : '#0a0e14');
    if (persist) {
      try { localStorage.setItem(KEY, t); } catch (e) { /* 忽略 */ }
    }
    updateToggles();
    return t;
  }

  function set(theme) {
    var prev = current();
    var t = apply(theme, true);
    if (t !== prev) {
      try {
        window.dispatchEvent(new CustomEvent('bambu-theme-change', { detail: { theme: t } }));
      } catch (e) { /* 忽略 */ }
    }
    return t;
  }
  function toggle() { return set(isLight() ? 'dark' : 'light'); }

  function chartColors() {
    var light = isLight();
    if (light) {
      return {
        light: true,
        hot: '#dd641a', cool: '#0b86cf',
        legend: '#4f6457', axis: '#6c8073',
        axisLine: 'rgba(22,70,42,.16)', gridLine: 'rgba(22,70,42,.09)',
        tooltipBg: 'rgba(255,255,255,.98)', tooltipBorder: 'rgba(16,70,38,.16)',
        tooltipText: '#17261c', tooltipSub: '#5d7164', tooltipVal: '#3f5648',
        tooltipSep: 'rgba(16,70,38,.10)', pointer: 'rgba(16,70,38,.30)',
        pointerSoft: 'rgba(16,70,38,.06)',
        nozzleArea: ['rgba(221,100,26,.18)', 'rgba(221,100,26,.03)', 'rgba(221,100,26,0)'],
        segOngoing: 'rgba(0,174,66,.14)', segDone: 'rgba(84,130,104,.10)',
        segLabelOngoing: '#007a2f', segLabelDone: '#5b7365',
        segText: '#446454', idleBar: 'rgba(20,70,40,.13)'
      };
    }
    return {
      light: false,
      hot: '#ff8a3d', cool: '#3fb8ff',
      legend: '#9aa7b6', axis: '#75828f',
      axisLine: 'rgba(255,255,255,.12)', gridLine: 'rgba(255,255,255,.06)',
      tooltipBg: 'rgba(15,21,30,.96)', tooltipBorder: 'rgba(255,255,255,.12)',
      tooltipText: '#e8eef5', tooltipSub: '#8d9aa9', tooltipVal: '#a9b5c3',
      tooltipSep: 'rgba(255,255,255,.10)', pointer: 'rgba(255,255,255,.28)',
      pointerSoft: 'rgba(255,255,255,.05)',
      nozzleArea: ['rgba(255,138,61,.22)', 'rgba(255,138,61,.03)', 'rgba(255,138,61,0)'],
      segOngoing: 'rgba(255,138,61,.10)', segDone: 'rgba(150,180,220,.085)',
      segLabelOngoing: 'rgba(255,178,122,.85)', segLabelDone: 'rgba(160,185,215,.72)',
      segText: '#9db4d0', idleBar: 'rgba(255,255,255,.14)'
    };
  }

  // 尽早写入属性（此脚本在 <head> 同步执行）
  apply(stored() || DEFAULT_THEME, false);

  function wire() {
    var btns = document.querySelectorAll('#themeToggle, [data-theme-toggle]');
    for (var i = 0; i < btns.length; i++) {
      if (btns[i].__btThemeWired) continue;
      btns[i].__btThemeWired = true;
      btns[i].addEventListener('click', function () { toggle(); });
    }
    updateToggles();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', wire);
  else wire();

  window.BambuTheme = {
    KEY: KEY,
    get: current,
    isLight: isLight,
    set: set,
    toggle: toggle,
    apply: apply,
    chartColors: chartColors,
    updateToggles: updateToggles
  };
})();
