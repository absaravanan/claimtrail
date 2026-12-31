import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';

import { BrowserSessionsPanel } from './BrowserSessionsPanel';

vi.mock('./BrowserViewer', () => ({
  BrowserViewer: ({
    sessionId,
    className,
    viewerRefreshVersion,
  }: {
    sessionId: string;
    className?: string;
    viewerRefreshVersion?: number;
  }) => (
    <div
      data-viewer={sessionId}
      data-class-name={className}
      data-viewer-refresh-version={viewerRefreshVersion ?? 0}
    >
      Viewer {sessionId}
    </div>
  ),
  BrowserSessionPreview: ({
    sessionId,
    selected,
    viewerRefreshVersion,
  }: {
    sessionId: string;
    selected?: boolean;
    viewerRefreshVersion?: number;
  }) => (
    <div
      data-preview={sessionId}
      data-selected={selected ? 'true' : 'false'}
      data-viewer-refresh-version={viewerRefreshVersion ?? 0}
    >
      Preview {sessionId}
    </div>
  ),
}));

describe('BrowserSessionsPanel', () => {
  it('renders minimized previews for each browser session by default', () => {
    const html = renderToStaticMarkup(
      <BrowserSessionsPanel
        sessions={[
          {
            sessionId: 'conv-1--browser-sandals',
            novncUrl: 'https://example.com/novnc/sandals',
            displayWidth: 1280,
            displayHeight: 720,
            viewerRefreshVersion: 2,
          },
          {
            sessionId: 'conv-1--browser-shoes',
            novncUrl: 'https://example.com/novnc/shoes',
            displayWidth: 1280,
            displayHeight: 720,
            viewerRefreshVersion: 0,
          },
        ]}
        focusedSessionId="conv-1--browser-sandals"
        browserLayoutMode="minimized"
        onMaximizeSession={() => {}}
        onMinimizeSessions={() => {}}
        onCloseSession={() => {}}
      />,
    );

    expect(html.match(/data-viewer=/g)).toBeNull();
    expect(html.match(/data-preview=/g)).toHaveLength(2);
    expect(html).toContain('Browser 1: sandals');
    expect(html).toContain('Browser 2: shoes');
    expect(html).toContain('All browsers start minimized');
    expect(html).toContain('aria-label="Maximize browser session"');
    expect(html).toContain('data-viewer-refresh-version="2"');
  });

  it('renders a single maximized browser with previews for all sessions', () => {
    const html = renderToStaticMarkup(
      <BrowserSessionsPanel
        sessions={[
          {
            sessionId: 'conv-1--browser-sandals',
            novncUrl: 'https://example.com/novnc/sandals',
            displayWidth: 1280,
            displayHeight: 720,
            viewerRefreshVersion: 3,
          },
          {
            sessionId: 'conv-1--browser-shoes',
            novncUrl: 'https://example.com/novnc/shoes',
            displayWidth: 1280,
            displayHeight: 720,
            viewerRefreshVersion: 1,
          },
        ]}
        focusedSessionId="conv-1--browser-sandals"
        browserLayoutMode="maximized"
        onMaximizeSession={() => {}}
        onMinimizeSessions={() => {}}
        onCloseSession={() => {}}
      />,
    );

    expect(html.match(/data-viewer=/g)).toHaveLength(1);
    expect(html.match(/data-preview=/g)).toHaveLength(2);
    expect(html).toContain('Maximized');
    expect(html).toContain('aria-label="Minimize browser session"');
    expect(html).toContain('Only one browser stays maximized');
    expect(html).toContain('Browser 2: shoes');
    expect(html).toContain('data-viewer-refresh-version="3"');
    expect(html).toContain('data-viewer-refresh-version="1"');
  });

  it('always renders a single session in maximized mode', () => {
    const html = renderToStaticMarkup(
      <BrowserSessionsPanel
        sessions={[
          {
            sessionId: 'conv-1--browser-sandals',
            novncUrl: 'https://example.com/novnc/sandals',
            displayWidth: 1280,
            displayHeight: 720,
          },
        ]}
        focusedSessionId="conv-1--browser-sandals"
        browserLayoutMode="minimized"
        onMaximizeSession={() => {}}
        onMinimizeSessions={() => {}}
        onCloseSession={() => {}}
      />,
    );

    expect(html.match(/data-viewer=/g)).toHaveLength(1);
    expect(html).toContain('Maximized');
    expect(html).not.toContain('Browser sessions');
    expect(html).not.toContain('aria-label="Minimize browser session"');
  });

  it('renders a single session in maximized mode when requested', () => {
    const html = renderToStaticMarkup(
      <BrowserSessionsPanel
        sessions={[
          {
            sessionId: 'conv-1--browser-sandals',
            novncUrl: 'https://example.com/novnc/sandals',
            displayWidth: 1280,
            displayHeight: 720,
          },
        ]}
        focusedSessionId="conv-1--browser-sandals"
        browserLayoutMode="maximized"
        onMaximizeSession={() => {}}
        onMinimizeSessions={() => {}}
        onCloseSession={() => {}}
      />,
    );

    expect(html.match(/data-viewer=/g)).toHaveLength(1);
    expect(html).toContain('Maximized');
    expect(html).not.toContain('aria-label="Minimize browser session"');
    expect(html).not.toContain('Browser sessions');
  });
});
