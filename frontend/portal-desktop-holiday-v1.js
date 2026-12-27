/* Presentation only. No account data, navigation or session changes. */
(() => {
  "use strict";
  const config = document.querySelector('meta[name="wokker-desktop-holiday"]');
  if (location.pathname !== "/" || !config) return;
  const root = document.documentElement;
  const desktop = matchMedia("(min-width: 850px) and (hover: hover) and (pointer: fine)");
  const lease = 65_000;
  const refreshAfter = 45_000;
  let anchor = 0, serverNow = 0, begins = 0, ends = 0;
  let timer = 0, pending = false;

  function apply(now, start, stop) {
    const valid = Number.isSafeInteger(now) && now > 0 && Number.isSafeInteger(start) && start > 0
      && (stop === 0 || (Number.isSafeInteger(stop) && stop > start));
    serverNow = valid ? now : 0;
    begins = valid ? start : 0;
    ends = valid ? stop : 0;
    anchor = performance.now();
    sync();
  }
  function sync() {
    clearTimeout(timer);
    const elapsed = Math.max(0, performance.now() - anchor);
    const now = serverNow + elapsed;
    const active = desktop.matches && serverNow > 0 && elapsed < lease && now >= begins && (!ends || now < ends);
    root.classList.toggle("desktop-holiday", active);
    root.classList.toggle("desktop-holiday-foreground", active && !document.hidden);
    const next = Math.min(lease - elapsed, begins > now ? begins - now : Infinity, ends > now ? ends - now : Infinity);
    if (desktop.matches && serverNow && next > 0 && (!ends || now < ends)) timer = setTimeout(sync, Math.ceil(next) + 1);
  }
  async function refresh() {
    if (!desktop.matches || document.hidden || pending) return;
    pending = true;
    try {
      const response = await fetch("/api/portal/desktop/vitrine", {credentials: "same-origin", cache: "no-store"});
      if (!response.ok) return;
      const data = await response.json();
      const window = data.window;
      if (Array.isArray(window) && window.length === 2) apply(data.serverNowMs, window[0], window[1] ?? 0);
      else apply(0, 0, 0);
    } catch {
      // The last policy's short lease expires naturally when offline.
    } finally {
      pending = false;
    }
  }

  apply(...config.content.split(",").map(Number));
  desktop.addEventListener("change", () => { sync(); if (desktop.matches) void refresh(); });
  document.addEventListener("visibilitychange", () => { sync(); void refresh(); });
  window.addEventListener("pageshow", (event) => { if (event.persisted) void refresh(); });
  setInterval(refresh, refreshAfter);
})();
