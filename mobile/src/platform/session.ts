import { Capacitor, registerPlugin } from '@capacitor/core';

export interface SessionAccess {
  access_token: string;
  expires_in: number;
}

export type MobileRole = 'super_admin' | 'hr' | 'territory' | 'shift' | 'employee' | 'guest';
export interface MobileIdentity {
  role: MobileRole;
  profile: { display_name: string };
  modules: Record<'workspace' | 'control' | 'sales' | 'timesheet' | 'personal_timesheet', boolean>;
  restaurants: Record<'control' | 'sales' | 'timesheet', { key: string; name: string }[]>;
}

interface NativeSession {
  login(credentials: { login: string; password: string }): Promise<SessionAccess>;
  refresh(): Promise<SessionAccess | { signed_out: true }>;
  me(credentials: { access_token: string }): Promise<MobileIdentity>;
  logout(): Promise<{ server_revoked: boolean }>;
}

const bridge = registerPlugin<NativeSession>('MobileSession');
export const nativeSession = Capacitor.getPlatform() === 'android' &&
  Capacitor.isPluginAvailable('MobileSession') ? bridge : null;

export function sessionErrorCode(error: unknown) {
  if (typeof error === 'object' && error && 'code' in error && typeof error.code === 'string') {
    return error.code;
  }
  return 'server_error';
}
