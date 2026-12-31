import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { Ellipsis, MessageSquare, RotateCcw, ThumbsDown, ThumbsUp } from 'lucide-react';
import { createPortal } from 'react-dom';
import {
  getMessageFeedback,
  type MessageFeedback,
  upsertMessageFeedback,
  type MessageReaction,
} from '../../api/chat';

interface MessageFeedbackControlsProps {
  workspaceId: string;
  conversationId: string;
  messageId: string;
  createdAt?: string | null;
  elapsedMs?: number | null;
  onRetry?: (() => void) | undefined;
  retryDisabled?: boolean;
  leadingAction?: ReactNode;
}

function formatElapsed(ms: number): string {
  if (ms < 0 || !Number.isFinite(ms)) return '';
  if (ms < 1000) return `${Math.max(1, Math.round(ms))}ms`;
  const seconds = ms / 1000;
  if (seconds < 10) return `${seconds.toFixed(1)}s`;
  if (seconds < 60) return `${Math.round(seconds)}s`;
  const minutes = Math.floor(seconds / 60);
  const remSeconds = Math.round(seconds - minutes * 60);
  return remSeconds ? `${minutes}m ${remSeconds}s` : `${minutes}m`;
}

type ComposerMode = 'comment' | null;

type CachedMessageFeedback = {
  reaction: MessageReaction;
  comment: string;
};

const feedbackCache = new Map<string, CachedMessageFeedback>();
const feedbackInflight = new Map<string, Promise<CachedMessageFeedback>>();

function getFeedbackCacheKey(workspaceId: string, conversationId: string, messageId: string): string {
  return `${workspaceId}:${conversationId}:${messageId}`;
}

function normalizeFeedback(feedback: MessageFeedback | null): CachedMessageFeedback {
  return {
    reaction: feedback?.reaction ?? null,
    comment: feedback?.comment ?? '',
  };
}

