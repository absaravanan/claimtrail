import { useAuthStore } from '../stores/authStore';
import { sendToParent } from '../bridge/postMessage';
import { API_PREFIX } from '../config/appConfig';
const RECOVERABLE_BACKEND_STATUSES = new Set([502, 503, 504]);
const BACKEND_RECOVERY_POLL_MS = 3000;

let backendRecoveryTimer: ReturnType<typeof setTimeout> | null = null;
let backendRecoveryInFlight: Promise<void> | null = null;
let backendOutageConfirmed = false;

function getApiBase(): string {
  return useAuthStore.getState().apiBase;
}

function getEncToken(): string | null {
  return useAuthStore.getState().encToken;
}

function getAccessToken(): string | null {
  return useAuthStore.getState().accessToken;
}

function getRefreshToken(): string | null {
  return useAuthStore.getState().sessionRefreshToken;
}

function getPrefix(): string {
  return API_PREFIX;
}

function normalizeBase(base?: string | null): string {
  return (base || '').replace(/\/+$/, '');
}

function getOrigin(base?: string | null): string | null {
  const normalized = normalizeBase(base);
  if (!normalized) return null;
  try {
    return new URL(normalized).origin;
  } catch {
    return null;
  }
}

function clearBackendRecoveryTimer(): void {
  if (backendRecoveryTimer) {
    clearTimeout(backendRecoveryTimer);
    backendRecoveryTimer = null;
  }
}

function stopBackendRecovery(): void {
  clearBackendRecoveryTimer();
  backendOutageConfirmed = false;
}

function scheduleBackendRecoveryPoll(): void {
  if (typeof window === 'undefined' || backendRecoveryTimer) return;
  backendRecoveryTimer = setTimeout(() => {
    backendRecoveryTimer = null;
    void probeBackendRecovery();
  }, BACKEND_RECOVERY_POLL_MS);
}

async function probeBackendRecovery(): Promise<void> {
  if (typeof window === 'undefined') return;
  if (backendRecoveryInFlight) return backendRecoveryInFlight;

  backendRecoveryInFlight = (async () => {
    try {
      const res = await fetch(apiUrl('/status'), {
        method: 'GET',
        credentials: 'include',
        cache: 'no-store',
      });
      if (res.ok) {
        if (backendOutageConfirmed) {
          stopBackendRecovery();
          window.location.reload();
          return;
        }
        stopBackendRecovery();
        return;
      }
    } catch {
      // Keep polling until the backend recovers.
    }

    backendOutageConfirmed = true;
    scheduleBackendRecoveryPoll();
  })().finally(() => {
    backendRecoveryInFlight = null;
  });

  return backendRecoveryInFlight;
}

function isAbortError(error: unknown): boolean {
  return error instanceof Error && error.name === 'AbortError';
}

export function handleBackendConnectionLoss(options: { confirmed?: boolean } = {}): void {
  if (options.confirmed) {
    backendOutageConfirmed = true;
  }
  void probeBackendRecovery();
}

export async function fetchWithBackendRecovery(
  input: RequestInfo | URL,
  init: RequestInit = {},
): Promise<Response> {
  try {
    const res = await fetch(input, init);
    if (RECOVERABLE_BACKEND_STATUSES.has(res.status)) {
      handleBackendConnectionLoss({ confirmed: true });
    }
    return res;
  } catch (error) {
    if (!isAbortError(error)) {
      handleBackendConnectionLoss();
    }
    throw error;
  }
}

export function __resetBackendRecoveryForTests(): void {
  stopBackendRecovery();
  backendRecoveryInFlight = null;
}

export function resolveApiAssetUrlWithContext(
  path: string,
  options: {
    apiBase?: string;
    widgetBase?: string;
    currentOrigin?: string;
  } = {},
): string {
  if (!path) return path;
  if (
    path.startsWith('http://')
    || path.startsWith('https://')
    || path.startsWith('blob:')
    || path.startsWith('data:')
  ) {
    return path;
  }

  const apiBase = normalizeBase(options.apiBase);
  const widgetOrigin = getOrigin(options.widgetBase);
  const apiOrigin = getOrigin(apiBase);
  const currentOrigin = normalizeBase(options.currentOrigin);

  // Internal artifacts should prefer the widget/public origin so media loads
  // through the same-origin reverse proxy and keeps the browser cookie context.
  const assetBase = (
    (currentOrigin && widgetOrigin && currentOrigin === widgetOrigin && currentOrigin)
    || (currentOrigin && apiOrigin && currentOrigin === apiOrigin && currentOrigin)
    || widgetOrigin
    || apiBase
  );

  if (path.startsWith(getPrefix())) {
    return `${assetBase}${path}`;
  }
  if (path.startsWith('/')) {
    return `${assetBase}${path}`;
  }
  return path;
}

