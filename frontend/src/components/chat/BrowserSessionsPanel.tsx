import { Maximize2, Minimize2 } from 'lucide-react';
import type { BrowserLayoutMode, BrowserSession } from '../../stores/chatStore';
import { BrowserSessionPreview, BrowserViewer } from './BrowserViewer';

interface BrowserSessionsPanelProps {
  sessions: BrowserSession[];
  focusedSessionId: string | null;
  browserLayoutMode: BrowserLayoutMode;
  onMaximizeSession: (sessionId: string) => void;
  onMinimizeSessions: () => void;
  onCloseSession: (sessionId: string) => void;
}

export function BrowserSessionsPanel({
  sessions,
  focusedSessionId,
  browserLayoutMode,
  onMaximizeSession,
  onMinimizeSessions,
  onCloseSession,
}: BrowserSessionsPanelProps) {
  if (sessions.length === 0) return null;

  const orderedSessions = [...sessions].sort((left, right) => {
    if (left.sessionId === focusedSessionId) return -1;
    if (right.sessionId === focusedSessionId) return 1;
    return 0;
  });

  const formatSessionLabel = (sessionId: string, index: number) => {
    const suffix = sessionId.split('--browser-')[1] ?? sessionId;
    const humanizedSuffix = suffix.replace(/[-_]+/g, ' ').trim();
    return humanizedSuffix
      ? `Browser ${index + 1}: ${humanizedSuffix}`
      : `Browser ${index + 1}`;
  };

  const primarySession = orderedSessions[0];
  const hasMultipleSessions = orderedSessions.length > 1;
  const isMaximized = browserLayoutMode === 'maximized' || !hasMultipleSessions;

  return (
    <div className="my-3 flex w-full max-w-[1400px] flex-col gap-4">
      {isMaximized && (
        <section className="min-w-0">
          <div className="mb-2 flex items-center justify-between gap-3 px-1">
            <div className="min-w-0">
              <p className="truncate text-sm font-medium text-[var(--alias-text---icons-primary)]">
                {formatSessionLabel(primarySession.sessionId, 0)}
              </p>
              <p className="truncate text-xs text-[var(--alias-text---icons-tertiary)]">
                {primarySession.sessionId}
              </p>
            </div>
            <div className="flex shrink-0 items-center gap-2">
              <span className="rounded-full border border-[var(--alias-border-focus)] bg-[var(--alias-fill-neutral-neutral)] px-2.5 py-1 text-[11px] font-medium text-[var(--alias-text---icons-secondary)]">
                Maximized
              </span>
              {hasMultipleSessions && (
                <button
                  type="button"
                  onClick={onMinimizeSessions}
                  aria-label="Minimize browser session"
                  title="Minimize browser session"
                  className="inline-flex size-7 items-center justify-center rounded-full border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] text-[var(--alias-text---icons-secondary)] transition-colors hover:border-[var(--alias-border-focus)] hover:text-[var(--alias-text---icons-primary)]"
                >
                  <Minimize2 className="size-3.5" />
                </button>
              )}
            </div>
          </div>
          <BrowserViewer
            sessionId={primarySession.sessionId}
            novncUrl={primarySession.novncUrl}
            viewerRefreshVersion={primarySession.viewerRefreshVersion}
            onClose={() => onCloseSession(primarySession.sessionId)}
            displayWidth={primarySession.displayWidth}
            displayHeight={primarySession.displayHeight}
            viewportMaxHeight={1100}
            onTakeControl={onMaximizeSession}
            onResumeAgent={() => onMinimizeSessions()}
            className="my-0 max-w-none"
          />
        </section>
      )}

      {hasMultipleSessions && (
      <section className="min-w-0">
        <div className="mb-3 flex items-center justify-between gap-3 px-1">
          <div>
            <p className="text-sm font-medium text-[var(--alias-text---icons-primary)]">
              Browser sessions
            </p>
            <p className="text-xs text-[var(--alias-text---icons-tertiary)]">
              {isMaximized
                ? 'Only one browser stays maximized. Pick another preview to switch.'
                : 'All browsers start minimized. Click a preview to maximize it.'}
            </p>
          </div>
        </div>
        <div className="flex flex-wrap items-start gap-4">
          {orderedSessions.map((session, index) => {
            const isFocused = session.sessionId === primarySession.sessionId;
            return (
              <div
                key={session.sessionId}
                className="min-w-0 w-full sm:w-[360px] sm:max-w-[360px]"
              >
                <div className="mb-2 flex items-center justify-between gap-3 px-1">
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium text-[var(--alias-text---icons-primary)]">
                      {formatSessionLabel(session.sessionId, index)}
                    </p>
                    <p className="truncate text-xs text-[var(--alias-text---icons-tertiary)]">
                      {session.sessionId}
                    </p>
                  </div>
                  {isMaximized && isFocused ? (
                    <span className="shrink-0 rounded-full border border-[var(--alias-border-focus)] bg-[var(--alias-fill-neutral-neutral)] px-2.5 py-1 text-[11px] font-medium text-[var(--alias-text---icons-secondary)]">
                      Maximized
                    </span>
                  ) : (
                    <button
                      type="button"
                      onClick={() => onMaximizeSession(session.sessionId)}
                      aria-label="Maximize browser session"
                      title="Maximize browser session"
                      className="inline-flex size-7 shrink-0 items-center justify-center rounded-full border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] text-[var(--alias-text---icons-secondary)] transition-colors hover:border-[var(--alias-border-focus)] hover:text-[var(--alias-text---icons-primary)]"
                    >
                      <Maximize2 className="size-3.5" />
                    </button>
                  )}
                </div>
                <BrowserSessionPreview
                  sessionId={session.sessionId}
                  novncUrl={session.novncUrl}
                  viewerRefreshVersion={session.viewerRefreshVersion}
                  displayWidth={session.displayWidth}
                  displayHeight={session.displayHeight}
                  selected={isFocused}
                  onSelect={() => onMaximizeSession(session.sessionId)}
                />
              </div>
            );
          })}
        </div>
      </section>
      )}
    </div>
  );
}
