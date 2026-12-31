// Inbox: notifications from agents, schedules and the platform.
import { apiFetch, withRbacHeaders } from './client';

export type NotificationKind = 'message' | 'insight' | 'alert' | 'digest' | 'report' | 'failure';
export type NotificationSeverity = 'info' | 'success' | 'warning' | 'critical';

export interface NotificationMetric {
  label: string;
  value: string | number;
  delta?: string;
  unit?: string;
  trend?: 'up' | 'down' | 'flat';
}

export interface NotificationData {
  metrics?: NotificationMetric[];
  links?: { label: string; url: string }[];
  items?: { title: string; url?: string; note?: string }[];
  table?: { columns: string[]; rows: (string | number | null)[][] };
  tags?: string[];
  extra?: Record<string, unknown>;
}

export interface InboxNotification {
  notification_id: string;
  kind: NotificationKind;
  severity: NotificationSeverity;
  title: string;
  body: string;
  data: NotificationData;
  source_kind: string;
  source_ref: string | null;
  source_name: string | null;
  agent_id: string | null;
  schedule_id: string | null;
  run_id: string | null;
  conversation_id: string | null;
  user_id: string | null;
  audience: string | null;
  created_at: string;
  read_at: string | null;
  archived_at: string | null;
  pinned: boolean;
}

export type InboxStatus = 'inbox' | 'unread' | 'archived';

async function json<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const text = await res.text().catch(() => '');
    throw new Error(text || `HTTP ${res.status}`);
  }
  return res.json();
}

function call(path: string, init?: RequestInit): Promise<Response> {
  const headers = withRbacHeaders(init?.headers);
  if (init?.body) headers.set('Content-Type', 'application/json');
  return apiFetch(path, { ...init, headers });
}

export async function listNotifications(params: {
  status?: InboxStatus;
  kind?: string;
  q?: string;
  page?: number;
  page_size?: number;
}): Promise<{ data: InboxNotification[]; total_count: number; unread_count: number }> {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== '') sp.set(k, String(v));
  return json(await call(`/notifications${sp.toString() ? `?${sp}` : ''}`));
}

export async function getUnreadCount(): Promise<number> {
  return (await json<{ data: { unread: number } }>(await call('/notifications/unread-count'))).data.unread;
}

export async function updateNotification(
  id: string,
  body: { read?: boolean; archived?: boolean; pinned?: boolean },
): Promise<InboxNotification> {
  return (await json<{ data: InboxNotification }>(await call(`/notifications/${id}`, { method: 'PATCH', body: JSON.stringify(body) }))).data;
}

export async function markAllRead(): Promise<number> {
  return (await json<{ data: { marked: number } }>(await call('/notifications/read-all', { method: 'POST' }))).data.marked;
}

export async function sendNotification(body: {
  title: string;
  body?: string;
  kind?: NotificationKind;
  severity?: NotificationSeverity;
  data?: NotificationData;
  user_id?: string;
  audience?: string;
}): Promise<string> {
  return (await json<{ data: { notification_id: string } }>(await call('/notifications', { method: 'POST', body: JSON.stringify(body) }))).data.notification_id;
}

export const INBOX_CHANGED_EVENT = 'claimtrail:inbox-changed';