export function apiUrl(path: string): string {
  return `${getApiBase()}${getPrefix()}${path}`;
}

export function authApiUrl(path: string): string {
  return `${getApiBase()}${getPrefix()}/auth${path}`;
}

export function resolveApiAssetUrl(path: string): string {
  return resolveApiAssetUrlWithContext(path, {
    apiBase: getApiBase(),
    widgetBase: import.meta.env.VITE_WIDGET_BASE_URL as string | undefined,
    currentOrigin: typeof window !== 'undefined' ? window.location.origin : undefined,
  });
}

export function getEncTokenValue(): string | null {
  return getEncToken();
}

export function getAccessTokenValue(): string | null {
  return getAccessToken();
}

/** Send RBAC workspace context without colliding with endpoint business filters. */
export function withRbacHeaders(headers?: HeadersInit): Headers {
  const merged = new Headers(headers);
  const wid = useAuthStore.getState().workspaceId;
  if (wid) {
    merged.set('X-Workspace-Id', wid);
  }
  return merged;
}

function withAuthHeaders(headers?: HeadersInit): Headers {
  const merged = new Headers(headers);
  if (!merged.has('Content-Type')) {
    merged.set('Content-Type', 'application/json');
  }
  const accessToken = getAccessToken();
  if (accessToken && !merged.has('Authorization')) {
    merged.set('Authorization', `Bearer ${accessToken}`);
  }
  return merged;
}

let refreshInFlight: Promise<boolean> | null = null;

export async function refreshStandaloneSession(): Promise<boolean> {
  if (refreshInFlight) return refreshInFlight;

  refreshInFlight = (async () => {
    const refreshToken = getRefreshToken();
    if (!refreshToken) return false;

    try {
      const res = await fetchWithBackendRecovery(authApiUrl('/refresh'), {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        credentials: 'include',
        body: JSON.stringify({ refresh_token: refreshToken }),
      });

      if (!res.ok) {
        return false;
      }

      const json = await res.json().catch(() => null);
      const accessToken = json?.access_token;
      const nextRefreshToken = json?.refresh_token;
      if (!accessToken || !nextRefreshToken) {
        return false;
      }

      useAuthStore.getState().setSessionTokens({
        accessToken,
        refreshToken: nextRefreshToken,
      });
      return true;
    } catch {
      return false;
    }
  })().finally(() => {
    refreshInFlight = null;
  });

  return refreshInFlight;
}

async function requestWithAuth(
  url: string,
  options: RequestInit = {},
  config: {
    allowRefresh?: boolean;
  } = {},
): Promise<Response> {
  const res = await fetchWithBackendRecovery(url, {
    ...options,
    headers: withAuthHeaders(options.headers),
    credentials: 'include',
  });

  if (res.status !== 401) {
    return res;
  }

  const { mode, clearAuth } = useAuthStore.getState();
  const hasStoredRefreshToken = Boolean(getRefreshToken());
  if (config.allowRefresh === false) {
    return res;
  }

  if (mode === 'standalone' || hasStoredRefreshToken) {
    const refreshed = await refreshStandaloneSession();
    if (refreshed) {
      return fetchWithBackendRecovery(url, {
        ...options,
        headers: withAuthHeaders(options.headers),
        credentials: 'include',
      });
    }
    clearAuth();
    return res;
  }

  sendToParent({ type: 'chat:auth-expired' });
  return res;
}

export async function authFetch(
  path: string,
  options: RequestInit = {},
  config: {
    allowRefresh?: boolean;
  } = {},
): Promise<Response> {
  return requestWithAuth(authApiUrl(path), options, {
    allowRefresh: config.allowRefresh ?? !path.startsWith('/refresh'),
  });
}

export async function apiFetch(path: string, options: RequestInit = {}): Promise<Response> {
  return requestWithAuth(apiUrl(path), options);
}
