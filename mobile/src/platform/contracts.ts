import type { ApiDocument, ApiTransport } from '../api/transport.ts';

export interface SecureSessionStore {
  saveRefreshToken(token: string): Promise<void>;
  unlockRefreshToken(reason: string): Promise<string | null>;
  clear(): Promise<void>;
}

/** Future iOS adapter stores the item in this device's unlocked Keychain. */
export interface IosKeychainSessionStore extends SecureSessionStore {
  readonly accessibility: 'whenUnlockedThisDeviceOnly';
}

export interface MediaPicker {
  pick(source: 'camera' | 'gallery'): Promise<Blob | null>;
}

export interface DraftStore {
  get(account: string, object: string): Promise<Uint8Array | null>;
  put(account: string, object: string, encryptedPayload: Uint8Array): Promise<void>;
  clearAccount(account: string): Promise<void>;
}

export interface PushClient {
  requestPermission(): Promise<boolean>;
  onToken(listener: (token: string) => void): Promise<() => void>;
  onOpen(listener: (eventId: string) => void): Promise<() => void>;
}

export interface DocumentStore {
  open(document: ApiDocument): Promise<void>;
  clear(): Promise<void>;
}

type AndroidUpdate = { channel: string; versionCode: number; manifestUrl: URL };
type IosUpdate = { distributionUrl: URL };

interface CommonPlatform {
  transport: ApiTransport;
  session: SecureSessionStore;
  media: MediaPicker;
  drafts: DraftStore;
  push: PushClient;
  documents: DocumentStore;
}

export interface AndroidPlatform extends CommonPlatform {
  kind: 'android';
  updates: {
    check(): Promise<AndroidUpdate | null>;
    requestInstall(update: AndroidUpdate): Promise<void>;
  };
}

export interface IosPlatform extends CommonPlatform {
  kind: 'ios';
  session: IosKeychainSessionStore;
  updates: {
    check(): Promise<IosUpdate | null>;
    openDistribution(update: IosUpdate): Promise<void>;
  };
}

export type MobilePlatform = AndroidPlatform | IosPlatform;
