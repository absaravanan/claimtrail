function normalizeUrlPath(path: string): string {
  const trimmed = path.trim();
  if (!trimmed) return '/api/v1';
  const normalized = `/${trimmed.replace(/^\/+/, '')}`;
  return normalized.replace(/\/+$/, '') || '/';
}

function slugify(value: string): string {
  const normalized = value
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '');

  return normalized || 'claimtrail';
}

const rawAppName = (import.meta.env.VITE_APP_NAME as string | undefined)?.trim();
const rawAppSlug = (import.meta.env.VITE_APP_SLUG as string | undefined)?.trim();
const rawApiPrefix = (import.meta.env.VITE_API_PREFIX as string | undefined)?.trim();

export const APP_NAME = rawAppName || 'Claimtrail';
export const APP_SLUG = slugify(rawAppSlug || APP_NAME);
export const API_PREFIX = normalizeUrlPath(rawApiPrefix || `/${APP_SLUG}/api/v1`);
