/* Run before the first paint, even when the Telegram script is still loading. */
window.DaruvTheme = (function () {
  'use strict';
  const root = document.documentElement;
  const key = 'daruv:theme';
  const modes = ['auto', 'light', 'dark'];
  const device = window.matchMedia?.('(prefers-color-scheme: dark)');
  const meta = document.querySelector('meta[name="theme-color"]');
  let mode = 'auto';
  let telegram = null;
  let previous = '';
  function read() {
    try {
      const saved = localStorage.getItem(key);
      mode = modes.includes(saved) ? saved : 'auto';
    } catch {}
  }
  function resolve() {
    if (mode !== 'auto') return mode;
    if (telegram?.initData && ['light', 'dark'].includes(telegram.colorScheme)) return telegram.colorScheme;
    return device?.matches ? 'dark' : 'light';
  }
  function apply(force = false) {
    const scheme = resolve();
    const color = scheme === 'dark' ? '#09090c' : '#fff4fa';
    root.dataset.theme = scheme;
    root.dataset.appearance = mode;
    meta?.setAttribute('content', color);
    const options = document.getElementById('appearance');
    if (options) {
      options.style.setProperty('--choice', modes.indexOf(mode));
      for (const button of options.querySelectorAll('[data-mode]')) {
        button.setAttribute('aria-pressed', String(button.dataset.mode === mode));
      }
    }
    if (telegram && (force || previous !== color)) {
      for (const [method, version] of [['setHeaderColor', '6.9'], ['setBackgroundColor', '6.1'], ['setBottomBarColor', '7.10']]) {
        try {
          if (!telegram.isVersionAtLeast || telegram.isVersionAtLeast(version)) telegram[method]?.(color);
        } catch {}
      }
      previous = color;
    }
  }
  function choose(next) {
    if (!modes.includes(next) || next === mode) return;
    mode = next;
    try { localStorage.setItem(key, next); } catch {}
    apply(true);
    try { telegram?.HapticFeedback?.selectionChanged(); } catch {}
  }
  function sync() { read(); apply(true); }
  function connect(tg) {
    telegram = tg;
    try { telegram?.onEvent?.('themeChanged', () => apply(true)); } catch {}
    document.getElementById('appearance')?.addEventListener('click', event => {
      const target = event.target.closest('[data-mode]');
      if (target) choose(target.dataset.mode);
    });
    apply(true);
  }
  sync();
  if (device?.addEventListener) device.addEventListener('change', () => apply());
  else device?.addListener?.(() => apply());
  window.addEventListener('pageshow', event => { if (event.persisted) sync(); });
  window.addEventListener('storage', event => { if (event.key === key || event.key === null) sync(); });
  return {connect, choose, get mode() { return mode; }, get scheme() { return resolve(); }};
})();