export function MessageFeedbackControls({
  workspaceId,
  conversationId,
  messageId,
  elapsedMs,
  onRetry,
  retryDisabled = false,
  leadingAction,
}: MessageFeedbackControlsProps) {
  const elapsedLabel = typeof elapsedMs === 'number' && Number.isFinite(elapsedMs) && elapsedMs > 0
    ? formatElapsed(elapsedMs)
    : null;
  const [reaction, setReaction] = useState<MessageReaction>(null);
  const [comment, setComment] = useState('');
  const [mode, setMode] = useState<ComposerMode>(null);
  const [draft, setDraft] = useState('');
  const [isMenuOpen, setIsMenuOpen] = useState(false);
  const [menuPosition, setMenuPosition] = useState<{ bottom: number; right: number } | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [statusText, setStatusText] = useState<string | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const mountedRef = useRef(true);
  const canUseApi = useMemo(
    () => Boolean(workspaceId && conversationId && messageId),
    [workspaceId, conversationId, messageId],
  );
  const feedbackCacheKey = useMemo(
    () => (canUseApi ? getFeedbackCacheKey(workspaceId, conversationId, messageId) : null),
    [canUseApi, workspaceId, conversationId, messageId],
  );

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    if (!feedbackCacheKey) return;
    const cached = feedbackCache.get(feedbackCacheKey);
    if (!cached) return;
    setReaction(cached.reaction);
    setComment(cached.comment);
  }, [feedbackCacheKey]);

  const hydrateFeedback = async (): Promise<CachedMessageFeedback | null> => {
    if (!canUseApi || !feedbackCacheKey) return null;

    const cached = feedbackCache.get(feedbackCacheKey);
    if (cached) {
      return cached;
    }

    const existingRequest = feedbackInflight.get(feedbackCacheKey);
    if (existingRequest) {
      return existingRequest;
    }

    setIsLoading(true);
    const request = getMessageFeedback(workspaceId, conversationId, messageId)
      .then((data) => {
        const normalized = normalizeFeedback(data);
        feedbackCache.set(feedbackCacheKey, normalized);
        if (mountedRef.current) {
          setReaction(normalized.reaction);
          setComment(normalized.comment);
        }
        return normalized;
      })
      .finally(() => {
        feedbackInflight.delete(feedbackCacheKey);
        if (mountedRef.current) {
          setIsLoading(false);
        }
      });

    feedbackInflight.set(feedbackCacheKey, request);
    return request;
  };

  useEffect(() => {
    if (!isMenuOpen) return;

    const updateMenuPosition = () => {
      const triggerRect = triggerRef.current?.getBoundingClientRect();
      if (!triggerRect) {
        setMenuPosition(null);
        return;
      }
      setMenuPosition({
        bottom: Math.max(8, window.innerHeight - triggerRect.top + 8),
        right: Math.max(8, window.innerWidth - triggerRect.right),
      });
    };

    updateMenuPosition();

    const handlePointerDown = (event: MouseEvent) => {
      const target = event.target as Node;
      if (menuRef.current?.contains(target) || triggerRef.current?.contains(target)) {
        return;
      }
      setIsMenuOpen(false);
    };

    const handleScrollOrResize = () => {
      updateMenuPosition();
    };

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setIsMenuOpen(false);
      }
    };

    document.addEventListener('mousedown', handlePointerDown);
    document.addEventListener('keydown', handleKeyDown);
    window.addEventListener('resize', handleScrollOrResize);
    window.addEventListener('scroll', handleScrollOrResize, true);
    return () => {
      document.removeEventListener('mousedown', handlePointerDown);
      document.removeEventListener('keydown', handleKeyDown);
      window.removeEventListener('resize', handleScrollOrResize);
      window.removeEventListener('scroll', handleScrollOrResize, true);
    };
  }, [isMenuOpen]);

  useEffect(() => {
    if (!mode) return;

    textareaRef.current?.focus();

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setMode(null);
        setDraft('');
      }
    };

    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [mode]);

  const saveReaction = async (targetReaction: Exclude<MessageReaction, null>) => {
    if (!canUseApi) return;
    const existing = await hydrateFeedback();
    const previous = existing?.reaction ?? reaction;
    const nextReaction: MessageReaction = previous === targetReaction ? null : targetReaction;
    setReaction(nextReaction);
    setStatusText(null);
    setIsLoading(true);
    const saved = await upsertMessageFeedback(workspaceId, conversationId, messageId, {
      reaction: nextReaction,
    });
    setIsLoading(false);
    if (!saved) {
      setReaction(previous);
      setStatusText('Could not save feedback. Please retry.');
      return;
    }
    const normalized = normalizeFeedback(saved);
    if (feedbackCacheKey) {
      feedbackCache.set(feedbackCacheKey, normalized);
    }
    setComment(normalized.comment);
    setStatusText('Feedback saved.');
  };

  const openComposer = async (nextMode: ComposerMode) => {
    setIsMenuOpen(false);
    if (nextMode === 'comment') {
      const existing = await hydrateFeedback();
      setDraft(existing?.comment ?? comment);
    } else {
      setDraft('');
    }
    setMode(nextMode);
    setStatusText(null);
  };

  const submitDraft = async () => {
    if (!mode || !canUseApi) return;
    const text = draft.trim();
    if (!text) return;
    setIsLoading(true);
    const payload = { comment: text };
    const saved = await upsertMessageFeedback(workspaceId, conversationId, messageId, payload);
    setIsLoading(false);
    if (!saved) {
      setStatusText('Could not save feedback. Please retry.');
      return;
    }
    const normalized = normalizeFeedback(saved);
    if (feedbackCacheKey) {
      feedbackCache.set(feedbackCacheKey, normalized);
    }
    setReaction(normalized.reaction);
    setComment(normalized.comment);
    setStatusText('Comment saved.');
    setMode(null);
    setDraft('');
  };

  const ghostButtonBase =
    "inline-flex items-center justify-center size-[28px] rounded-[8px] text-[var(--alias-text---icons-tertiary)] transition-colors hover:bg-[var(--alias-surface-subtle)] hover:text-[var(--alias-text---icons-primary)] disabled:opacity-40 disabled:hover:bg-transparent disabled:hover:text-[var(--alias-text---icons-tertiary)]";
  const ghostButtonActive = "bg-[var(--alias-surface-subtle)] text-[var(--alias-text---icons-primary)]";

  return (
    <div className="mt-[2px] -ml-[6px]">
      <div className="flex items-center gap-[2px] flex-wrap">
        {leadingAction}
        <button
          type="button"
          title="Good response"
          aria-label="Like response"
          aria-pressed={reaction === 'like'}
          disabled={isLoading || !canUseApi}
          onClick={() => { void saveReaction('like'); }}
          className={`${ghostButtonBase} ${reaction === 'like' ? ghostButtonActive : ''}`}
        >
          <ThumbsUp className="size-[15px]" strokeWidth={1.75} />
        </button>
        <button
          type="button"
          title="Bad response"
          aria-label="Dislike response"
          aria-pressed={reaction === 'dislike'}
          disabled={isLoading || !canUseApi}
          onClick={() => { void saveReaction('dislike'); }}
          className={`${ghostButtonBase} ${reaction === 'dislike' ? ghostButtonActive : ''}`}
        >
          <ThumbsDown className="size-[15px]" strokeWidth={1.75} />
        </button>
        <button
          type="button"
          title="Retry"
          aria-label="Retry with same prompt"
          disabled={retryDisabled || !onRetry}
          onClick={() => onRetry?.()}
          className={ghostButtonBase}
        >
          <RotateCcw className="size-[15px]" strokeWidth={1.75} />
        </button>
        <button
          ref={triggerRef}
          type="button"
          title="More actions"
          aria-label="Show message details"
          aria-haspopup="menu"
          aria-expanded={isMenuOpen}
          disabled={!canUseApi}
          onClick={() => {
            if (!isMenuOpen) {
              void hydrateFeedback();
            }
            setIsMenuOpen((prev) => !prev);
          }}
          className={`${ghostButtonBase} ${isMenuOpen ? ghostButtonActive : ''}`}
        >
          <Ellipsis className="size-[15px]" strokeWidth={1.75} />
        </button>
        {elapsedLabel && (
          <span
            title={`Answered in ${elapsedLabel}`}
            className="ml-[4px] text-[11px] leading-none text-[var(--alias-text---icons-tertiary)]"
          >
            {elapsedLabel}
          </span>
        )}
      </div>

      {statusText && <p className="mt-[6px] pl-[6px] text-[11px] text-[var(--alias-text---icons-tertiary)]">{statusText}</p>}
      {isMenuOpen && menuPosition && createPortal(
        <div
          ref={menuRef}
          role="menu"
          style={{
            position: 'fixed',
            bottom: menuPosition.bottom,
            right: menuPosition.right,
          }}
          className="z-[100] min-w-[220px] rounded-[12px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] p-3 shadow-lg"
        >
          <button
            type="button"
            disabled={isLoading || !canUseApi}
            onClick={() => { void openComposer('comment'); }}
            className="flex w-full items-center gap-2 rounded-[10px] px-2 py-2 text-left text-[13px] text-[var(--alias-text---icons-primary)] transition-colors hover:bg-[var(--alias-surface-subtle)] disabled:opacity-50"
          >
            <MessageSquare className="size-3.5 shrink-0" />
            <span>{comment.trim() ? 'Edit comment' : 'Add comment'}</span>
          </button>
        </div>,
        document.body,
      )}
      {mode === 'comment' && createPortal(
        <div
          className="fixed inset-0 z-[110] flex items-center justify-center bg-black/40 p-4"
          onClick={() => {
            setMode(null);
            setDraft('');
          }}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-label={comment.trim() ? 'Edit comment' : 'Add comment'}
            className="w-full max-w-md rounded-[16px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] p-4 shadow-xl"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="flex items-center gap-2 text-[14px] font-medium text-[var(--alias-text---icons-primary)]">
              <MessageSquare className="size-4 shrink-0" />
              <span>{comment.trim() ? 'Edit comment' : 'Add comment'}</span>
            </div>
            <textarea
              ref={textareaRef}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              placeholder="Add a comment..."
              className="mt-3 w-full min-h-[140px] rounded-[12px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] px-3 py-2 text-[13px] text-[var(--alias-text---icons-primary)] outline-none focus:border-[var(--alias-border-focus)]"
            />
            <div className="mt-3 flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => {
                  setMode(null);
                  setDraft('');
                }}
                className="h-9 px-3 rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] text-[12px] text-[var(--alias-text---icons-secondary)]"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={submitDraft}
                disabled={isLoading || !draft.trim()}
                className="h-9 px-3 rounded-[10px] bg-[var(--alias-fill-info-solid)] text-[var(--alias-text---icons-onfill)] text-[12px] hover:bg-[var(--alias-fill-info-solidhover)] disabled:opacity-50"
              >
                Submit
              </button>
            </div>
          </div>
        </div>,
        document.body,
      )}
    </div>
  );
}
