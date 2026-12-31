import { useCallback, useEffect, useRef, useState } from 'react';
import { Check, Loader2, MessageSquare, Pause, Play, Send, SkipForward, X } from 'lucide-react';
import { apiFetch } from '../../api/client';

const VNC_WIDTH_DEFAULT = 1600;
const VNC_HEIGHT_DEFAULT = 900;
const MAX_VIEWER_HEIGHT = 900;

interface BrowserViewerProps {
  sessionId: string;
  novncUrl: string;
  viewerRefreshVersion?: number;
  onClose: () => void;
  displayWidth?: number;
  displayHeight?: number;
  className?: string;
  viewportMaxHeight?: number;
  onTakeControl?: (sessionId: string) => void;
  onResumeAgent?: (sessionId: string) => void;
}

interface BrowserViewportProps {
  sessionId: string;
  novncUrl: string;
  viewerRefreshVersion?: number;
  displayWidth?: number;
  displayHeight?: number;
  interactive: boolean;
  maxViewerHeight?: number;
  title?: string;
}

interface BrowserSessionPreviewProps {
  sessionId: string;
  novncUrl: string;
  viewerRefreshVersion?: number;
  displayWidth?: number;
  displayHeight?: number;
  selected?: boolean;
  onSelect?: () => void;
}

