'use strict';

// Site-local appearance; never saved in or uploaded with a project's board.
(() => {
  const storageKey = 'dm-board.theme.v1';
  const systemTheme = window.matchMedia('(prefers-color-scheme: dark)');
  const valid = value => value === 'light' || value === 'dark' || value === 'system';
  let selected = 'system';
  try {
    const stored = localStorage.getItem(storageKey);
    if (valid(stored)) selected = stored;
  } catch { /* Storage may be unavailable; keep following the OS. */ }

  function apply() {
    const resolved = selected === 'system' ? (systemTheme.matches ? 'dark' : 'light') : selected;
    document.documentElement.dataset.boardTheme = resolved;
  }

  apply();
  systemTheme.addEventListener('change', () => { if (selected === 'system') apply(); });
  document.addEventListener('DOMContentLoaded', () => {
    const control = document.getElementById('board-theme');
    control.value = selected;
    control.addEventListener('change', () => {
      if (!valid(control.value)) return;
      selected = control.value;
      apply();
      try { localStorage.setItem(storageKey, selected); }
      catch { /* A private or restricted browser can still switch this tab. */ }
    });
  });
})();
