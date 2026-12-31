import { useCallback, useEffect, useRef } from 'react';
import { useAuthStore } from '../stores/authStore';
import { useChatStore } from '../stores/chatStore';
import { markConversationRead, type ConversationStatusEntry } from '../api/chat';
import { notifyAttentionNeeded } from './useNotifications';
import { APP_NAME } from '../config/appConfig';

/**
 * Watches `conversationsStatus` for two signals:
 *
 * 1. **Backend-persisted unread flag** (`hasUnreadResponse`) -- checked on
 *    initial load so notifications survive tab close / reload.
 * 2. **Real-time transition** -- if a conversation goes from
 *    `isProcessing: true` to `false` while the user is viewing a different
 *    conversation, fire a toast notification.
 *
 * When the active chat changes to a conversation that has a pending
 * notification, the notification is dismissed and the backend flag is cleared
 * via `POST .../mark-read`.
 */
export function useCompletionNotifier() {
  const workspaceId = useAuthStore((s) => s.workspaceId);
  const activeChatId = useChatStore((s) => s.activeChatId);
  const conversationsStatus = useChatStore((s) => s.conversationsStatus);
  const setConversationsStatus = useChatStore((s) => s.setConversationsStatus);

  const prevStatusRef = useRef<Record<string, ConversationStatusEntry> | null>(null);
  const initialCheckDoneRef = useRef(false);
  const notifiedAttentionKeysRef = useRef<Set<string>>(new Set());

  const prevActiveChatIdRef = useRef<string | null | undefined>(undefined);
  const justLeftChatRef = useRef<string | null>(null);

  const maybeNotifyAttentionInput = useCallback((
    chatId: string,
    entry: ConversationStatusEntry | undefined,
  ) => {
    const attention = entry?.pendingAttentionInput;
    if (!attention) return;

    const isInactivePage = document.hidden || !document.hasFocus();
    if (chatId === activeChatId && !isInactivePage) return;

    const dedupeKey = attention.messageId || attention.requestId || `${chatId}:${attention.title || attention.body || 'attention'}`;
    if (notifiedAttentionKeysRef.current.has(dedupeKey)) return;

    notifiedAttentionKeysRef.current.add(dedupeKey);
    notifyAttentionNeeded({
      title: attention.title || APP_NAME,
      body: attention.body || 'An input form is ready for your attention.',
      dedupeKey,
    });
  }, [activeChatId]);

  // On initial load: check for any conversations with hasUnreadResponse
  // that are not the active chat.
  useEffect(() => {
    if (initialCheckDoneRef.current) return;
    const ids = Object.keys(conversationsStatus);
    if (ids.length === 0) return;

    initialCheckDoneRef.current = true;
    prevStatusRef.current = conversationsStatus;

    for (const chatId of ids) {
      const entry = conversationsStatus[chatId];
      maybeNotifyAttentionInput(chatId, entry);
    }
  }, [conversationsStatus, activeChatId, maybeNotifyAttentionInput]);

  // Real-time diff: detect processing -> done transitions.
  useEffect(() => {
    if (prevActiveChatIdRef.current && prevActiveChatIdRef.current !== activeChatId) {
      justLeftChatRef.current = prevActiveChatIdRef.current;
    }
    prevActiveChatIdRef.current = activeChatId;

    const prev = prevStatusRef.current;
    if (!prev) {
      prevStatusRef.current = conversationsStatus;
      return;
    }

    for (const chatId of Object.keys(prev)) {
      const nextEntry = conversationsStatus[chatId];
      const prevEntry = prev[chatId];

      if (
        nextEntry?.pendingAttentionInput?.messageId &&
        nextEntry.pendingAttentionInput.messageId !== prevEntry?.pendingAttentionInput?.messageId
      ) {
        maybeNotifyAttentionInput(chatId, nextEntry);
      } else if (
        nextEntry?.pendingAttentionInput?.requestId &&
        nextEntry.pendingAttentionInput.requestId !== prevEntry?.pendingAttentionInput?.requestId
      ) {
        maybeNotifyAttentionInput(chatId, nextEntry);
      }

      if (chatId === activeChatId) continue;
    }

    prevStatusRef.current = conversationsStatus;
    justLeftChatRef.current = null;
  }, [conversationsStatus, activeChatId, maybeNotifyAttentionInput]);

  // Whenever the active chat has an unread backend flag, clear it immediately.
  // This covers all gaps: viewing a chat when processing completes, navigating
  // to an unread chat, or reloading on one.
  useEffect(() => {
    if (!activeChatId || !workspaceId) return;
    const status = conversationsStatus[activeChatId];
    if (status?.hasUnreadResponse) {
      markConversationRead(workspaceId, activeChatId);
      setConversationsStatus({
        ...conversationsStatus,
        [activeChatId]: { ...status, hasUnreadResponse: false },
      });
    }
  }, [activeChatId, conversationsStatus, workspaceId, setConversationsStatus]);
}
