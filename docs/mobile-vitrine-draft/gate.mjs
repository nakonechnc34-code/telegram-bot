export const THEME = 'wokker-winter-2026-vitrine-v1';
export const START = Date.UTC(2026, 11, 19, 21);
const MAX_LEASE_MS = 60_000;
const MAX_REQUEST_MS = 5_000;

// Monotonic inputs only; use performance.now() or Android elapsedRealtime().
// Use response receipt to bound earliest start and request departure to bound latest expiry.
export function leaseFrom(data, requested, received) {
  if (!data || data.version !== 1 || data.theme !== THEME || data.enabled !== true ||
      ![data.serverNowMs, data.startsAtMs, data.validUntilMs].every(Number.isSafeInteger) ||
      ![requested, received].every(Number.isFinite) || requested < 0 ||
      received < requested || received - requested > MAX_REQUEST_MS ||
      data.startsAtMs !== START ||
      data.validUntilMs <= data.serverNowMs || data.validUntilMs - data.serverNowMs > MAX_LEASE_MS ||
      (data.endsAtMs !== null && (!Number.isSafeInteger(data.endsAtMs) ||
      data.endsAtMs <= START || data.validUntilMs > data.endsAtMs))) return null;
  const activate = received + Math.max(0, START - data.serverNowMs);
  const expire = requested + (data.validUntilMs - data.serverNowMs);
  return activate < expire ? {activate, expire} : null;
}

export function seasonalState({lease, now, platform, page, artReady, foreground,
                               online, keyboard, viewportWidth, fontScale}) {
  const applies = (platform === 'android-native' || platform === 'iphone-pwa') &&
    (page === 'login' || page === 'home') && artReady === true && foreground === true &&
    online === true && lease && Number.isFinite(now) && now >= lease.activate && now < lease.expire;
  if (!applies) return 'ordinary';
  return keyboard === false && viewportWidth >= 360 && fontScale < 1.3 ? 'vitrine-gifts' : 'vitrine';
}
