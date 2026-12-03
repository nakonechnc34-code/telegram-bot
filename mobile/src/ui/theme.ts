import { Capacitor, registerPlugin, SystemBars, SystemBarsStyle } from '@capacitor/core';

export const themes = { system: 'Системная', light: 'Светлая', dark: 'Тёмная' } as const;
export type Theme = keyof typeof themes;
const savedKey = 'wokker:appearance';
const device = matchMedia('(prefers-color-scheme: dark)');
const androidAppearance = registerPlugin<{ setTheme(options: { dark: boolean }): Promise<void> }>('MobileAppearance');

function readTheme(): Theme {
  try {
    const saved = localStorage.getItem(savedKey);
    return saved === 'light' || saved === 'dark' ? saved : 'system';
  } catch {
    return 'system';
  }
}

export let theme = readTheme();
function applyTheme() {
  const dark = theme === 'dark' || (theme === 'system' && device.matches);
  document.documentElement.dataset.theme = dark ? 'dark' : 'light';
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', dark ? '#262728' : '#f6f1e8');
  if (Capacitor.isNativePlatform()) {
    void applyNativeTheme(dark).catch(() => undefined);
  }
}

async function applyNativeTheme(dark: boolean) {
  await SystemBars.setStyle({ style: dark ? SystemBarsStyle.Dark : SystemBarsStyle.Light });
  if (Capacitor.getPlatform() === 'android' && Capacitor.isPluginAvailable('MobileAppearance')) {
    await androidAppearance.setTheme({ dark });
  }
}

export function setTheme(value: Theme) {
  theme = value;
  try { localStorage.setItem(savedKey, value); } catch { /* Still apply for this session. */ }
  applyTheme();
}

device.addEventListener('change', applyTheme);
applyTheme();
