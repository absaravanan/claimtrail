import { fetchEventSource, type EventSourceMessage } from '@microsoft/fetch-event-source';
import { useCallback, useEffect, useRef } from 'react';
import { getSSEUrl } from '../api/chat';
import {
  getAccessTokenValue,
  handleBackendConnectionLoss,
  refreshStandaloneSession,
} from '../api/client';
import { sendToParent } from '../bridge/postMessage';
import { useChatStore, type Message } from '../stores/chatStore';
import { mergeSseUserMessage } from '../components/chat/messageState';
import { useAuthStore } from '../stores/authStore';

interface UseSSEOptions {
  onProcessingComplete?: () => void;
}

export function useSSE(workspaceId: string | null, chatId: string | null, options?: UseSSEOptions) {
  const sseAbortRef = useRef<AbortController | null>(null);
  const connectionStateRef = useRef<'closed' | 'connecting' | 'open'>('closed');
  const reconnectTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const activeChatIdRef = useRef<string | null>(chatId);
  const hasConnectedRef = useRef(false);
  const pendingConnectRef = useRef<(() => void) | null>(null);
  const onProcessingComplete = options?.onProcessingComplete;

  const {
    updateMessages,
    updateConversationTitle,
    appendToStreamingMessage,
    setStreamingMessage,
    upsertBrowserSession,
    removeBrowserSession,
  } = useChatStore();

  const closeSSE = useCallback(() => {
    if (reconnectTimerRef.current) {
      clearTimeout(reconnectTimerRef.current);
      reconnectTimerRef.current = null;
    }
    if (sseAbortRef.current) {
      sseAbortRef.current.abort();
      sseAbortRef.current = null;
    }
    connectionStateRef.current = 'closed';
    hasConnectedRef.current = false;
  }, []);

  const startThinking = useCallback(
    (targetChatId: string, requestId?: string) => {
      updateMessages((prev) => {
        const existingIndex = prev.findIndex(
          (m) => m.type === 'thinking' && m.chatId === targetChatId,
        );
        if (existingIndex !== -1) {
          if (!requestId || prev[existingIndex]?.request_id === requestId) {
            return prev;
          }
          const next = [...prev];
          next[existingIndex] = {
            ...next[existingIndex],
            request_id: requestId,
          };
          return next;
        }
        return [
          ...prev,
          {
            id: `m${Date.now()}t`,
            role: 'assistant' as const,
            type: 'thinking' as const,
            content: null,
            chatId: targetChatId,
            request_id: requestId,
          },
        ];
      });
    },
    [updateMessages],
  );

  const stopThinking = useCallback(
    (targetChatId: string) => {
      updateMessages((prev) =>
        prev.filter((m) => !(m.type === 'thinking' && m.chatId === targetChatId)),
      );
    },
    [updateMessages],
  );

  const createSSE = useCallback(
    function createSSEImpl(cid: string, onFirstConnect?: () => void) {
      if (!cid || !workspaceId) return;

      if (sseAbortRef.current && connectionStateRef.current !== 'closed' && activeChatIdRef.current === cid) {
        return;
      }

      closeSSE();
      activeChatIdRef.current = cid;

      const url = getSSEUrl(workspaceId, cid);
      const abortController = new AbortController();
      sseAbortRef.current = abortController;
      connectionStateRef.current = 'connecting';
      hasConnectedRef.current = false;

      const handleConnected = () => {

        if (hasConnectedRef.current) {
          // Reconnection -- caller should re-fetch messages
        } else {
          hasConnectedRef.current = true;
          onFirstConnect?.();
          const pending = pendingConnectRef.current;
          if (pending) {
            pendingConnectRef.current = null;
            pending();
          }
        }
      };

      const handleMessage = (ev: EventSourceMessage) => {
        try {
          const evt = JSON.parse(ev.data);

          if (evt.type === 'heartbeat' || evt.type === 'connected') return;

          if (evt.type === 'processing_start') {
            startThinking(cid, evt.request_id);
            return;
          }
          if (evt.type === 'processing_complete' || evt.type === 'processing_cancelled') {
            setStreamingMessage(null);
            stopThinking(cid);
            onProcessingComplete?.();
            return;
          }

          if (evt.type === 'conversation_title_updated') {
            if (evt.conversation_id && evt.title) {
              updateConversationTitle(
                evt.conversation_id,
                evt.title,
                typeof evt.updated_at === 'string' ? evt.updated_at : undefined,
              );
            }
            return;
          }

          if (evt.type === 'stream_token') {
            if (evt.content) {
              appendToStreamingMessage(evt.content, cid);
            }
            return;
          }

          if (evt.type === 'reasoning' || evt.type === 'message') {
            if (evt.type === 'message') {
              setStreamingMessage(null);
            }

            if (evt.type === 'reasoning' && evt.content) {
              try {
                const parsed = JSON.parse(evt.content);
                if (parsed.event === 'browser_session_started') {
                  upsertBrowserSession({
                    sessionId: parsed.session_id,
                    novncUrl: parsed.novnc_url,
                    displayWidth: parsed.display_width,
                    displayHeight: parsed.display_height,
                  });
                  return;
                } else if (
                  parsed.event === 'browser_session_hidden' ||
                  parsed.event === 'browser_session_ended'
                ) {
                  removeBrowserSession(parsed.session_id);
                  return;
                }
              } catch {
                // not JSON -- regular reasoning text, fall through
              }
            }

            if (evt.content || evt.type === 'message') {
              updateMessages((prev) => [
                ...prev,
                {
                  ...evt,
                  chatId: cid,
                  additional_kwargs: evt.additional_kwargs,
                } as Message,
              ]);
            }
            return;
          }

          if (evt.type === 'ui_component_submitted') {
            updateMessages((prev) =>
              prev.map((m) => {
                if (m.id !== evt.message_id && m.message_db_id !== evt.message_id) return m;
                if (!m.additional_kwargs?.ui_components) return m;
                return {
                  ...m,
                  additional_kwargs: {
                    ...m.additional_kwargs,
                    ui_components: {
                      ...m.additional_kwargs.ui_components,
                      submitted: true,
                      submitted_values: evt.submitted_values,
                    },
                  },
                };
              }),
            );
            return;
          }

          if (evt.type === 'user_message') {
            if (evt.message) {
              updateMessages((prev) =>
                mergeSseUserMessage(
                  prev,
                  evt.message as Partial<Message>,
                  activeChatIdRef.current,
                  typeof evt.request_id === 'string' ? evt.request_id : undefined,
                  evt.additional_kwargs,
                ),
              );
            }
            return;
          }
        } catch (e) {
          console.error('SSE parse error', e);
        }
      };

      void fetchEventSource(url, {
        signal: abortController.signal,
        credentials: 'include',
        headers: (() => {
          const accessToken = getAccessTokenValue();
          return accessToken
            ? ({ Authorization: `Bearer ${accessToken}` } as Record<string, string>)
            : undefined;
        })(),
        async onopen(response) {
          if (response.ok) {
            connectionStateRef.current = 'open';
            handleConnected();
            return;
          }

          if (response.status === 401) {
            const { mode, clearAuth } = useAuthStore.getState();
            if (mode === 'standalone') {
              const refreshed = await refreshStandaloneSession();
              if (refreshed) {
                throw new Error('SSE_AUTH_RETRY');
              }
              clearAuth();
            } else {
              sendToParent({ type: 'chat:auth-expired' });
            }
            throw new Error('SSE_AUTH_EXPIRED');
          }

          throw new Error(`SSE_OPEN_FAILED:${response.status}`);
        },
        onmessage: handleMessage,
        onclose() {
          throw new Error('SSE_CONNECTION_CLOSED');
        },
        onerror(error) {
          if (abortController.signal.aborted) {
            throw error;
          }
          throw error;
        },
      }).catch((error: unknown) => {
        if (abortController.signal.aborted) {
          return;
        }

        if (sseAbortRef.current === abortController) {
          sseAbortRef.current = null;
        }
        connectionStateRef.current = 'closed';

        const message = error instanceof Error ? error.message : String(error);
        if (message === 'SSE_AUTH_EXPIRED') {
          return;
        }

        if (!message.startsWith('SSE_AUTH_RETRY')) {
          handleBackendConnectionLoss();
        }

        const retryDelay = message === 'SSE_AUTH_RETRY' ? 0 : 5000;
        reconnectTimerRef.current = setTimeout(() => {
          if (!sseAbortRef.current && activeChatIdRef.current === cid) {
            createSSEImpl(cid);
          }
        }, retryDelay);
      });
    },
    [workspaceId, closeSSE, startThinking, stopThinking, updateMessages, updateConversationTitle, appendToStreamingMessage, setStreamingMessage, upsertBrowserSession, removeBrowserSession, onProcessingComplete],
  );

  useEffect(() => {
    activeChatIdRef.current = chatId;
    if (chatId && workspaceId) {
      createSSE(chatId);
    } else {
      closeSSE();
    }
    return () => closeSSE();
  }, [chatId, workspaceId, createSSE, closeSSE]);

  const ensureSSE = useCallback(
    (cid: string): Promise<void> => {
      if (
        sseAbortRef.current &&
        connectionStateRef.current === 'open' &&
        activeChatIdRef.current === cid &&
        hasConnectedRef.current
      ) {
        return Promise.resolve();
      }
      return new Promise<void>((resolve, reject) => {
        const timeout = setTimeout(() => {
          pendingConnectRef.current = null;
          reject(new Error('SSE connection timeout'));
        }, 5000);
        pendingConnectRef.current = () => {
          clearTimeout(timeout);
          resolve();
        };
        createSSE(cid);
      });
    },
    [createSSE],
  );

  // Reconnect on tab visibility change
  useEffect(() => {
    const handleVisibilityChange = () => {
      if (document.visibilityState !== 'visible') return;
      const cid = activeChatIdRef.current;
      if (!cid) return;
      if (!sseAbortRef.current || connectionStateRef.current === 'closed') {
        createSSE(cid);
      }
    };
    document.addEventListener('visibilitychange', handleVisibilityChange);
    return () => document.removeEventListener('visibilitychange', handleVisibilityChange);
  }, [createSSE]);

  return { closeSSE, createSSE, ensureSSE, startThinking, stopThinking };
}
