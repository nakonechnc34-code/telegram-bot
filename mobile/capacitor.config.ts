import type { CapacitorConfig } from '@capacitor/cli';

const config: CapacitorConfig = {
  appId: 'ru.wokker.one.pilot',
  appName: 'WOKKER ONE',
  webDir: 'dist',
  loggingBehavior: 'none',
  android: { webContentsDebuggingEnabled: false },
  server: {
    androidScheme: 'https',
    iosScheme: 'capacitor',
    cleartext: false,
  },
  plugins: {
    SystemBars: { insetsHandling: 'css', initialViewportFitValueHint: 'cover' },
    SplashScreen: {
      launchAutoHide: true,
      launchShowDuration: 450,
      backgroundColor: '#f5ecde',
      showSpinner: false,
    },
  },
};

export default config;
