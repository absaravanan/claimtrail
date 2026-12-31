import { beforeEach, describe, expect, it } from 'vitest';

import { useChatStore } from './chatStore';

describe('chatStore browser sessions', () => {
  beforeEach(() => {
    useChatStore.getState().reset();
  });

  it('upserts browser sessions and keeps the first focused session by default', () => {
    useChatStore.getState().upsertBrowserSession({
      sessionId: 'sess-1',
      novncUrl: 'https://example.com/novnc/1',
      displayWidth: 1280,
      displayHeight: 720,
    });
    useChatStore.getState().upsertBrowserSession({
      sessionId: 'sess-2',
      novncUrl: 'https://example.com/novnc/2',
      displayWidth: 1280,
      displayHeight: 720,
    });

    const state = useChatStore.getState();
    expect(state.browserSessions.map((session) => session.sessionId)).toEqual([
      'sess-2',
      'sess-1',
    ]);
    expect(state.focusedBrowserSessionId).toBe('sess-1');
    expect(state.browserLayoutMode).toBe('maximized');
  });

  it('opens a single upserted browser session in maximized mode by default', () => {
    useChatStore.getState().upsertBrowserSession({
      sessionId: 'sess-1',
      novncUrl: 'https://example.com/novnc/1',
      displayWidth: 1280,
      displayHeight: 720,
    });

    const state = useChatStore.getState();
    expect(state.browserSessions.map((session) => session.sessionId)).toEqual([
      'sess-1',
    ]);
    expect(state.focusedBrowserSessionId).toBe('sess-1');
    expect(state.browserLayoutMode).toBe('maximized');
  });

  it('opens a single set browser session in maximized mode by default', () => {
    useChatStore.getState().setBrowserSessions([
      { sessionId: 'sess-1', novncUrl: 'https://example.com/novnc/1' },
    ]);

    const state = useChatStore.getState();
    expect(state.browserSessions.map((session) => session.sessionId)).toEqual([
      'sess-1',
    ]);
    expect(state.focusedBrowserSessionId).toBe('sess-1');
    expect(state.browserLayoutMode).toBe('maximized');
  });

  it('removes focused sessions and falls back to the next available session', () => {
    useChatStore.getState().setBrowserSessions([
      { sessionId: 'sess-1', novncUrl: 'https://example.com/novnc/1' },
      { sessionId: 'sess-2', novncUrl: 'https://example.com/novnc/2' },
    ]);
    useChatStore.getState().setFocusedBrowserSessionId('sess-2');

    useChatStore.getState().removeBrowserSession('sess-2');

    const state = useChatStore.getState();
    expect(state.browserSessions.map((session) => session.sessionId)).toEqual([
      'sess-1',
    ]);
    expect(state.focusedBrowserSessionId).toBe('sess-1');
    expect(state.browserLayoutMode).toBe('maximized');
  });

  it('clears all browser sessions', () => {
    useChatStore.getState().setBrowserSessions([
      { sessionId: 'sess-1', novncUrl: 'https://example.com/novnc/1' },
    ]);

    useChatStore.getState().clearBrowserSessions();

    const state = useChatStore.getState();
    expect(state.browserSessions).toEqual([]);
    expect(state.focusedBrowserSessionId).toBeNull();
    expect(state.browserLayoutMode).toBe('minimized');
  });

  it('maximizes the selected session when the user takes control', () => {
    useChatStore.getState().setBrowserSessions([
      { sessionId: 'sess-1', novncUrl: 'https://example.com/novnc/1' },
      { sessionId: 'sess-2', novncUrl: 'https://example.com/novnc/2' },
    ]);

    useChatStore.getState().maximizeBrowserSession('sess-2');

    const state = useChatStore.getState();
    expect(state.focusedBrowserSessionId).toBe('sess-2');
    expect(state.browserLayoutMode).toBe('maximized');
  });

  it('minimizes the layout back to previews when agent control resumes', () => {
    useChatStore.getState().setBrowserSessions([
      { sessionId: 'sess-1', novncUrl: 'https://example.com/novnc/1' },
      { sessionId: 'sess-2', novncUrl: 'https://example.com/novnc/2' },
    ]);
    useChatStore.getState().maximizeBrowserSession('sess-1');

    useChatStore.getState().minimizeBrowserSessions();

    const state = useChatStore.getState();
    expect(state.focusedBrowserSessionId).toBe('sess-1');
    expect(state.browserLayoutMode).toBe('minimized');
  });

  it('keeps a single session maximized when minimizing is requested', () => {
    useChatStore.getState().setBrowserSessions([
      { sessionId: 'sess-1', novncUrl: 'https://example.com/novnc/1' },
    ]);

    useChatStore.getState().minimizeBrowserSessions();

    const state = useChatStore.getState();
    expect(state.focusedBrowserSessionId).toBe('sess-1');
    expect(state.browserLayoutMode).toBe('maximized');
  });

  it('keeps the remaining session maximized when a multi-session view drops to one', () => {
    useChatStore.getState().setBrowserSessions([
      { sessionId: 'sess-1', novncUrl: 'https://example.com/novnc/1' },
      { sessionId: 'sess-2', novncUrl: 'https://example.com/novnc/2' },
    ]);
    useChatStore.getState().maximizeBrowserSession('sess-2');

    useChatStore.getState().removeBrowserSession('sess-2');

    const state = useChatStore.getState();
    expect(state.browserSessions.map((session) => session.sessionId)).toEqual([
      'sess-1',
    ]);
    expect(state.focusedBrowserSessionId).toBe('sess-1');
    expect(state.browserLayoutMode).toBe('maximized');
  });

  it('allows a single session to be manually maximized', () => {
    useChatStore.getState().setBrowserSessions([
      { sessionId: 'sess-1', novncUrl: 'https://example.com/novnc/1' },
    ]);

    useChatStore.getState().maximizeBrowserSession('sess-1');

    const state = useChatStore.getState();
    expect(state.focusedBrowserSessionId).toBe('sess-1');
    expect(state.browserLayoutMode).toBe('maximized');
  });

  it('bumps the viewer refresh version when a browser resume explicitly requests a refresh', () => {
    useChatStore.getState().setBrowserSessions([
      { sessionId: 'sess-1', novncUrl: 'https://example.com/novnc/1' },
    ]);

    useChatStore.getState().refreshBrowserSession('sess-1');

    const state = useChatStore.getState();
    expect(state.browserSessions).toEqual([
      {
        sessionId: 'sess-1',
        novncUrl: 'https://example.com/novnc/1',
        viewerRefreshVersion: 1,
      },
    ]);
  });

  it('bumps the viewer refresh version when an existing session is re-announced', () => {
    useChatStore.getState().setBrowserSessions([
      { sessionId: 'sess-1', novncUrl: 'https://example.com/novnc/1' },
    ]);

    useChatStore.getState().upsertBrowserSession({
      sessionId: 'sess-1',
      novncUrl: 'https://example.com/novnc/1',
      displayWidth: 1440,
      displayHeight: 900,
    });

    const state = useChatStore.getState();
    expect(state.browserSessions).toEqual([
      {
        sessionId: 'sess-1',
        novncUrl: 'https://example.com/novnc/1',
        displayWidth: 1440,
        displayHeight: 900,
        viewerRefreshVersion: 1,
      },
    ]);
  });

  it('preserves the viewer refresh version when sessions are recovered from the backend', () => {
    useChatStore.getState().setBrowserSessions([
      { sessionId: 'sess-1', novncUrl: 'https://example.com/novnc/1' },
    ]);
    useChatStore.getState().refreshBrowserSession('sess-1');

    useChatStore.getState().setBrowserSessions([
      {
        sessionId: 'sess-1',
        novncUrl: 'https://example.com/novnc/1',
        displayWidth: 1600,
        displayHeight: 900,
      },
    ]);

    const state = useChatStore.getState();
    expect(state.browserSessions).toEqual([
      {
        sessionId: 'sess-1',
        novncUrl: 'https://example.com/novnc/1',
        displayWidth: 1600,
        displayHeight: 900,
        viewerRefreshVersion: 1,
      },
    ]);
  });
});

describe('chatStore conversation titles', () => {
  beforeEach(() => {
    useChatStore.getState().reset();
  });

  it('adds a missing conversation when a title update arrives before list refresh', () => {
    useChatStore.getState().updateConversationTitle(
      'conv-new',
      'Upload file in browser',
      '2026-04-03T10:05:00',
    );

    const state = useChatStore.getState();
    expect(state.conversations).toEqual([
      {
        id: 'conv-new',
        title: 'Upload file in browser',
        updated_at: '2026-04-03T10:05:00',
      },
    ]);
  });

  it('updates an existing conversation title from SSE events', () => {
    useChatStore.getState().setConversations([
      {
        id: 'conv-1',
        title: 'New chat',
        created_at: '2026-04-03T10:00:00',
        updated_at: '2026-04-03T10:00:00',
      },
    ]);

    useChatStore.getState().updateConversationTitle(
      'conv-1',
      'Upload file in browser',
      '2026-04-03T10:05:00',
    );

    const state = useChatStore.getState();
    expect(state.conversations).toEqual([
      {
        id: 'conv-1',
        title: 'Upload file in browser',
        created_at: '2026-04-03T10:00:00',
        updated_at: '2026-04-03T10:05:00',
      },
    ]);
  });
});
