import { apiFetch } from './client';
import type {
  PaginatedResult,
  QuickPromptCreatePayload,
  QuickPromptItem,
  QuickPromptUpdatePayload,
} from './admin';

async function jsonOrThrow<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const text = await res.text().catch(() => '');
    throw new Error(text || `HTTP ${res.status}`);
  }
  return res.json();
}

function qs(params: Record<string, string | number | boolean | undefined | null>): string {
  const sp = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === '') continue;
    if (typeof value === 'number' && !Number.isFinite(value)) continue;
    sp.set(key, String(value));
  }
  const query = sp.toString();
  return query ? `?${query}` : '';
}

function toPaginatedResult<T>(json: {
  data: T[];
  meta?: { total_count?: number; page?: number; page_size?: number };
  total_count?: number;
  page?: number;
  page_size?: number;
}): PaginatedResult<T> {
  return {
    data: json.data,
    total_count: json.meta?.total_count ?? json.total_count ?? json.data.length,
    page: json.meta?.page ?? json.page ?? 1,
    page_size: json.meta?.page_size ?? json.page_size ?? json.data.length,
  };
}

export async function listQuickPrompts(opts: {
  page?: number;
  page_size?: number;
  is_active?: boolean;
  empty_chat_only?: boolean;
} = {}): Promise<PaginatedResult<QuickPromptItem>> {
  const res = await apiFetch(`/quick-prompts${qs(opts)}`);
  const json = await jsonOrThrow<{
    data: QuickPromptItem[];
    meta?: { total_count?: number; page?: number; page_size?: number };
    total_count?: number;
    page?: number;
    page_size?: number;
  }>(res);
  return toPaginatedResult(json);
}

export async function createQuickPrompt(payload: QuickPromptCreatePayload): Promise<QuickPromptItem> {
  const res = await apiFetch('/quick-prompts', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
  const json = await jsonOrThrow<{ data: QuickPromptItem }>(res);
  return json.data;
}

export async function updateQuickPrompt(
  quickPromptId: string,
  payload: QuickPromptUpdatePayload,
): Promise<QuickPromptItem> {
  const res = await apiFetch(`/quick-prompts/${quickPromptId}`, {
    method: 'PUT',
    body: JSON.stringify(payload),
  });
  const json = await jsonOrThrow<{ data: QuickPromptItem }>(res);
  return json.data;
}

export async function deleteQuickPrompt(quickPromptId: string): Promise<void> {
  const res = await apiFetch(`/quick-prompts/${quickPromptId}`, { method: 'DELETE' });
  await jsonOrThrow(res);
}
