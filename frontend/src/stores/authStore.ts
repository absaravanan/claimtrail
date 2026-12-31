import { create } from 'zustand';
import { storeWorkspaceId } from '../utils/authWorkspace';

export interface AuthState {
  encToken: string | null;
  accessToken: string | null;
  sessionRefreshToken: string | null;
  workspaceId: string | null;
  userId: string | null;
  email: string | null;
  userName: string | null;
  avatarUrl: string | null;
  lockedAgentId: string | null;
  hideSidepane: boolean;
  hideNewBrief: boolean;
  hideNotifications: boolean;
  apiBase: string;
  centralDashboardUrl: string;
  ready: boolean;
  mode: 'iframe' | 'standalone' | 'unknown';

  setAuth: (payload: {
    encToken?: string;
    workspaceId: string;
    userId: string;
    email: string;
    userName?: string;
    avatarUrl?: string;
    lockedAgentId?: string | null;
    hideSidepane?: boolean;
    hideNewBrief?: boolean;
    hideNotifications?: boolean;
    apiBase?: string;
  }) => void;
  switchWorkspace: (workspaceId: string) => void;
  setApiBase: (apiBase: string) => void;
  setCentralDashboardUrl: (url: string) => void;
  setMode: (mode: 'iframe' | 'standalone') => void;
  refreshToken: (encToken: string) => void;
  setSessionTokens: (payload: {
    accessToken: string;
    refreshToken: string;
  }) => void;
  clearAuth: () => void;
}

const DEFAULT_API_BASE = import.meta.env.VITE_API_BASE as string;
const DEFAULT_CENTRAL_DASHBOARD_URL = import.meta.env.VITE_CENTRAL_DASHBOARD_URL as string;
const ACCESS_TOKEN_STORAGE_KEY = 'copilot:standalone-access-token';
const REFRESH_TOKEN_STORAGE_KEY = 'copilot:standalone-refresh-token';

type PosthogWindow = Window & {
  posthog?: {
    reset?: () => void;
  };
};

function readStoredValue(key: string): string | null {
  if (typeof window === 'undefined') return null;
  return window.localStorage?.getItem(key) ?? null;
}

function writeStoredValue(key: string, value: string | null): void {
  if (typeof window === 'undefined') return;
  if (!window.localStorage) return;
  if (value) {
    window.localStorage.setItem(key, value);
    return;
  }
  window.localStorage.removeItem(key);
}

function normalizeFrontendApiBase(apiBase?: string): string {
  const trimmed = (apiBase || '').trim().replace(/\/+$/, '');
  if (!trimmed) return '';

  if (!trimmed.startsWith('http://') && !trimmed.startsWith('https://')) {
    return trimmed.startsWith('/') ? trimmed : `/${trimmed}`;
  }

  if (typeof window === 'undefined') return '';

  try {
    const url = new URL(trimmed);
    return url.origin === window.location.origin ? url.pathname.replace(/\/+$/, '') : '';
  } catch {
    return '';
  }
}

export const useAuthStore = create<AuthState>((set) => ({
  encToken: null,
  accessToken: readStoredValue(ACCESS_TOKEN_STORAGE_KEY),
  sessionRefreshToken: readStoredValue(REFRESH_TOKEN_STORAGE_KEY),
  workspaceId: null,
  userId: null,
  email: null,
  userName: null,
  avatarUrl: null,
  lockedAgentId: null,
  hideSidepane: false,
  hideNewBrief: false,
  hideNotifications: false,
  apiBase: normalizeFrontendApiBase(DEFAULT_API_BASE),
  centralDashboardUrl: DEFAULT_CENTRAL_DASHBOARD_URL,
  ready: false,
  mode: 'unknown',

  setAuth: (payload) =>
    set(() => {
      storeWorkspaceId(payload.workspaceId);
      return {
        encToken: payload.encToken || null,
        workspaceId: payload.workspaceId,
        userId: payload.userId,
        email: payload.email,
        userName: payload.userName ?? null,
        avatarUrl: payload.avatarUrl ?? null,
        lockedAgentId: payload.lockedAgentId ?? null,
        hideSidepane: payload.hideSidepane ?? false,
        hideNewBrief: payload.hideNewBrief ?? false,
        hideNotifications: payload.hideNotifications ?? false,
        apiBase: normalizeFrontendApiBase(payload.apiBase || DEFAULT_API_BASE),
        ready: true,
      };
    }),

  switchWorkspace: (workspaceId) =>
    set(() => {
      storeWorkspaceId(workspaceId);
      return { workspaceId };
    }),

  setApiBase: (apiBase) => set({ apiBase: normalizeFrontendApiBase(apiBase) }),
  setCentralDashboardUrl: (url) => set({ centralDashboardUrl: url }),
  setMode: (mode) => set({ mode }),
  refreshToken: (encToken) => set({ encToken }),
  setSessionTokens: ({ accessToken, refreshToken }) => {
    writeStoredValue(ACCESS_TOKEN_STORAGE_KEY, accessToken);
    writeStoredValue(REFRESH_TOKEN_STORAGE_KEY, refreshToken);
    set({
      accessToken,
      sessionRefreshToken: refreshToken,
    });
  },

  clearAuth: () => {
    const maybeWindow = typeof window === 'undefined' ? null : (window as PosthogWindow);
    if (typeof maybeWindow?.posthog?.reset === 'function') {
      maybeWindow.posthog.reset();
    }
    writeStoredValue(ACCESS_TOKEN_STORAGE_KEY, null);
    writeStoredValue(REFRESH_TOKEN_STORAGE_KEY, null);
    storeWorkspaceId(null);
    set({
      encToken: null,
      accessToken: null,
      sessionRefreshToken: null,
      workspaceId: null,
      userId: null,
      email: null,
      userName: null,
      avatarUrl: null,
      lockedAgentId: null,
      hideSidepane: false,
      hideNewBrief: false,
      hideNotifications: false,
      ready: false,
    });
  },
}));
