import { nativeSession, sessionErrorCode } from '../platform/session.ts';

export interface Question {
  text: string;
  type: 'yes_no_na' | 'number' | 'temperature' | 'text' | 'photo';
  required?: boolean;
  critical?: boolean;
  comment_required?: boolean;
  photo_required?: boolean;
  lower?: string | number;
  upper?: string | number;
  subcategory?: string;
  subtitle?: string;
}

export interface CheckDefinition {
  title: string;
  receipt_required?: boolean;
  sections: { title: string; questions: Question[] }[];
}

export interface CheckSummary {
  id: number;
  restaurant_key: string;
  restaurant_name: string;
  due_at: string;
  completed_at: string | null;
  score: number | null;
  can_complete: boolean;
  in_progress?: boolean;
  rework_reason?: string | null;
  definition: { title: string };
}

export interface Check extends CheckSummary { definition: CheckDefinition }

export interface DraftPayload {
  answers: Record<string, { value: string; comment: string }>;
  comments: Record<string, string>;
  index: number;
}

export interface DraftPhoto { id: string; question_key: string; gallery_slot: number }
export interface RemoteDraft {
  revision: number;
  draft: DraftPayload | null;
  definition: CheckDefinition;
  receipt_key?: string;
  retained_receipt?: boolean;
  photos: DraftPhoto[];
}

export interface Task {
  id: number;
  description: string;
  restaurant_name: string;
  status: string;
  due_at: string | null;
  critical: boolean;
}

interface ReportItem {
  key: string;
  text: string;
  value: string | number | null;
  comment: string;
  status: string;
  photo_ids: string[];
}

export interface Report {
  title: string;
  restaurant_name: string;
  completed_at: string;
  score: number | null;
  privacy_pending: boolean;
  history: { completed_at: string; score: number | null }[];
  sections: { title: string; items: ReportItem[] }[];
  violations: { key: string; text: string; comment: string; section: string; critical: boolean;
    before_photo_ids: string[]; correction: { id: string; status: string; after_photo_ids: string[] } | null }[];
}

interface Evidence { id: string; created_at: string }
export interface ControlOutput {
  checks: { checks: CheckSummary[] };
  catalog: { restaurants: { key: string; name: string }[]; templates: { id: number; title: string; version: number; question_count: number }[] };
  start: { check: CheckSummary; resumed: boolean };
  draft: RemoteDraft;
  save: { revision: number };
  photo: { id: number; revision: number };
  removePhoto: { revision: number };
  receipt: { receipt_key: string | null };
  receiptChunk: { offset: number; receipt_key?: string };
  complete: { score: number | null; violations: number };
  report: { report: Report };
  pdf: { name: string; size: number };
  tasks: { tasks: Task[] };
  task: { status: string };
  taskEvidence: { before_photos: Evidence[]; after: Evidence[]; history: { action: string; comment: string; created_at: string }[] };
  draftPhoto: { mime: string; base64: string };
  reportPhoto: { mime: string; base64: string };
  correctionPhoto: { mime: string; base64: string };
  taskPhoto: { mime: string; base64: string };
}

export type ControlRequest = <K extends keyof ControlOutput>(operation: K, body?: Record<string, unknown>) => Promise<ControlOutput[K]>;

export function createControlRequest(access: () => string | null, onUnauthorized: () => void): ControlRequest {
  return async <K extends keyof ControlOutput>(operation: K, body: Record<string, unknown> = {}) => {
    const token = access();
    if (!token || !nativeSession) throw new Error('invalid_session');
    try {
      return await nativeSession.control({ access_token: token, operation, body }) as ControlOutput[K];
    } catch (error) {
      const code = sessionErrorCode(error);
      if (access() === token && (code === 'forbidden' || code === 'invalid_session')) onUnauthorized();
      throw new Error(code);
    }
  };
}

export const RECEIPT_CHUNK = 512 * 1024;
const MAX_IMAGE = 5 * 1024 * 1024;

export async function prepareControlImage(file: File, receipt = false, keepSize = false): Promise<Blob> {
  if (!file.size || file.size > MAX_IMAGE || !['image/png', 'image/jpeg'].includes(file.type)) throw new Error('invalid_image');
  // Match CONTROL's receipt safeguards and ordinary evidence thresholds.
  if (file.type !== 'image/jpeg' || keepSize || (receipt ? file.size < 768 * 1024 : file.size <= 384 * 1024)) return file;
  let bitmap: ImageBitmap | undefined;
  try {
    bitmap = await createImageBitmap(file, { imageOrientation: 'from-image' });
    const short = Math.min(bitmap.width, bitmap.height);
    const long = Math.max(bitmap.width, bitmap.height);
    if (receipt && (short <= 1800 || long / short >= 3 || bitmap.width * bitmap.height > 20_000_000)) return file;
    const scale = receipt ? 1800 / short : Math.min(1, (long > short * 2.5 ? 3000 : 1800) / long);
    const width = Math.max(1, Math.round(bitmap.width * scale));
    const height = Math.max(1, Math.round(bitmap.height * scale));
    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    const context = canvas.getContext('2d');
    if (!context) return file;
    if (receipt) context.imageSmoothingQuality = 'high';
    context.drawImage(bitmap, 0, 0, width, height);
    const candidate = await new Promise<Blob | null>(resolve => canvas.toBlob(resolve, 'image/jpeg', receipt ? 0.93 : 0.85));
    return candidate?.type === 'image/jpeg' && candidate.size > 0 && candidate.size < file.size * (receipt ? 0.75 : 0.85) ? candidate : file;
  } catch {
    return file;
  } finally {
    bitmap?.close();
  }
}

export function encodeControlImage(file: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(',')[1]);
    reader.onerror = () => reject(new Error('invalid_image'));
    reader.readAsDataURL(file);
  });
}

export function requestKey() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), value => value.toString(16).padStart(2, '0')).join('');
}

export async function receiptUploadKey(id: number, expected: string | null, file: Blob) {
  if (!crypto.subtle) return requestKey();
  const body = await new Blob([`${id}:${expected ?? ''}:`, file]).arrayBuffer();
  const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', body));
  return Array.from(digest.subarray(0, 16), value => value.toString(16).padStart(2, '0')).join('');
}
