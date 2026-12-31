import type { ThemePreference } from '../stores/themeStore';

export interface UrlInitParams {
  workspaceId: string;
  userId: string;
  email: string;
  encToken?: string;
  apiBase?: string;
  userName?: string;
  avatarUrl?: string;
  lockedAgentId?: string;
  hideSidepane?: boolean;
  hideNewBrief?: boolean;
  hideNotifications?: boolean;
  theme?: ThemePreference;
}

const VALID_THEMES: Set<string> = new Set(['light', 'dark', 'system']);

function parseBooleanParam(value: string | null): boolean | undefined {
  if (value === null) return undefined;
  if (value === '1' || value.toLowerCase() === 'true') return true;
  if (value === '0' || value.toLowerCase() === 'false') return false;
  return undefined;
}

export function getUrlInitParams(): UrlInitParams | null {
  const params = new URLSearchParams(window.location.search);
  const workspaceId = params.get('workspaceId');
  const userId = params.get('userId');
  const email = params.get('email');
  if (!workspaceId || !userId || !email) return null;

  const rawTheme = params.get('theme');
  const theme = rawTheme && VALID_THEMES.has(rawTheme) ? (rawTheme as ThemePreference) : undefined;

  return {
    workspaceId,
    userId,
    email,
    encToken: params.get('encToken') ?? undefined,
    apiBase: params.get('apiBase') ?? undefined,
    userName: params.get('userName') ?? undefined,
    avatarUrl: params.get('avatarUrl') ?? undefined,
    lockedAgentId: params.get('lockedAgentId') ?? undefined,
    hideSidepane: parseBooleanParam(params.get('hideSidepane')),
    hideNewBrief: parseBooleanParam(params.get('hideNewBrief')),
    hideNotifications: parseBooleanParam(params.get('hideNotifications')),
    theme,
  };
}