function BrowserViewport({
  sessionId,
  novncUrl,
  viewerRefreshVersion = 0,
  displayWidth,
  displayHeight,
  interactive,
  maxViewerHeight = MAX_VIEWER_HEIGHT,
  title = 'Browser session',
}: BrowserViewportProps) {
  const vncWidth = displayWidth ?? VNC_WIDTH_DEFAULT;
  const vncHeight = displayHeight ?? VNC_HEIGHT_DEFAULT;
  const [scale, setScale] = useState(1);
  const wrapRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    const ro = new ResizeObserver(([entry]) => {
      const availableWidth = entry.contentRect.width;
      if (availableWidth <= 0) return;

      const widthScale = availableWidth / vncWidth;
      const heightScale = maxViewerHeight / vncHeight;
      setScale(Math.min(widthScale, heightScale, 1));
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [maxViewerHeight, vncHeight, vncWidth]);

  return (
    <div
      className="relative overflow-hidden rounded-[14px] border border-[var(--alias-border-subtle)] bg-black transition-[border-color,box-shadow] duration-200"
    >
      <div
        aria-hidden="true"
        className="absolute inset-0 pointer-events-none rounded-[14px]"
        style={{
          boxShadow:
            '0px 1px 1px 1px inset color-mix(in oklch, var(--alias-surface-base) 22%, transparent), 0px 1px 1px 0px inset color-mix(in oklch, var(--alias-surface-base) 28%, transparent)',
        }}
      />
      <div
        ref={wrapRef}
        className="relative z-0"
        style={{ width: '100%', overflow: 'hidden', height: Math.ceil(vncHeight * scale) }}
      >
        <iframe
          key={`${sessionId}-${novncUrl}-${viewerRefreshVersion}`}
          src={novncUrl}
          sandbox="allow-same-origin allow-scripts"
          title={title}
          style={{
            width: vncWidth,
            height: vncHeight,
            border: 'none',
            display: 'block',
            transform: `scale(${scale})`,
            transformOrigin: 'top left',
            pointerEvents: interactive ? 'auto' : 'none',
          }}
        />
      </div>
    </div>
  );
}

export function BrowserSessionPreview({
  sessionId,
  novncUrl,
  viewerRefreshVersion,
  displayWidth,
  displayHeight,
  selected = false,
  onSelect,
}: BrowserSessionPreviewProps) {
  return (
    <button
      type="button"
      onClick={onSelect}
      className={`w-full overflow-hidden rounded-[16px] border bg-[var(--alias-surface-basesubtle)] text-left transition-all duration-200 ${
        selected
          ? 'border-[var(--alias-border-focus)] shadow-[0px_0px_0px_1px_color-mix(in_oklch,var(--alias-border-focus)_55%,transparent)]'
          : 'border-[var(--alias-border-subtle)] hover:border-[var(--alias-border-focus)]'
      }`}
    >
      <div className="p-2">
        <BrowserViewport
          sessionId={sessionId}
          novncUrl={novncUrl}
          viewerRefreshVersion={viewerRefreshVersion}
          displayWidth={displayWidth}
          displayHeight={displayHeight}
          interactive={false}
          maxViewerHeight={180}
          title={`Browser preview ${sessionId}`}
        />
      </div>
      <div className="border-t border-[var(--alias-border-subtle)] px-3 py-2 text-[11px] text-[var(--alias-text---icons-secondary)]">
        {selected ? 'Selected browser' : 'Click to maximize'}
      </div>
    </button>
  );
}

export function BrowserViewer({
  sessionId,
  novncUrl,
  viewerRefreshVersion,
  onClose,
  displayWidth,
  displayHeight,
  className = '',
  viewportMaxHeight,
  onTakeControl,
  onResumeAgent,
}: BrowserViewerProps) {
  const [interactive, setInteractive] = useState(false);
  const [nudgeOpen, setNudgeOpen] = useState(false);
  const [nudgeText, setNudgeText] = useState('');
  const [nudgeSending, setNudgeSending] = useState(false);
  const [nudgeSent, setNudgeSent] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [resumeText, setResumeText] = useState('');
  const [resuming, setResuming] = useState(false);
  const nudgeInputRef = useRef<HTMLInputElement>(null);
  const resumeInputRef = useRef<HTMLInputElement>(null);
  const failCountRef = useRef(0);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  const handlePause = async () => {
    setNudgeOpen(false);
    setInteractive(true);
    onTakeControl?.(sessionId);
    await apiFetch(`/browser/sessions/${sessionId}/pause`, {
      method: 'POST',
    });
  };

  const handleResume = useCallback(async (message?: string) => {
    if (resuming) return;
    const normalizedMessage = message?.trim() || null;
    setResuming(true);
    try {
      await apiFetch(`/browser/sessions/${sessionId}/resume`, {
        method: 'POST',
        body: JSON.stringify({ message: normalizedMessage }),
      });
      setResumeText('');
      setInteractive(false);
      onResumeAgent?.(sessionId);
    } finally {
      setResuming(false);
    }
  }, [onResumeAgent, resuming, sessionId]);

  const handleStop = useCallback(async () => {
    if (stopping) return;
    setStopping(true);
    try {
      await apiFetch(`/browser/sessions/${sessionId}`, { method: 'DELETE' });
    } catch {
      /* silent */
    }
    onCloseRef.current();
  }, [sessionId, stopping]);

  const handleNudge = useCallback(async () => {
    const text = nudgeText.trim();
    if (!text || nudgeSending) return;
    setNudgeSending(true);
    try {
      await apiFetch(`/browser/sessions/${sessionId}/nudge`, {
        method: 'POST',
        body: JSON.stringify({ message: text }),
      });
      setNudgeText('');
      setNudgeSent(true);
      setTimeout(() => {
        setNudgeSent(false);
        setNudgeOpen(false);
      }, 2500);
    } catch {
      /* silent */
    } finally {
      setNudgeSending(false);
    }
  }, [sessionId, nudgeText, nudgeSending]);

  useEffect(() => {
    if (nudgeOpen) nudgeInputRef.current?.focus();
  }, [nudgeOpen]);

  useEffect(() => {
    if (interactive) resumeInputRef.current?.focus();
  }, [interactive]);

  useEffect(() => {
    if (!sessionId) return;
    failCountRef.current = 0;
    const interval = setInterval(async () => {
      try {
        const res = await apiFetch(`/browser/sessions/${sessionId}/status`);
        if (res.ok) {
          const data = await res.json();
          if (data?.viewer_visible) {
            failCountRef.current = 0;
          } else {
            onCloseRef.current();
          }
        } else {
          failCountRef.current++;
          if (failCountRef.current >= 3) onCloseRef.current();
        }
      } catch {
        failCountRef.current++;
        if (failCountRef.current >= 3) onCloseRef.current();
      }
    }, 5000);
    return () => clearInterval(interval);
  }, [sessionId]);

  const actionButtonClass = 'inline-flex h-8 items-center gap-1.5 rounded-full border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] px-3 text-xs font-medium text-[var(--alias-text---icons-primary)] transition-colors hover:bg-[var(--alias-surface-subtle)]';
  const toggledActionButtonClass = 'inline-flex h-8 items-center gap-1.5 rounded-full border border-[var(--alias-border-focus)] bg-[var(--alias-fill-neutral-neutral)] px-3 text-xs font-medium text-[var(--alias-text---icons-primary)] transition-colors';
  const primaryActionButtonClass = 'inline-flex h-8 shrink-0 items-center justify-center gap-1.5 rounded-full bg-[var(--alias-text---icons-primary)] px-3 text-xs font-medium text-[var(--alias-text---icons-inverse)] transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50';
  const outerShellStyle = interactive
    ? {
        boxShadow:
          '0px 0px 0px 1px color-mix(in oklch, var(--alias-border-focus) 72%, transparent), 0px 0px 0px 4px color-mix(in oklch, var(--alias-border-focus) 20%, transparent), 0px 18px 40px -28px color-mix(in oklch, var(--alias-border-focus) 70%, transparent)',
      }
    : undefined;
  const handleNudgeToggle = () => {
    setNudgeOpen((open) => !open);
  };

  return (
    <div
      className={`my-3 w-full max-w-[1100px] transition-[box-shadow] duration-200 ${interactive ? 'ring-2 ring-[var(--alias-border-focus)] ring-opacity-50 rounded-[16px]' : ''} ${className}`}
      style={outerShellStyle}
    >
      <div className="bg-[var(--alias-surface-basesubtle)] relative overflow-hidden rounded-[16px]">
        <div aria-hidden="true" className="absolute inset-[-0.5px] rounded-[16.5px] border border-[var(--alias-border-subtle)] pointer-events-none" />
        <div className="flex flex-col p-4 sm:p-5">
          <BrowserViewport
            sessionId={sessionId}
            novncUrl={novncUrl}
        viewerRefreshVersion={viewerRefreshVersion}
            displayWidth={displayWidth}
            displayHeight={displayHeight}
            interactive={interactive}
            maxViewerHeight={viewportMaxHeight}
          />

          <div className="mt-3 rounded-[16px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] px-3 py-3">
            {interactive ? (
              <div className="flex flex-col gap-3">
                <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
                  <div className="min-w-0">
                    <p className="text-sm font-medium text-[var(--alias-text---icons-primary)]">
                      You&apos;re controlling the browser
                    </p>
                    <p className="mt-1 text-xs text-[var(--alias-text---icons-tertiary)]">
                      When you&apos;re done, leave an optional handoff note so the agent can continue from your changes.
                    </p>
                  </div>
                  <button
                    onClick={handleStop}
                    disabled={stopping}
                    className="inline-flex h-8 shrink-0 items-center justify-center gap-1.5 self-start rounded-full border border-transparent bg-[#1F1F1F] px-3 text-xs font-medium text-[#F5F5F5] transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-60"
                  >
                    {stopping ? (
                      <><Loader2 className="size-3.5 animate-spin" /> Stopping...</>
                    ) : (
                      <><X className="size-3.5" /> Stop</>
                    )}
                  </button>
                </div>

                <div className="flex min-w-0 flex-1 flex-col gap-2 rounded-[14px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] px-3 py-3">
                  <label
                    htmlFor={`resume-note-${sessionId}`}
                    className="text-xs font-medium text-[var(--alias-text---icons-secondary)]"
                  >
                    Handoff note
                  </label>
                  <div className="flex min-w-0 flex-col gap-2 lg:flex-row lg:items-center">
                    <input
                      id={`resume-note-${sessionId}`}
                      ref={resumeInputRef}
                      type="text"
                      value={resumeText}
                      onChange={(e) => setResumeText(e.target.value)}
                      onKeyDown={(e) => { if (e.key === 'Enter') handleResume(resumeText.trim() || undefined); }}
                      placeholder="Optional, e.g. signed in and opened billing settings"
                      className="basis-0 grow min-w-px rounded-[10px] border border-transparent bg-transparent px-0 text-sm text-[var(--alias-text---icons-primary)] outline-none placeholder:text-[var(--alias-text---icons-tertiary)]"
                    />
                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        onClick={() => handleResume(resumeText.trim() || undefined)}
                        disabled={resuming}
                        className={primaryActionButtonClass}
                      >
                        {resuming ? (
                          <><Loader2 className="size-3.5 animate-spin" /> Resuming...</>
                        ) : (
                          <><Play className="size-3.5" /> Resume agent</>
                        )}
                      </button>
                      <button
                        onClick={() => handleResume()}
                        disabled={resuming}
                        className={actionButtonClass}
                      >
                        <SkipForward className="size-3.5" /> Resume without note
                      </button>
                    </div>
                  </div>
                </div>
              </div>
            ) : (
              <div className={`flex flex-col gap-3 lg:flex-row lg:justify-between ${nudgeOpen ? 'lg:items-start' : 'lg:items-center'}`}>
                <div className="flex min-w-0 flex-1 flex-col gap-2">
                  <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-2">
                    <p className="text-sm font-medium text-[var(--alias-text---icons-primary)]">
                      Agent is driving the browser
                    </p>
                    <span
                      className="text-xs text-[var(--alias-text---icons-tertiary)]"
                      title="Take over to work directly, or leave a note if you want the agent to adjust course."
                    >
                      Take over, or nudge with a note.
                    </span>
                    <div className="flex items-center gap-2">
                      <button
                        onClick={handlePause}
                        className={primaryActionButtonClass}
                      >
                        <Pause className="size-3.5" /> Take control
                      </button>
                      <button
                        onClick={handleNudgeToggle}
                        className={nudgeOpen ? toggledActionButtonClass : actionButtonClass}
                      >
                        <MessageSquare className="size-3.5" /> Nudge agent
                      </button>
                    </div>
                  </div>

                  {nudgeOpen && (
                    <div className="flex min-w-0 flex-1 flex-col gap-2 rounded-[14px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] px-3 py-3">
                      <label
                        htmlFor={`nudge-note-${sessionId}`}
                        className="text-xs font-medium text-[var(--alias-text---icons-secondary)]"
                      >
                        Agent note
                      </label>
                      <div className="flex min-w-0 flex-col gap-2 lg:flex-row lg:items-center">
                        <input
                          id={`nudge-note-${sessionId}`}
                          ref={nudgeInputRef}
                          type="text"
                          value={nudgeText}
                          onChange={(e) => setNudgeText(e.target.value)}
                          onKeyDown={(e) => { if (e.key === 'Enter') handleNudge(); }}
                          placeholder="Tell the agent what to do differently..."
                          className="basis-0 grow min-w-px rounded-[10px] border border-transparent bg-transparent px-0 text-sm text-[var(--alias-text---icons-primary)] outline-none placeholder:text-[var(--alias-text---icons-tertiary)]"
                        />
                        <button
                          onClick={handleNudge}
                          disabled={!nudgeText.trim() || nudgeSending || nudgeSent}
                          className={primaryActionButtonClass}
                        >
                          {nudgeSending ? (
                            <>Sending...</>
                          ) : nudgeSent ? (
                            <><Check className="size-3.5" /> Sent</>
                          ) : (
                            <><Send className="size-3.5" /> Send note</>
                          )}
                        </button>
                      </div>
                    </div>
                  )}
                </div>

                <button
                  onClick={handleStop}
                  disabled={stopping}
                  className="inline-flex h-8 shrink-0 items-center justify-center gap-1.5 self-start rounded-full border border-transparent bg-[#1F1F1F] px-3 text-xs font-medium text-[#F5F5F5] transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-60"
                >
                  {stopping ? (
                    <><Loader2 className="size-3.5 animate-spin" /> Stopping...</>
                  ) : (
                    <><X className="size-3.5" /> Stop</>
                  )}
                </button>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
