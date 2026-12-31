import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  __resetBackendRecoveryForTests,
  apiFetch,
  handleBackendConnectionLoss,
  resolveApiAssetUrlWithContext,
} from './client';
import { API_PREFIX } from '../config/appConfig';
import { useAuthStore } from '../stores/authStore';

function createResponse(overrides: Partial<Response> = {}): Response {
  return {
    ok: true,
    status: 200,
    json: async () => ({}),
    ...overrides,
  } as Response;
}

async function flushPromises(): Promise<void> {
  await Promise.resolve();
  await Promise.resolve();
}

describe('backend recovery', () => {
  const fetchMock = vi.fn();
  const reloadMock = vi.fn();

  beforeEach(() => {
    vi.stubGlobal('fetch', fetchMock);
    vi.stubGlobal('window', {
      location: {
        reload: reloadMock,
      },
    });
    fetchMock.mockReset();
    reloadMock.mockReset();
    useAuthStore.getState().clearAuth();
    useAuthStore.setState({ mode: 'unknown' });
    useAuthStore.getState().setApiBase('http://localhost:9095');
    __resetBackendRecoveryForTests();
  });

  afterEach(() => {
    __resetBackendRecoveryForTests();
    vi.unstubAllGlobals();
  });

  it('does not reload when an unconfirmed disconnect probes healthy immediately', async () => {
    fetchMock.mockResolvedValueOnce(createResponse());

    handleBackendConnectionLoss();
    await flushPromises();

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0]?.[0]).toContain(`${API_PREFIX}/status`);
    expect(reloadMock).not.toHaveBeenCalled();
  });

  it('reloads after a recoverable backend response once health checks succeed', async () => {
    fetchMock
      .mockResolvedValueOnce(createResponse({ ok: false, status: 503 }))
      .mockResolvedValueOnce(createResponse());

    const res = await apiFetch('/workspaces/ws-1/conversations');
    await flushPromises();

    expect(res.status).toBe(503);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(fetchMock.mock.calls[1]?.[0]).toContain(`${API_PREFIX}/status`);
    expect(reloadMock).toHaveBeenCalledTimes(1);
  });

  it('refreshes the standalone token and retries authorized requests once', async () => {
    useAuthStore.getState().setMode('standalone');
    useAuthStore.getState().setSessionTokens({
      accessToken: 'expired-access',
      refreshToken: 'refresh-123',
    });

    fetchMock
      .mockResolvedValueOnce(createResponse({ ok: false, status: 401 }))
      .mockResolvedValueOnce(createResponse({
        json: async () => ({
          access_token: 'renewed-access',
          refresh_token: 'renewed-refresh',
        }),
      }))
      .mockResolvedValueOnce(createResponse({ json: async () => ({ data: [] }) }));

    const res = await apiFetch('/workspaces/ws-1/conversations');

    expect(res.ok).toBe(true);
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(fetchMock.mock.calls[1]?.[0]).toBe(`${API_PREFIX}/auth/refresh`);
    const firstHeaders = fetchMock.mock.calls[0]?.[1]?.headers as Headers;
    const retriedHeaders = fetchMock.mock.calls[2]?.[1]?.headers as Headers;
    expect(firstHeaders.get('Authorization')).toBe('Bearer expired-access');
    expect(retriedHeaders.get('Authorization')).toBe('Bearer renewed-access');
    expect(useAuthStore.getState().accessToken).toBe('renewed-access');
    expect(useAuthStore.getState().sessionRefreshToken).toBe('renewed-refresh');
  });

  it('refreshes stored session tokens before standalone mode is initialized', async () => {
    useAuthStore.getState().setSessionTokens({
      accessToken: 'expired-access',
      refreshToken: 'refresh-123',
    });

    fetchMock
      .mockResolvedValueOnce(createResponse({ ok: false, status: 401 }))
      .mockResolvedValueOnce(createResponse({
        json: async () => ({
          access_token: 'renewed-access',
          refresh_token: 'renewed-refresh',
        }),
      }))
      .mockResolvedValueOnce(createResponse({ json: async () => ({ data: [] }) }));

    const res = await apiFetch('/auth/me/unified-context');

    expect(res.ok).toBe(true);
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(fetchMock.mock.calls[1]?.[0]).toBe(`${API_PREFIX}/auth/refresh`);
    const retriedHeaders = fetchMock.mock.calls[2]?.[1]?.headers as Headers;
    expect(retriedHeaders.get('Authorization')).toBe('Bearer renewed-access');
    expect(useAuthStore.getState().mode).toBe('unknown');
    expect(useAuthStore.getState().accessToken).toBe('renewed-access');
    expect(useAuthStore.getState().sessionRefreshToken).toBe('renewed-refresh');
  });
});

describe('resolveApiAssetUrlWithContext', () => {
  it('keeps absolute URLs unchanged', () => {
    expect(
      resolveApiAssetUrlWithContext('https://cdn.example.com/video.mp4'),
    ).toBe('https://cdn.example.com/video.mp4');
  });

  it('keeps absolute browser artifact URLs unchanged', () => {
    expect(
      resolveApiAssetUrlWithContext(
        `https://copilot.example.com${API_PREFIX}/browser/artifacts/ws/conv/_browser_debug/default/videos/run.mp4`,
        {
          apiBase: 'https://api.example.com',
          widgetBase: 'https://copilot.example.com/widget/',
        },
      ),
    ).toBe(
      `https://copilot.example.com${API_PREFIX}/browser/artifacts/ws/conv/_browser_debug/default/videos/run.mp4`,
    );
  });

  it('prefers the widget origin for prefixed browser artifact URLs', () => {
    expect(
      resolveApiAssetUrlWithContext(
        `${API_PREFIX}/browser/artifacts/ws/conv/_browser_debug/default/videos/run.mp4`,
        {
          apiBase: 'https://api.example.com',
          widgetBase: 'https://copilot.example.com/widget/',
        },
      ),
    ).toBe(
      `https://copilot.example.com${API_PREFIX}/browser/artifacts/ws/conv/_browser_debug/default/videos/run.mp4`,
    );
  });

  it('uses the current origin when already on the widget origin', () => {
    expect(
      resolveApiAssetUrlWithContext(
        `${API_PREFIX}/browser/artifacts/ws/conv/_browser_debug/default/videos/run.mp4`,
        {
          apiBase: 'https://api.example.com',
          widgetBase: 'https://copilot.example.com/widget/',
          currentOrigin: 'https://copilot.example.com',
        },
      ),
    ).toBe(
      `https://copilot.example.com${API_PREFIX}/browser/artifacts/ws/conv/_browser_debug/default/videos/run.mp4`,
    );
  });

  it('falls back to the api base when no widget origin is configured', () => {
    expect(
      resolveApiAssetUrlWithContext(`${API_PREFIX}/browser/artifacts/ws/conv/video.mp4`, {
        apiBase: 'https://api.example.com/',
      }),
    ).toBe(
      `https://api.example.com${API_PREFIX}/browser/artifacts/ws/conv/video.mp4`,
    );
  });

  it('resolves other root-relative assets against the same chosen origin', () => {
    expect(
      resolveApiAssetUrlWithContext('/uploads/file.png', {
        apiBase: 'https://api.example.com',
        widgetBase: 'https://copilot.example.com',
      }),
    ).toBe('https://copilot.example.com/uploads/file.png');
  });
});
