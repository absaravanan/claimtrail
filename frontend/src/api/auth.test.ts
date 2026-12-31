import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { getProfile, validateOtp } from './auth';
import { useAuthStore } from '../stores/authStore';
import { API_PREFIX } from '../config/appConfig';

function createResponse(body: unknown, ok = true, status = ok ? 200 : 500): Response {
  return {
    ok,
    status,
    json: async () => body,
  } as Response;
}

describe('auth api', () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    vi.stubGlobal('fetch', fetchMock);
    fetchMock.mockReset();
    useAuthStore.getState().clearAuth();
    useAuthStore.getState().setApiBase('http://localhost:9095');
    useAuthStore.getState().setCentralDashboardUrl('http://localhost:9095/api/v1');
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('reads unified workspace context from the local auth endpoint', async () => {
    useAuthStore.getState().setSessionTokens({
      accessToken: 'access-123',
      refreshToken: 'refresh-123',
    });
    fetchMock.mockResolvedValueOnce(createResponse({
      data: {
        _id: 'user-1',
        email: 'researcher@localhost.local',
        lastActiveWorkspaceId: 'ws-2',
        workspaces: [
          { _id: 'ws-1', name: 'Workspace 1' },
          { _id: 'ws-2', name: 'Workspace 2' },
        ],
      },
    }));

    const profile = await getProfile();

    expect(fetchMock).toHaveBeenCalledWith(
      `${API_PREFIX}/auth/me/unified-context`,
      expect.objectContaining({
        method: 'GET',
        credentials: 'include',
        headers: expect.any(Headers),
      }),
    );
    const headers = fetchMock.mock.calls[0]?.[1]?.headers as Headers;
    expect(headers.get('Authorization')).toBe('Bearer access-123');
    expect(profile).toEqual({
      _id: 'user-1',
      email: 'researcher@localhost.local',
      lastActiveWorkspaceId: 'ws-2',
      workspaces: [
        { _id: 'ws-1', name: 'Workspace 1' },
        { _id: 'ws-2', name: 'Workspace 2' },
      ],
    });
  });

  it('maps native backend user payloads into the widget profile shape', async () => {
    useAuthStore.getState().setSessionTokens({
      accessToken: 'access-123',
      refreshToken: 'refresh-123',
    });
    fetchMock.mockResolvedValueOnce(createResponse({
      user: {
        user_id: 'user-9',
        email: 'local-user@localhost.local',
        name: 'Local User',
        avatar_url: 'https://example.com/avatar.png',
      },
    }));

    const profile = await getProfile();

    expect(profile).toEqual({
      _id: 'user-9',
      email: 'local-user@localhost.local',
      name: 'Local User',
      imageUrl: 'https://example.com/avatar.png',
      lastActiveWorkspaceId: 'user-9',
      workspaces: [],
    });
  });

  it('refreshes a stored session before giving up on profile restore', async () => {
    useAuthStore.getState().setSessionTokens({
      accessToken: 'expired-access',
      refreshToken: 'refresh-123',
    });
    fetchMock
      .mockResolvedValueOnce(createResponse({ detail: 'Expired' }, false, 401))
      .mockResolvedValueOnce(createResponse({
        access_token: 'renewed-access',
        refresh_token: 'refresh-123',
      }))
      .mockResolvedValueOnce(createResponse({
        data: {
          _id: 'user-1',
          email: 'researcher@localhost.local',
          lastActiveWorkspaceId: 'user-1',
          workspaces: [{ _id: 'user-1', name: 'Researcher' }],
        },
      }));

    const profile = await getProfile();

    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(fetchMock.mock.calls[0]?.[0]).toBe(`${API_PREFIX}/auth/me/unified-context`);
    expect(fetchMock.mock.calls[1]?.[0]).toBe(`${API_PREFIX}/auth/refresh`);
    expect(fetchMock.mock.calls[2]?.[0]).toBe(`${API_PREFIX}/auth/me/unified-context`);
    const firstHeaders = fetchMock.mock.calls[0]?.[1]?.headers as Headers;
    const retriedHeaders = fetchMock.mock.calls[2]?.[1]?.headers as Headers;
    expect(firstHeaders.get('Authorization')).toBe('Bearer expired-access');
    expect(retriedHeaders.get('Authorization')).toBe('Bearer renewed-access');
    expect(profile?._id).toBe('user-1');
    expect(useAuthStore.getState().accessToken).toBe('renewed-access');
  });

  it('stores local session tokens after OTP verification', async () => {
    fetchMock.mockResolvedValueOnce(createResponse({
      access_token: 'fresh-access',
      refresh_token: 'fresh-refresh',
      token_type: 'bearer',
    }));

    await validateOtp('hello@localhost.local', '123456');

    expect(fetchMock).toHaveBeenCalledWith(
      `${API_PREFIX}/auth/otp/verify`,
      expect.objectContaining({
        method: 'POST',
        credentials: 'include',
      }),
    );
    expect(useAuthStore.getState().accessToken).toBe('fresh-access');
    expect(useAuthStore.getState().sessionRefreshToken).toBe('fresh-refresh');
  });
});
