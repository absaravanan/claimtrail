import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  getStoredWorkspaceId,
  resolveWorkspaceIdForProfile,
  storeWorkspaceId,
} from './authWorkspace';

function createWindowStub(initial: Record<string, string> = {}) {
  const storage = new Map(Object.entries(initial));

  return {
    localStorage: {
      getItem: (key: string) => storage.get(key) ?? null,
      setItem: (key: string, value: string) => {
        storage.set(key, value);
      },
      removeItem: (key: string) => {
        storage.delete(key);
      },
    },
  };
}

describe('auth workspace helpers', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('prefers the stored workspace when it is still available', () => {
    vi.stubGlobal('window', createWindowStub({ 'copilot:last-workspace-id': 'ws-2' }));

    const workspaceId = resolveWorkspaceIdForProfile({
      lastActiveWorkspaceId: 'ws-1',
      workspaces: [{ _id: 'ws-1' }, { _id: 'ws-2' }],
    });

    expect(workspaceId).toBe('ws-2');
  });

  it('falls back to the profile workspace when the stored one is no longer available', () => {
    vi.stubGlobal('window', createWindowStub({ 'copilot:last-workspace-id': 'ws-missing' }));

    const workspaceId = resolveWorkspaceIdForProfile({
      lastActiveWorkspaceId: 'ws-1',
      workspaces: [{ _id: 'ws-1' }, { _id: 'ws-2' }],
    });

    expect(workspaceId).toBe('ws-1');
  });

  it('stores and clears the workspace id in local storage', () => {
    vi.stubGlobal('window', createWindowStub());

    storeWorkspaceId('ws-9');
    expect(getStoredWorkspaceId()).toBe('ws-9');

    storeWorkspaceId(null);
    expect(getStoredWorkspaceId()).toBeNull();
  });
});
