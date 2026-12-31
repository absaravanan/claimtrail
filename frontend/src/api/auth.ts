import { useAuthStore } from '../stores/authStore';
import { authFetch, refreshStandaloneSession } from './client';

function getErrorMessage(payload: unknown, fallback: string): string {
  if (!payload || typeof payload !== 'object') return fallback;
  const maybePayload = payload as {
    detail?: string;
    message?: string;
    status?: { message?: string };
  };
  return maybePayload.status?.message || maybePayload.detail || maybePayload.message || fallback;
}

function mapUnifiedProfile(data: Record<string, unknown> | null | undefined): ProfileData | null {
  if (!data) return null;

  const userId = typeof data._id === 'string'
    ? data._id
    : typeof data.user_id === 'string'
      ? data.user_id
      : null;
  if (!userId) return null;

  const email = typeof data.email === 'string' ? data.email : '';
  const name = typeof data.name === 'string' ? data.name : undefined;
  const imageUrl = typeof data.imageUrl === 'string'
    ? data.imageUrl
    : typeof data.avatar_url === 'string'
      ? data.avatar_url
      : undefined;
  const lastActiveWorkspaceId = typeof data.lastActiveWorkspaceId === 'string'
    ? data.lastActiveWorkspaceId
    : userId;

  const rawWorkspaces = Array.isArray(data.workspaces) ? data.workspaces : [];
  const workspaces: WorkspaceInfo[] = rawWorkspaces
    .flatMap((workspace) => {
      if (!workspace || typeof workspace !== 'object') return [];
      const entry = workspace as Record<string, unknown>;
      const workspaceId = typeof entry._id === 'string'
        ? entry._id
        : typeof entry.workspace_id === 'string'
          ? entry.workspace_id
          : null;
      if (!workspaceId) return [];
      return [{
        _id: workspaceId,
        name: typeof entry.name === 'string' ? entry.name : undefined,
        status: typeof entry.status === 'string' ? entry.status : undefined,
        role: typeof entry.role === 'string' ? entry.role : undefined,
      }];
    });

  return {
    _id: userId,
    email,
    name,
    imageUrl,
    lastActiveWorkspaceId,
    workspaces,
  };
}

async function parseProfileResponse(res: Response): Promise<ProfileData | null> {
  if (!res.ok) return null;
  const json = await res.json().catch(() => null);
  return mapUnifiedProfile(json?.data ?? json?.user ?? json ?? null);
}

export async function generateOTP(email: string) {
  const res = await authFetch('/otp/send', {
    method: 'POST',
    body: JSON.stringify({ email }),
  });
  if (!res.ok) {
    throw new Error(getErrorMessage(await res.json().catch(() => null), 'Failed to send verification code'));
  }
  return res.json();
}

export async function validateOtp(email: string, otp: string) {
  const res = await authFetch('/otp/verify', {
    method: 'POST',
    body: JSON.stringify({ email, otp }),
  });
  if (!res.ok) {
    throw new Error(getErrorMessage(await res.json().catch(() => null), 'Invalid verification code'));
  }
  const json = await res.json().catch(() => null);
  const accessToken = json?.access_token;
  const refreshToken = json?.refresh_token;
  if (!accessToken || !refreshToken) {
    throw new Error('Authentication response is missing session tokens');
  }
  useAuthStore.getState().setSessionTokens({
    accessToken,
    refreshToken,
  });
  return json;
}

export async function startGoogleLogin() {
  const res = await authFetch('/google/login', { method: 'GET' });
  if (!res.ok) {
    throw new Error(getErrorMessage(await res.json().catch(() => null), 'Google authentication failed'));
  }
  const json = await res.json().catch(() => null);
  const authUrl = json?.auth_url;
  if (!authUrl || typeof authUrl !== 'string') {
    throw new Error('Google authentication is not configured');
  }
  window.location.assign(authUrl);
}

export interface ProfileData {
  _id: string;
  email: string;
  name?: string;
  imageUrl?: string;
  lastActiveWorkspaceId?: string;
  workspaces?: WorkspaceInfo[];
}

export interface WorkspaceInfo {
  _id: string;
  name?: string;
  status?: string;
  role?: string;
}

async function getProfileFromBackend(options: { allowRefresh?: boolean } = {}): Promise<ProfileData | null> {
  const res = await authFetch('/me/unified-context', { method: 'GET' }, options);
  if (!res.ok && res.status !== 401 && res.status !== 403) {
    throw new Error('The server is unavailable. Please retry.');
  }
  const profile = await parseProfileResponse(res);
  if (res.ok && !profile) throw new Error('The server returned an invalid profile. Please retry.');
  return profile;
}

export async function getWorkspaces(): Promise<WorkspaceInfo[]> {
  const profile = await getProfile();
  return profile?.workspaces ?? [];
}

export async function getAuthConfig(): Promise<{ auth_enabled: boolean }> {
  const response = await authFetch('/config', { method: 'GET' }, { allowRefresh: false });
  if (!response.ok) throw new Error('Could not connect to the server. Please retry.');
  const config = await response.json();
  if (typeof config?.auth_enabled !== 'boolean') throw new Error('Invalid server authentication configuration. Please retry.');
  return { auth_enabled: config.auth_enabled };
}

export async function getProfile(options: { throwOnUnavailable?: boolean } = {}): Promise<ProfileData | null> {
  try {
    const profile = await getProfileFromBackend({ allowRefresh: false });
    if (profile) return profile;
    if (useAuthStore.getState().sessionRefreshToken) {
      const refreshed = await refreshStandaloneSession();
      if (refreshed) return await getProfileFromBackend({ allowRefresh: false });
    }
    return null;
  } catch (error) {
    if (options.throwOnUnavailable) throw error;
    return null;
  }
}

export async function logoutUser(): Promise<void> {
  const refreshToken = useAuthStore.getState().sessionRefreshToken;
  const query = refreshToken ? `?refresh_token=${encodeURIComponent(refreshToken)}` : '';
  await authFetch(`/logout${query}`, { method: 'POST' });
  useAuthStore.getState().clearAuth();
}
