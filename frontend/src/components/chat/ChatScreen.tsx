import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { AnimatePresence, LayoutGroup, motion } from 'framer-motion';
import { Box, Check, Copy } from 'lucide-react';

import { ChatMessage, AssistantStatusRow, AiAvatar } from './ChatMessage';
import { AgentSteps } from './AgentSteps';
import { ChatBubble } from './ChatBubble';
import { MessageBlocks } from './MessageBlocks';
import { MessageFeedbackControls } from './MessageFeedbackControls';
import { UIComponents } from './UIComponents';
import { BrowserSessionsPanel } from './BrowserSessionsPanel';
import { ImageGalleryPanel } from './ImageGalleryPanel';
import EmptyChat from './EmptyChat';
import { PromptBar, type AttachmentInput, type PendingFile } from './PromptBar';
import { ArtifactWorkspaceDrawer, collectArtifacts, type ArtifactItem } from './ArtifactWorkspaceDrawer';

import { useAuthStore } from '../../stores/authStore';
import { useChatStore } from '../../stores/chatStore';
import { useSSE } from '../../hooks/useSSE';
import { useNotifications } from '../../hooks/useNotifications';
import {
  cancelConversationRequest,
  loadChat,
  loadChatStatus,
  sendFileToAgent,
  sendMessageToAgent,
} from '../../api/chat';
import { listQuickPrompts } from '../../api/quickPrompts';
import { uuidv4 } from '../../utils/uuid';
import {
  dedupeMessagesByIdentity,
  getMessageClientMessageId,
  hasUserMessageForRequest,
  mergeHydratedMessages,
} from './messageState';
import {
  areAllUploadsReady,
  buildMessageWithAttachments,
  canAutoSendQueuedSubmission,
  hasInProgressUploads,
} from './chatComposerSubmission';

const DISPLAY_ONLY_COMPONENTS = new Set([
  'image_output_display_ui_component',
  'video_output_display_ui_component',
  'canvas_output_display_ui_component',
  'artboard_output_display_ui_component',
  'display_3d',
  'display_3d_ui_component',
]);

const INPUT_BLOCKING_COMPONENTS = new Set([
  'common:dynamic-form', 'dynamic_form',
]);

function getUIComponent(message: Record<string, unknown>) {
  return (message.additional_kwargs as Record<string, unknown>)?.ui_components as
    | Record<string, unknown>
    | undefined;
}

function getResumeFormIdentity(message: Record<string, unknown>) {
  const ui = getUIComponent(message);
  const name = ui?.name as string | undefined;
  const props = (ui?.props || {}) as Record<string, unknown>;
  if (!name || props.resume !== true) return null;

  const requestId =
    typeof props.request_id === 'string' ? props.request_id : '';
  const title = typeof props.title === 'string' ? props.title : '';
  const fields = Array.isArray(props.fields)
    ? (props.fields as Array<Record<string, unknown>>)
    : [];
  const fieldIds = fields
    .map((field) =>
      typeof field?.id === 'string' ? field.id : String(field?.id ?? ''),
    )
    .filter(Boolean)
    .join(',');

  return `${name}|${requestId || title}|${fieldIds}`;
}

function getMessageRequestId(message: Record<string, unknown>) {
  const requestId = message.request_id;
  return typeof requestId === 'string' && requestId ? requestId : null;
}

function mergeReasoningMessages<T>(messages: T[]) {
  return messages;
}

type GroupedDisplayMessage = Record<string, unknown> & {
  __turnKey: string;
};

type DisplayRowKind =
  | 'reasoning'
  | 'assistant'
  | 'user'
  | 'submitted'
  | 'streaming'
  | 'working';

type DisplayRow = {
  key: string;
  kind: DisplayRowKind;
  message: Record<string, unknown> | null;
  sourceIndex: number;
  turnKey?: string;
  showWorkingLabel?: boolean;
};

type ScrollAnchorKind = 'assistant' | 'browser' | 'working' | 'user';
type ScrollIntent =
  | 'initial-load'
  | 'user-submit'
  | 'form-open'
  | 'form-close'
  | 'follow-tail';

type ScrollAnchor = {
  element: HTMLElement;
  kind: ScrollAnchorKind;
};

type AgentSettingsLaunchSection =
  | 'general'
  | 'quickPrompts'
  | 'inbox'
  | 'evals'
  | 'agents'
  | 'tools'
  | 'skills'
  | 'memory'
  | 'documents'
  | 'files';
type PromptSelectionMode = 'cursor-end' | 'select-all';

const chatLayoutTransition = {
  duration: 0.24,
  ease: [0.22, 1, 0.36, 1],
} as const;

const FORM_LAYOUT_SETTLE_MS = 260;
const FORM_SCROLL_SUPPRESS_MS = 580;

function getRowSpeaker(kind: DisplayRowKind): 'assistant' | 'user' {
  return kind === 'assistant' || kind === 'reasoning' || kind === 'streaming' || kind === 'working'
    ? 'assistant'
    : 'user';
}

function isUserSideRow(kind: DisplayRowKind) {
  return kind === 'user' || kind === 'submitted';
}

function isScrollAnchorRow(kind: DisplayRowKind) {
  return kind === 'user';
}

function CopyMarkdownButton({ markdown }: { markdown: string }) {
  const [copied, setCopied] = useState(false);
  const resetTimeoutRef = useRef<number | null>(null);

  useEffect(() => () => {
    if (resetTimeoutRef.current !== null) {
      window.clearTimeout(resetTimeoutRef.current);
    }
  }, []);

  const handleCopy = useCallback(async () => {
    if (!markdown) return;
    try {
      await navigator.clipboard.writeText(markdown);
      setCopied(true);
      if (resetTimeoutRef.current !== null) {
        window.clearTimeout(resetTimeoutRef.current);
      }
      resetTimeoutRef.current = window.setTimeout(() => {
        setCopied(false);
        resetTimeoutRef.current = null;
      }, 2000);
    } catch (error) {
      console.error('copy markdown failed', error);
    }
  }, [markdown]);

  return (
    <button
      type="button"
      title={copied ? 'Copied' : 'Copy markdown'}
      aria-label={copied ? 'Markdown copied' : 'Copy markdown'}
      disabled={!markdown}
      onClick={() => {
        void handleCopy();
      }}
      className={`inline-flex items-center justify-center size-7 rounded-[9px] border transition-colors ${
        copied
          ? 'border-[var(--alias-border-focus)] bg-[var(--alias-fill-info-soft)] text-[var(--alias-border-focus)]'
          : 'border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] text-[var(--alias-text---icons-secondary)] hover:bg-[var(--alias-surface-subtle)] disabled:opacity-50'
      }`}
    >
      {copied ? <Check className="size-3.5" /> : <Copy className="size-3.5" />}
    </button>
  );
}

export function ChatScreen() {
  const { chatId: urlChatId } = useParams();
  const navigate = useNavigate();

  const { workspaceId, userId, email, lockedAgentId } = useAuthStore();
  const userData = { name: useAuthStore((s) => s.userName) ?? undefined, email: useAuthStore((s) => s.email) ?? undefined, imageUrl: useAuthStore((s) => s.avatarUrl) ?? undefined };
  const {
    messages: storeMessages,
    setMessages: setStoreMessages,
    setActiveChatId,
    autonomy,
    selectedModel,
    streamingMessage,
    browserSessions,
    focusedBrowserSessionId,
    browserLayoutMode,
    clearBrowserSessions,
    removeBrowserSession,
    maximizeBrowserSession,
    minimizeBrowserSessions,
  } = useChatStore();
  type StoreMessage = typeof storeMessages[number];

  const scrollRef = useRef<HTMLDivElement | null>(null);
  const contentRef = useRef<HTMLDivElement>(null);
  const activeChatIdRef = useRef<string | undefined>(urlChatId);
  const previousRouteChatIdRef = useRef<string | undefined>(urlChatId);
  const pendingNewChatRef = useRef<{ chatId: string } | null>(null);
  const isNearBottomRef = useRef(true);
  const shouldAutoFollowResponseRef = useRef(true);
  const prevAssistantActivityRef = useRef(false);
  const prevActiveFormMessageRef = useRef<Record<string, unknown> | null>(null);
  const suppressFollowTailUntilRef = useRef(0);
  const pendingFormCloseScrollRef = useRef(false);
  const pendingFormTurnKeyRef = useRef<string | null>(null);
  const formScrollTimeoutsRef = useRef<number[]>([]);
  const formScrollFramesRef = useRef<number[]>([]);
  const scrollTimeoutRef = useRef<number | null>(null);
  const scrollFrameRef = useRef<number | null>(null);
  const pendingScrollIntentRef = useRef<ScrollIntent | null>(null);
  const attemptedUserBackfillRef = useRef<Set<string>>(new Set());
  const inflightUserBackfillRef = useRef<Set<string>>(new Set());

  const [chatId, setChatId] = useState<string | undefined>(urlChatId);
  const [promptText, setPromptText] = useState('');
  const [promptActive, setPromptActive] = useState(false);
  const [showImageGallery, setShowImageGallery] = useState(false);
  const [galleryImages, setGalleryImages] = useState<Array<{ id?: string; url: string; name?: string }>>([]);
  const [galleryIsFromMessage, setGalleryIsFromMessage] = useState(false);
  const [pendingFiles, setPendingFiles] = useState<PendingFile[]>([]);
  const [hasQueuedSubmit, setHasQueuedSubmit] = useState(false);
  const [isSendingMessage, setIsSendingMessage] = useState(false);
  const [isStoppingResponse, setIsStoppingResponse] = useState(false);
  const [isFetchingChat, setIsFetchingChat] = useState(false);
  const [showArtifactWorkspace, setShowArtifactWorkspace] = useState(false);
  const showAgentSettings = useChatStore((state) => state.agentSettingsOpen);
  const pendingSettingsPrompt = useChatStore((state) => state.agentSettingsPromptText);
  const setPendingSettingsPrompt = useChatStore((state) => state.setAgentSettingsPromptText);
  const previousSettingsOpen = useRef(showAgentSettings);
  const openAgentSettingsAction = useChatStore((state) => state.openAgentSettings);
  const closeAgentSettingsAction = useChatStore((state) => state.closeAgentSettings);
  const [quickPrompts, setQuickPrompts] = useState<
    Array<{ title: string; text: string }>
  >([]);
  const [promptFocusToken, setPromptFocusToken] = useState(0);
  const [promptSelectionMode, setPromptSelectionMode] = useState<PromptSelectionMode>('cursor-end');

  const hasPendingAttentionInputRef = useRef(false);
  const { notifyProcessingComplete } = useNotifications({
    hasPendingAttentionInput: () => hasPendingAttentionInputRef.current,
  });
  const { closeSSE, ensureSSE, startThinking } = useSSE(workspaceId, chatId ?? null, {
    onProcessingComplete: notifyProcessingComplete,
  });

  const fetchQuickPrompts = useCallback(async () => {
    try {
      const result = await listQuickPrompts({
        page: 1,
        page_size: 50,
        is_active: true,
        empty_chat_only: true,
      });
      setQuickPrompts(
        result.data.map((prompt) => ({
          title: prompt.title,
          text: prompt.text,
        })),
      );
    } catch (error) {
      console.error('Failed to load quick prompts', error);
      setQuickPrompts([]);
    }
  }, []);

  useEffect(() => {
    void fetchQuickPrompts();
  }, [fetchQuickPrompts]);

  const attachRequestIdToOptimisticMessage = useCallback((
    conversationId: string,
    clientMessageId: string,
    requestId: string,
  ) => {
    setStoreMessages((prev: StoreMessage[]) => dedupeMessagesByIdentity(
      prev.map((message) => {
        if (
          message.role !== 'user' ||
          message.chatId !== conversationId ||
          getMessageClientMessageId(message) !== clientMessageId
        ) {
          return message;
        }
        return {
          ...message,
          request_id: requestId,
        };
      }),
    ) as StoreMessage[]);
  }, [setStoreMessages]);

  const getAnchorElement = useCallback((root: ParentNode | null, kind: ScrollAnchorKind) => {
    if (!root) return null;
    const selector =
      kind === 'assistant'
        ? '[data-assistant-anchor]'
        : kind === 'browser'
        ? '[data-browser-anchor]'
        : kind === 'working'
          ? '[data-working-anchor]'
          : '[data-last-user-msg]';
    return root.querySelector(selector) as HTMLElement | null;
  }, []);

  const getAnchorByPriority = useCallback((
    root: ParentNode | null,
    priorities: ScrollAnchorKind[],
  ): ScrollAnchor | null => {
    for (const kind of priorities) {
      const element = getAnchorElement(root, kind);
      if (element) {
        return { element, kind };
      }
    }
    return null;
  }, [getAnchorElement]);

  const resolveIntentAnchor = useCallback((
    root: ParentNode | null,
    intent: Exclude<ScrollIntent, 'follow-tail'>,
  ): ScrollAnchor | null => {
    if (intent === 'user-submit') {
      return getAnchorByPriority(root, ['working', 'user', 'browser']);
    }
    if (intent === 'form-open') {
      return getAnchorByPriority(root, ['working', 'browser', 'user']);
    }
    if (intent === 'form-close') {
      return getAnchorByPriority(root, ['assistant', 'working', 'browser', 'user']);
    }
    return getAnchorByPriority(root, ['browser', 'working', 'user']);
  }, [getAnchorByPriority]);

  const getScrollBehavior = useCallback((intent: ScrollIntent): ScrollBehavior => {
    if (intent === 'initial-load') {
      return 'auto';
    }
    if (intent === 'follow-tail') {
      return 'smooth';
    }
    return 'smooth';
  }, []);

  const scrollToBottom = useCallback((behavior: ScrollBehavior) => {
    const container = scrollRef.current;
    if (!container) return;
    container.scrollTo({ top: container.scrollHeight, behavior });
  }, []);

  const scrollAnchorIntoView = useCallback((
    anchor: ScrollAnchor,
    behavior: ScrollBehavior,
  ) => {
    const container = scrollRef.current;
    if (!container) return;
    const containerRect = container.getBoundingClientRect();
    const targetRect = anchor.element.getBoundingClientRect();
    const nextTop = container.scrollTop + (
      targetRect.bottom - containerRect.bottom
    );

    container.scrollTo({
      top: Math.max(0, nextTop),
      behavior,
    });
  }, []);

  const applyScrollIntent = useCallback((intent: ScrollIntent, force = false) => {
    const container = scrollRef.current;
    const content = contentRef.current;
    if (!container) return;
    if (!force && !isNearBottomRef.current) return;

    const behavior = getScrollBehavior(intent);

    if (intent === 'follow-tail') {
      scrollToBottom(behavior);
      return;
    }

    const anchor = resolveIntentAnchor(content ?? container, intent);
    if (anchor) {
      scrollAnchorIntoView(anchor, behavior);
    } else {
      scrollToBottom(behavior);
    }
  }, [getScrollBehavior, resolveIntentAnchor, scrollAnchorIntoView, scrollToBottom]);

  const getScrollIntentPriority = useCallback((intent: ScrollIntent) => {
    if (intent === 'follow-tail') return 0;
    if (intent === 'initial-load') return 1;
    if (intent === 'form-close') return 2;
    if (intent === 'user-submit') return 3;
    return 4;
  }, []);

  const scheduleScrollIntent = useCallback((
    intent: ScrollIntent,
    options?: { force?: boolean; delayMs?: number },
  ) => {
    const nextPriority = getScrollIntentPriority(intent);
    const pendingIntent = pendingScrollIntentRef.current;
    if (pendingIntent !== null && getScrollIntentPriority(pendingIntent) > nextPriority) {
      return;
    }

    pendingScrollIntentRef.current = intent;
    if (scrollTimeoutRef.current !== null) {
      window.clearTimeout(scrollTimeoutRef.current);
      scrollTimeoutRef.current = null;
    }
    if (scrollFrameRef.current !== null) {
      window.cancelAnimationFrame(scrollFrameRef.current);
      scrollFrameRef.current = null;
    }

    const run = () => {
      scrollFrameRef.current = window.requestAnimationFrame(() => {
        scrollFrameRef.current = null;
        pendingScrollIntentRef.current = null;
        applyScrollIntent(intent, options?.force ?? false);
      });
    };

    if (options?.delayMs && options.delayMs > 0) {
      scrollTimeoutRef.current = window.setTimeout(() => {
        scrollTimeoutRef.current = null;
        run();
      }, options.delayMs);
      return;
    }

    run();
  }, [applyScrollIntent]);

  const clearFormTransitionScrolls = useCallback(() => {
    formScrollTimeoutsRef.current.forEach((timeoutId) => window.clearTimeout(timeoutId));
    formScrollFramesRef.current.forEach((frameId) => window.cancelAnimationFrame(frameId));
    formScrollTimeoutsRef.current = [];
    formScrollFramesRef.current = [];
  }, []);

  const scheduleFormTransitionScroll = useCallback((
    intent: Extract<ScrollIntent, 'form-open' | 'form-close'>,
  ) => {
    clearFormTransitionScrolls();
    shouldAutoFollowResponseRef.current = true;
    suppressFollowTailUntilRef.current = Date.now() + FORM_SCROLL_SUPPRESS_MS;

    const delays = intent === 'form-open'
      ? [0, FORM_LAYOUT_SETTLE_MS]
      : [0, FORM_LAYOUT_SETTLE_MS, FORM_LAYOUT_SETTLE_MS * 2];

    delays.forEach((delayMs) => {
      const timeoutId = window.setTimeout(() => {
        const outerFrameId = window.requestAnimationFrame(() => {
          const innerFrameId = window.requestAnimationFrame(() => {
            applyScrollIntent(intent, true);
            formScrollFramesRef.current = formScrollFramesRef.current.filter((id) => id !== innerFrameId);
          });
          formScrollFramesRef.current.push(innerFrameId);
          formScrollFramesRef.current = formScrollFramesRef.current.filter((id) => id !== outerFrameId);
        });
        formScrollFramesRef.current.push(outerFrameId);
        formScrollTimeoutsRef.current = formScrollTimeoutsRef.current.filter((id) => id !== timeoutId);
      }, delayMs);
      formScrollTimeoutsRef.current.push(timeoutId);
    });
  }, [applyScrollIntent, clearFormTransitionScrolls]);

  useEffect(() => {
    return () => {
      clearFormTransitionScrolls();
      if (scrollTimeoutRef.current !== null) {
        window.clearTimeout(scrollTimeoutRef.current);
      }
      if (scrollFrameRef.current !== null) {
        window.cancelAnimationFrame(scrollFrameRef.current);
      }
      pendingScrollIntentRef.current = null;
    };
  }, [clearFormTransitionScrolls]);

  const isAssistantThinking = useMemo(
    () => storeMessages.some((m) => m.type === 'thinking' && (!chatId || m.chatId === chatId)),
    [storeMessages, chatId],
  );

  const isStreaming = !!streamingMessage && (!chatId || streamingMessage.chatId === chatId);
  const hasBrowserSessions = browserSessions.length > 0;
  const uploadsInProgress = hasInProgressUploads(pendingFiles);
  const attachmentsReadyToSend = pendingFiles.length === 0 || areAllUploadsReady(pendingFiles);

  const fetchChats = useCallback(
    async (cid: string, silent = false) => {
      if (!workspaceId) return;
      if (!silent) setIsFetchingChat(true);
      try {
        const chatResponse = await loadChat(workspaceId, cid);
        if (activeChatIdRef.current !== cid) return;

        setStoreMessages((prev: StoreMessage[]) =>
          mergeHydratedMessages(
            prev,
            chatResponse as StoreMessage[],
            cid,
          ) as StoreMessage[],
        );

        const chatStatus = await loadChatStatus(workspaceId, cid);
        if (chatStatus?.is_processing) startThinking(cid);
      } catch (e) {
        console.error('loadChat failed', e);
      } finally {
        if (activeChatIdRef.current === cid) {
          setIsFetchingChat(false);
          scheduleScrollIntent('initial-load', { force: true });
        }
      }
    },
    [workspaceId, startThinking, setStoreMessages, scheduleScrollIntent],
  );

  useEffect(() => {
    const cid = urlChatId || undefined;
    const previousCid = previousRouteChatIdRef.current;
    if (previousCid !== cid) {
      attemptedUserBackfillRef.current.clear();
      inflightUserBackfillRef.current.clear();
    }
    setChatId(cid);
    activeChatIdRef.current = cid;
    setActiveChatId(cid ?? null);

    if (!cid || (previousCid && previousCid !== cid)) {
      clearBrowserSessions();
    }

    const pending = pendingNewChatRef.current;
    if (pending && cid && pending.chatId === cid) {
      pendingNewChatRef.current = null;
      setIsFetchingChat(false);
      isNearBottomRef.current = true;
      shouldAutoFollowResponseRef.current = true;
    } else if (cid) {
      setStoreMessages([]);
      setIsFetchingChat(true);
      isNearBottomRef.current = true;
      shouldAutoFollowResponseRef.current = true;
      fetchChats(cid);
    } else {
      setStoreMessages([]);
      setIsFetchingChat(false);
      closeSSE();
      isNearBottomRef.current = true;
      shouldAutoFollowResponseRef.current = true;
    }

    previousRouteChatIdRef.current = cid;
  }, [urlChatId, closeSSE, fetchChats, setStoreMessages, setActiveChatId, clearBrowserSessions]);


  const handleImageUpload = useCallback(
    (files: AttachmentInput) => {
      const incomingFiles = files ? Array.from(files) : [];
      if (incomingFiles.length === 0) return;

      const newPending: PendingFile[] = [];
      for (const file of incomingFiles) {
        const id = uuidv4();
        const isImage = file.type.startsWith('image/');
        let previewUrl: string | undefined;
        if (isImage) {
          previewUrl = URL.createObjectURL(file);
        }
        newPending.push({ id, file, previewUrl, isImage, uploadStatus: 'pending' });
      }
      setPendingFiles((prev) => [...prev, ...newPending]);

      for (const pf of newPending) {
        if (!workspaceId) continue;
        setPendingFiles((prev) => prev.map((f) => (f.id === pf.id ? { ...f, uploadStatus: 'uploading' } : f)));
        const formData = new FormData();
        formData.append('file', pf.file);
        sendFileToAgent(workspaceId, formData, undefined, chatId)
          .then((uploaded) => {
            const result = {
              name: pf.file.name,
              type: pf.file.type,
              size: pf.file.size,
              meta: uploaded?.data?.meta ?? {},
              url: uploaded?.data?.download_url ?? '',
            };
            setPendingFiles((prev) =>
              prev.map((f) => (f.id === pf.id ? { ...f, uploadStatus: 'done', uploadResult: result } : f)),
            );
          })
          .catch(() => {
            setPendingFiles((prev) =>
              prev.map((f) => (f.id === pf.id ? { ...f, uploadStatus: 'error' } : f)),
            );
          });
      }
    },
    [workspaceId, chatId],
  );

  const removeImage = useCallback((id: string) => {
    setPendingFiles((prev) => prev.filter((f) => f.id !== id));
  }, []);

  const sendTextMessage = useCallback(async (
    text: string,
    options?: {
      forceNewConversation?: boolean;
      clearComposer?: boolean;
      clearPendingFiles?: boolean;
    },
  ) => {
    if (!workspaceId || isSendingMessage) return;
    const trimmed = text.trim();
    if (!trimmed) return;

    const forceNewConversation = options?.forceNewConversation ?? false;
    const currentChatId = forceNewConversation ? uuidv4() : (chatId || uuidv4());
    const isNewChat = forceNewConversation || !chatId;
    const clientMessageId = uuidv4();

    if (isNewChat) {
      pendingNewChatRef.current = { chatId: currentChatId };
    }

    const optimisticUserMsg: StoreMessage = {
      id: `opt-${Date.now()}`,
      client_message_id: clientMessageId,
      role: 'user',
      type: 'message',
      content: trimmed,
      chatId: currentChatId,
    };

    setIsSendingMessage(true);
    try {
      setStoreMessages((prev: StoreMessage[]) => [...prev, optimisticUserMsg]);
      isNearBottomRef.current = true;
      shouldAutoFollowResponseRef.current = true;
      scheduleScrollIntent('user-submit', { force: true, delayMs: 150 });

      if (options?.clearComposer) {
        setPromptText('');
        setPromptActive(false);
      }
      if (options?.clearPendingFiles) {
        setPendingFiles([]);
      }

      startThinking(currentChatId);

      if (isNewChat) {
        navigate(`/chat/${currentChatId}`);
      }
      await ensureSSE(currentChatId);

      const response = await sendMessageToAgent(
        workspaceId,
        userId,
        email,
        currentChatId,
        trimmed,
        false,
        {
          autonomy,
          clientMessageId,
          agentId: lockedAgentId,
          llmModel: selectedModel,
        },
      );
      const json = await response.clone().json().catch(() => null) as {
        request_id?: string;
      } | null;
      if (json?.request_id) {
        attachRequestIdToOptimisticMessage(currentChatId, clientMessageId, json.request_id);
        startThinking(currentChatId, json.request_id);
      }
    } catch (e) {
      console.error('sendMessageToAgent failed', e);
    } finally {
      setIsSendingMessage(false);
    }
  }, [
    workspaceId,
    userId,
    email,
    isSendingMessage,
    chatId,
    autonomy,
    lockedAgentId,
    selectedModel,
    navigate,
    ensureSSE,
    setStoreMessages,
    scheduleScrollIntent,
    startThinking,
    attachRequestIdToOptimisticMessage,
  ]);

  const executeSubmit = useCallback(async () => {
    if (!workspaceId || isSendingMessage) return;
    const text = promptText.trim();
    if (!text && pendingFiles.length === 0) {
      setHasQueuedSubmit(false);
      return;
    }
    if (!canAutoSendQueuedSubmission(pendingFiles)) {
      return;
    }

    const fullMessage = buildMessageWithAttachments(text, pendingFiles);

    setHasQueuedSubmit(false);
    await sendTextMessage(fullMessage, {
      clearComposer: true,
      clearPendingFiles: true,
    });
  }, [workspaceId, isSendingMessage, promptText, pendingFiles, sendTextMessage]);

  const handleSubmit = useCallback(async () => {
    if (!workspaceId || isSendingMessage) return;
    const text = promptText.trim();
    if (!text && pendingFiles.length === 0) return;

    if (pendingFiles.length > 0 && !attachmentsReadyToSend) {
      setHasQueuedSubmit(true);
      return;
    }

    await executeSubmit();
  }, [workspaceId, isSendingMessage, promptText, pendingFiles, attachmentsReadyToSend, executeSubmit]);

  useEffect(() => {
    if (!hasQueuedSubmit || isSendingMessage) return;
    if (!canAutoSendQueuedSubmission(pendingFiles)) return;
    void executeSubmit();
  }, [hasQueuedSubmit, isSendingMessage, pendingFiles, executeSubmit]);

  const handleQuickPromptClick = useCallback((text: string) => {
    setPromptActive(true);
    setPromptText(text);
    setPromptSelectionMode('select-all');
    setPromptFocusToken((current) => current + 1);
  }, []);

  const handleUseQuickPrompt = useCallback((text: string) => {
    setPromptActive(true);
    setPromptText(text);
    setPromptSelectionMode('select-all');
    setPromptFocusToken((current) => current + 1);
    closeAgentSettingsAction();
  }, [closeAgentSettingsAction]);

  const openAgentSettings = useCallback(
    (section: AgentSettingsLaunchSection = 'general') => {
      openAgentSettingsAction(section);
    },
    [openAgentSettingsAction],
  );

  useEffect(() => {
    if (previousSettingsOpen.current && !showAgentSettings) void fetchQuickPrompts();
    previousSettingsOpen.current = showAgentSettings;
  }, [showAgentSettings, fetchQuickPrompts]);

  useEffect(() => {
    if (pendingSettingsPrompt !== null) {
      handleUseQuickPrompt(pendingSettingsPrompt);
      setPendingSettingsPrompt(null);
    }
  }, [pendingSettingsPrompt, handleUseQuickPrompt, setPendingSettingsPrompt]);

  const displayMessages = useMemo(() => {
    const filtered = storeMessages.filter(
      (m) => (!chatId || !m.chatId || m.chatId === chatId) && !m.hidden && m.type !== 'thinking',
    );
    const deduped = dedupeMessagesByIdentity(filtered);
    const merged = mergeReasoningMessages(deduped);

    const result = [...merged] as unknown as Record<string, unknown>[];

    if (isStreaming) {
      for (let i = result.length - 1; i >= 0; i--) {
        if (result[i].role === 'user') break;
        if (
          result[i].role === 'assistant' &&
          result[i].type === 'message' &&
          !(result[i].additional_kwargs as Record<string, unknown>)?.ui_components
        ) {
          result.splice(i, 1);
          break;
        }
      }
    }

    return result;
  }, [storeMessages, isStreaming, chatId]);

  const groupedMessages = useMemo<GroupedDisplayMessage[]>(() => {
    const result: GroupedDisplayMessage[] = [];
    let currentTurnKey: string | null = null;

    displayMessages.forEach((msg, index) => {
      const requestId = getMessageRequestId(msg);
      if (msg.role === 'user') {
        currentTurnKey = requestId ?? `optimistic:${String(msg.id ?? msg.message_db_id ?? index)}`;
      } else if (requestId) {
        currentTurnKey = requestId;
      } else if (!currentTurnKey) {
        currentTurnKey = `turn:${index}`;
      }

      const nextMessage: GroupedDisplayMessage = {
        ...msg,
        __turnKey: currentTurnKey,
      };
      const prev = result[result.length - 1];
      if (
        msg.type === 'reasoning' &&
        prev?.type === 'reasoning' &&
        prev?.role === msg.role &&
        prev.__turnKey === currentTurnKey
      ) {
        result[result.length - 1] = {
          ...prev,
          content: prev.content + '\n' + msg.content,
        };
      } else {
        result.push(nextMessage);
      }
    });

    return result;
  }, [displayMessages]);

  const completedStepIdsByTurn = useMemo(() => {
    const idsByTurn = new Map<string, Set<string>>();
    for (const msg of groupedMessages) {
      if (msg.type !== 'reasoning') continue;
      let ids = idsByTurn.get(msg.__turnKey);
      if (!ids) {
        ids = new Set<string>();
        idsByTurn.set(msg.__turnKey, ids);
      }
      for (const line of String(msg.content ?? '').split('\n')) {
        try {
          const p = JSON.parse(line.trim());
          if (p?.event === 'END' && (p.id || p.message)) {
            ids.add(p.id ?? p.message);
          }
        } catch {}
      }
    }
    return idsByTurn;
  }, [groupedMessages]);

  const previouslyStartedIdsMap = useMemo(() => {
    const map = new Map<number, Set<string>>();
    const allStartedByTurn = new Map<string, Set<string>>();
    groupedMessages.forEach((msg, index) => {
      let allStarted = allStartedByTurn.get(msg.__turnKey);
      if (!allStarted) {
        allStarted = new Set<string>();
        allStartedByTurn.set(msg.__turnKey, allStarted);
      }
      map.set(index, new Set(allStarted));
      if (msg.type === 'reasoning') {
        for (const line of String(msg.content ?? '').split('\n')) {
          try {
            const p = JSON.parse(line.trim());
            if (p?.event === 'START' && (p.id || p.message)) {
              allStarted.add(p.id ?? p.message);
            }
          } catch {}
        }
      }
    });
    return map;
  }, [groupedMessages]);

  const activeFormMessage = useMemo<Record<string, unknown> | null>(() => {
    const seenResumeIdentities = new Set<string>();
    for (let i = groupedMessages.length - 1; i >= 0; i--) {
      const msg = groupedMessages[i];
      if (msg.role === 'user') break;
      const resumeIdentity = getResumeFormIdentity(msg);
      if (resumeIdentity) {
        if (seenResumeIdentities.has(resumeIdentity)) continue;
        seenResumeIdentities.add(resumeIdentity);
      }
      const ui = getUIComponent(msg);
      const name = ui?.name as string | undefined;
      if (!name) continue;
      if (ui?.submitted || ui?.submitted_values) continue;
      const props = (ui?.props || {}) as Record<string, unknown>;
      if (props.mode === "display") continue;
      if (DISPLAY_ONLY_COMPONENTS.has(name) && props.resume === true) {
        return msg;
      }
      if (!DISPLAY_ONLY_COMPONENTS.has(name) && INPUT_BLOCKING_COMPONENTS.has(name)) {
        return msg;
      }
    }
    return null;
  }, [groupedMessages]);

  const userMessageByTurnKey = useMemo(() => {
    const messagesByTurn = new Map<string, string>();
    groupedMessages.forEach((msg) => {
      if (msg.role !== 'user') return;
      const content = typeof msg.content === 'string' ? msg.content.trim() : '';
      if (!content) return;
      messagesByTurn.set(msg.__turnKey, content);
    });
    return messagesByTurn;
  }, [groupedMessages]);

  const userTimestampByTurnKey = useMemo(() => {
    const timestampsByTurn = new Map<string, number>();
    groupedMessages.forEach((msg) => {
      if (msg.role !== 'user') return;
      const raw = typeof msg.created_at === 'string' ? msg.created_at : null;
      if (!raw) return;
      const normalized = /(?:Z|[+-]\d{2}:\d{2})$/i.test(raw) ? raw : `${raw}Z`;
      const time = new Date(normalized).getTime();
      if (Number.isNaN(time)) return;
      if (!timestampsByTurn.has(msg.__turnKey)) {
        timestampsByTurn.set(msg.__turnKey, time);
      }
    });
    return timestampsByTurn;
  }, [groupedMessages]);

  const baseDisplayRows = useMemo<DisplayRow[]>(() => {
    const rows: DisplayRow[] = [];

    groupedMessages.forEach((msg, index) => {
      const keyBase = String(msg.id ?? msg.message_db_id ?? index);
      const msgUi = getUIComponent(msg);
      const hasSubmittedUi = !!(msgUi?.submitted || msgUi?.submitted_values);
      const hasUiComponent = !!msgUi && msg !== activeFormMessage;

      if (msg.type === 'reasoning') {
        rows.push({
          key: `${keyBase}-reasoning`,
          kind: 'reasoning',
          message: msg,
          sourceIndex: index,
          turnKey: msg.__turnKey,
        });
        return;
      }

      if (msg.role === 'user') {
        rows.push({
          key: `${keyBase}-user`,
          kind: 'user',
          message: msg,
          sourceIndex: index,
          turnKey: msg.__turnKey,
        });
        return;
      }

      rows.push({
        key: `${keyBase}-assistant`,
        kind: 'assistant',
        message: msg,
        sourceIndex: index,
        turnKey: msg.__turnKey,
      });

      if (hasUiComponent && hasSubmittedUi) {
        rows.push({
          key: `${keyBase}-submitted`,
          kind: 'submitted',
          message: msg,
          sourceIndex: index,
          turnKey: msg.__turnKey,
        });
      }
    });

    return rows;
  }, [groupedMessages, activeFormMessage]);

  const hasActiveInteractiveComponent = !!activeFormMessage;
  useEffect(() => {
    hasPendingAttentionInputRef.current = !!activeFormMessage;
  }, [activeFormMessage]);
  const hasAssistantActivity = isAssistantThinking || isStreaming;

  const latestUserTurnKey = useMemo(() => {
    for (let i = groupedMessages.length - 1; i >= 0; i--) {
      if (groupedMessages[i].role === 'user') {
        return groupedMessages[i].__turnKey;
      }
    }
    return groupedMessages[groupedMessages.length - 1]?.__turnKey ?? null;
  }, [groupedMessages]);

  const activeThinkingTurnKey = useMemo(() => {
    for (let i = storeMessages.length - 1; i >= 0; i--) {
      const msg = storeMessages[i];
      if (msg.type !== 'thinking' || (chatId && msg.chatId !== chatId)) continue;
      const requestId = typeof msg.request_id === 'string' && msg.request_id ? msg.request_id : null;
      if (requestId) return requestId;
      break;
    }
    return null;
  }, [storeMessages, chatId]);

  const activeRequestId = useMemo(() => {
    if (activeThinkingTurnKey) return activeThinkingTurnKey;
    if (
      streamingMessage &&
      (!chatId || streamingMessage.chatId === chatId) &&
      typeof streamingMessage.request_id === 'string' &&
      streamingMessage.request_id
    ) {
      return streamingMessage.request_id;
    }
    return null;
  }, [activeThinkingTurnKey, streamingMessage, chatId]);

  const handleStop = useCallback(async () => {
    if (!workspaceId || !chatId || !activeRequestId || isStoppingResponse) return;

    setIsStoppingResponse(true);
    try {
      await cancelConversationRequest(workspaceId, chatId, activeRequestId);
    } catch (error) {
      console.error('cancelConversationRequest failed', error);
      setIsStoppingResponse(false);
    }
  }, [workspaceId, chatId, activeRequestId, isStoppingResponse]);

  const activeTurnKey = activeThinkingTurnKey ?? pendingFormTurnKeyRef.current ?? latestUserTurnKey;

  useEffect(() => {
    if (!workspaceId || !chatId || !activeThinkingTurnKey || !hasAssistantActivity) return;
    if (hasUserMessageForRequest(storeMessages, chatId, activeThinkingTurnKey)) return;
    if (attemptedUserBackfillRef.current.has(activeThinkingTurnKey)) return;
    if (inflightUserBackfillRef.current.has(activeThinkingTurnKey)) return;

    attemptedUserBackfillRef.current.add(activeThinkingTurnKey);
    inflightUserBackfillRef.current.add(activeThinkingTurnKey);

    loadChat(workspaceId, chatId)
      .then((chatResponse) => {
        if (activeChatIdRef.current !== chatId) return;
        setStoreMessages((prev: StoreMessage[]) =>
          mergeHydratedMessages(
            prev,
            chatResponse as StoreMessage[],
            chatId,
          ) as StoreMessage[],
        );
        scheduleScrollIntent('follow-tail', { force: true });
      })
      .catch((error) => {
        console.error('user message backfill failed', error);
      })
      .finally(() => {
        inflightUserBackfillRef.current.delete(activeThinkingTurnKey);
      });
  }, [
    workspaceId,
    chatId,
    activeThinkingTurnKey,
    hasAssistantActivity,
    storeMessages,
    setStoreMessages,
    scheduleScrollIntent,
  ]);

  const displayRows = useMemo<DisplayRow[]>(() => {
    const rows = [...baseDisplayRows];

    if (activeTurnKey && isStreaming && streamingMessage) {
      rows.push({
        key: 'streaming-msg',
        kind: 'streaming',
        message: { ...streamingMessage, type: 'message' } as Record<string, unknown>,
        sourceIndex: -1,
        turnKey: activeTurnKey,
      });
      return rows;
    }

    if (activeTurnKey && isAssistantThinking && !isStreaming && !hasActiveInteractiveComponent) {
      rows.push({
        key: 'working-indicator',
        kind: 'working',
        message: null,
        sourceIndex: -1,
        turnKey: activeTurnKey,
        showWorkingLabel: true,
      });
    }

    return rows;
  }, [
    baseDisplayRows,
    activeTurnKey,
    isStreaming,
    streamingMessage,
    isAssistantThinking,
    hasActiveInteractiveComponent,
  ]);

  const artifacts = useMemo(() => {
    const messages = storeMessages as unknown as Array<Record<string, unknown>>;
    const withStreaming = streamingMessage
      ? [...messages, streamingMessage as unknown as Record<string, unknown>]
      : messages;
    return collectArtifacts(withStreaming);
  }, [storeMessages, streamingMessage]);

  const requestArtifactEdit = useCallback(async (artifact: ArtifactItem, instruction: string) => {
    setShowArtifactWorkspace(true);
    await sendTextMessage(
      `Edit the generated artifact \`${artifact.name}\` using this current version: ${artifact.url}\n\nRequested changes: ${instruction}\n\nCreate new artifact versions, rerun any affected CAD/FEA analysis, call display_3d for STL outputs, and include every new artifact link in the final response.`,
    );
  }, [sendTextMessage]);

  const prevActiveFormRef = useRef<boolean>(false);
  useEffect(() => {
    const wasActive = prevActiveFormRef.current;
    const isActive = !!activeFormMessage;
    const previousActiveFormMessage = prevActiveFormMessageRef.current;

    if (!wasActive && isActive) {
      pendingFormCloseScrollRef.current = false;
      pendingFormTurnKeyRef.current = null;
      scheduleFormTransitionScroll('form-open');
    } else if (wasActive && !isActive) {
      isNearBottomRef.current = true;
      pendingFormCloseScrollRef.current = true;
      pendingFormTurnKeyRef.current =
        typeof previousActiveFormMessage?.__turnKey === 'string' && previousActiveFormMessage.__turnKey
          ? previousActiveFormMessage.__turnKey
          : null;
      if (chatId) startThinking(chatId);
      scheduleFormTransitionScroll('form-close');
    }

    prevActiveFormRef.current = isActive;
    prevActiveFormMessageRef.current = activeFormMessage;
  }, [activeFormMessage, chatId, startThinking, scheduleFormTransitionScroll]);

  useEffect(() => {
    if (activeThinkingTurnKey) {
      pendingFormTurnKeyRef.current = null;
      return;
    }
    if (!hasAssistantActivity) {
      pendingFormTurnKeyRef.current = null;
    }
  }, [activeThinkingTurnKey, hasAssistantActivity]);

  useEffect(() => {
    const wasActive = prevAssistantActivityRef.current;
    if (!wasActive && hasAssistantActivity) {
      shouldAutoFollowResponseRef.current = isNearBottomRef.current;
    } else if (wasActive && !hasAssistantActivity) {
      shouldAutoFollowResponseRef.current = true;
    }
    prevAssistantActivityRef.current = hasAssistantActivity;
  }, [hasAssistantActivity]);

  useEffect(() => {
    if (!hasAssistantActivity) {
      setIsStoppingResponse(false);
    }
  }, [hasAssistantActivity]);

  useEffect(() => {
    if (!pendingFormCloseScrollRef.current || hasActiveInteractiveComponent) return;

    const root = contentRef.current ?? scrollRef.current;
    const recoveryAnchor = getAnchorByPriority(root, ['assistant', 'working']);
    if (!recoveryAnchor) return;

    pendingFormCloseScrollRef.current = false;

    const outerFrameId = window.requestAnimationFrame(() => {
      const innerFrameId = window.requestAnimationFrame(() => {
        applyScrollIntent('form-close', true);
        formScrollFramesRef.current = formScrollFramesRef.current.filter((id) => id !== innerFrameId);
      });
      formScrollFramesRef.current.push(innerFrameId);
      formScrollFramesRef.current = formScrollFramesRef.current.filter((id) => id !== outerFrameId);
    });

    formScrollFramesRef.current.push(outerFrameId);
  }, [
    displayRows,
    hasAssistantActivity,
    isStreaming,
    isAssistantThinking,
    hasActiveInteractiveComponent,
    getAnchorByPriority,
    applyScrollIntent,
  ]);

  const handleChatScroll = useCallback(() => {
    const el = scrollRef.current;
    if (!el) return;
    const threshold = 100;
    const isNearBottom =
      el.scrollHeight - el.scrollTop - el.clientHeight < threshold;
    isNearBottomRef.current = isNearBottom;
    if (isNearBottom) {
      shouldAutoFollowResponseRef.current = true;
    } else if (hasAssistantActivity) {
      shouldAutoFollowResponseRef.current = false;
    }
  }, [hasAssistantActivity]);

  useEffect(() => {
    if (Date.now() < suppressFollowTailUntilRef.current) return;
    scheduleScrollIntent('follow-tail', {
      force: hasAssistantActivity && shouldAutoFollowResponseRef.current,
    });
  }, [
    displayRows,
    isStreaming,
    isAssistantThinking,
    streamingMessage,
    browserSessions,
    hasActiveInteractiveComponent,
    hasAssistantActivity,
    scheduleScrollIntent,
  ]);

  const isLastAssistantRow = (index: number) => {
    for (let j = index + 1; j < displayRows.length; j++) {
      if (displayRows[j].kind === 'assistant') return false;
      if (isUserSideRow(displayRows[j].kind)) return true;
    }
    return true;
  };

  const lastUserRowIndex = (() => {
    for (let i = displayRows.length - 1; i >= 0; i--) {
      if (isScrollAnchorRow(displayRows[i].kind)) return i;
    }
    return -1;
  })();

  if (!chatId) {
    return (
      <div className="flex-1 flex items-center justify-center p-8 bg-[var(--alias-surface-canvas)]">
        <div className="max-w-[1020px] w-full">
          <EmptyChat
            promptActive={promptActive}
            setPromptActive={setPromptActive}
            promptText={promptText}
            setPromptText={setPromptText}
            promptFocusToken={promptFocusToken}
            promptSelectionMode={promptSelectionMode}
            handleImageUpload={handleImageUpload}
            uploadedImages={pendingFiles}
            removeImage={removeImage}
            onSubmit={handleSubmit}
            onViewAllImages={() => setShowImageGallery(true)}
            setGalleryIsFromMessage={setGalleryIsFromMessage}
            onManageQuickPromptsClick={() => openAgentSettings('quickPrompts')}
            uploadsInProgress={uploadsInProgress}
            hasQueuedSubmit={hasQueuedSubmit}
            quickPrompts={quickPrompts.map((prompt) => ({
              text: prompt.title,
              value: prompt.text,
            }))}
            onQuickPromptClick={handleQuickPromptClick}
          />
        </div>
      </div>
    );
  }

  return (
    <div className="flex flex-1 overflow-hidden">
      <div className="flex flex-col flex-1 min-w-0">
        {artifacts.length > 0 && !showArtifactWorkspace && (
          <button
            type="button"
            onClick={() => setShowArtifactWorkspace(true)}
            className="absolute right-4 top-4 z-20 inline-flex items-center gap-2 rounded-xl border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] px-3 py-2 text-xs font-medium text-[var(--alias-text---icons-primary)] shadow-lg hover:bg-[var(--alias-surface-subtle)]"
            data-id="open-artifact-workspace"
          >
            <Box className="h-3.5 w-3.5 text-sky-500" /> Artifacts <span className="rounded-full bg-sky-500/15 px-1.5 py-0.5 text-[9px] text-sky-500">{artifacts.length}</span>
          </button>
        )}
        {isFetchingChat ? (
          <div className="flex-1 flex items-center justify-center">
            <div className="size-8 border-2 border-[var(--alias-border-focus)] border-t-transparent rounded-full animate-spin" />
          </div>
        ) : (
          <LayoutGroup id="chat-screen-layout">
            <motion.div
              ref={scrollRef}
              layout
              onScroll={handleChatScroll}
              className="flex-1 overflow-y-auto px-3 sm:px-6 pt-2 pb-4 themed-scrollbar"
              transition={chatLayoutTransition}
            >
              <motion.div
                ref={contentRef}
                layout
                className="max-w-[1020px] mx-auto flex flex-col gap-10"
                transition={chatLayoutTransition}
              >
                {displayRows.map((row, index) => {
                  const msg = row.message;
                  const type = msg?.type as string | undefined;
                  const content = String(msg?.content ?? '');
                  const previousSpeaker =
                    index > 0 ? getRowSpeaker(displayRows[index - 1].kind) : null;
                  const showAvatar = (() => {
                    if (isUserSideRow(row.kind)) {
                      return previousSpeaker !== getRowSpeaker(row.kind);
                    }
                    for (let j = index + 1; j < displayRows.length; j++) {
                      if (!isUserSideRow(displayRows[j].kind)) return false;
                    }
                    return true;
                  })();
                  const isLastUser = index === lastUserRowIndex;
                  const isActiveMsg =
                    row.kind === 'assistant' && isLastAssistantRow(index);
                  const isLastReasoning =
                    row.kind === 'reasoning' &&
                    row.turnKey === activeTurnKey &&
                    !displayRows.slice(index + 1).some(
                      (displayRow) =>
                        displayRow.kind === 'reasoning' && displayRow.turnKey === row.turnKey,
                    );

                  if (row.kind === 'reasoning') {
                    return (
                      <motion.div
                        key={row.key}
                        layout
                        transition={chatLayoutTransition}
                        data-working-anchor={
                          isAssistantThinking && isLastReasoning ? true : undefined
                        }
                      >
                        <ChatMessage type="ai" showAvatar={showAvatar}>
                          <AssistantStatusRow showAvatar={showAvatar}>
                            <AgentSteps
                              content={content}
                              isLoading={isAssistantThinking && isLastReasoning}
                              completedStepIds={completedStepIdsByTurn.get(row.turnKey ?? '')}
                              previouslyStartedIds={previouslyStartedIdsMap.get(row.sourceIndex)}
                            />
                          </AssistantStatusRow>
                        </ChatMessage>
                      </motion.div>
                    );
                  }

                  if (row.kind === 'user') {
                    if (!msg) return null;
                    return (
                      <motion.div
                        key={row.key}
                        layout="position"
                        transition={chatLayoutTransition}
                        data-last-user-msg={isLastUser || undefined}
                      >
                        <ChatMessage type="user" userData={userData} showAvatar={showAvatar}>
                          <ChatBubble role="user">
                            <MessageBlocks
                              msg={msg}
                              setGalleryImages={setGalleryImages}
                              setShowImageGallery={setShowImageGallery}
                              setGalleryIsFromMessage={setGalleryIsFromMessage}
                            />
                          </ChatBubble>
                        </ChatMessage>
                      </motion.div>
                    );
                  }

                  if (row.kind === 'submitted') {
                    if (!msg) return null;
                    return (
                      <motion.div
                        key={row.key}
                        layout
                        initial={{ opacity: 0, y: -10 }}
                        animate={{ opacity: 1, y: 0 }}
                        transition={chatLayoutTransition}
                      >
                        <ChatMessage type="user" userData={userData} showAvatar={false}>
                          <div className="flex flex-col gap-3 items-end w-full">
                            <div className="flex gap-3 items-end w-full justify-end">
                              <div className="flex flex-col gap-1 items-end max-w-[85%] sm:max-w-[80%] lg:max-w-[75%]">
                                <UIComponents chatId={chatId} message={msg} isActive={false} />
                              </div>
                            </div>
                          </div>
                        </ChatMessage>
                      </motion.div>
                    );
                  }

                  if (row.kind === 'working') {
                    return (
                      <motion.div
                        key={row.key}
                        layout="position"
                        transition={chatLayoutTransition}
                        data-working-anchor
                      >
                        <ChatMessage type="ai" showAvatar={false}>
                          <AssistantStatusRow showAvatar={false} className="py-2">
                            {row.showWorkingLabel && (
                              <div className="flex min-h-[32px] items-center gap-3 text-sm text-[var(--alias-text---icons-tertiary)]">
                                {showAvatar && <AiAvatar thinking />}
                                <span
                                  className="whitespace-nowrap font-medium"
                                  style={{ animation: 'thinking-label-pulse 1.5s ease-in-out infinite' }}
                                >
                                  Thinking
                                </span>
                              </div>
                            )}
                          </AssistantStatusRow>
                        </ChatMessage>
                      </motion.div>
                    );
                  }

                  if (row.kind === 'streaming' && msg) {
                    return (
                      <motion.div
                        key={row.key}
                        layout="position"
                        transition={chatLayoutTransition}
                        data-assistant-anchor={showAvatar ? true : undefined}
                      >
                        <ChatMessage type="ai" showAvatar={false}>
                          <AssistantStatusRow showAvatar={showAvatar}>
                            <ChatBubble role="assistant">
                              <div className="streaming-message">
                                <MessageBlocks
                                  msg={msg}
                                  setGalleryImages={setGalleryImages}
                                  setShowImageGallery={setShowImageGallery}
                                  setGalleryIsFromMessage={setGalleryIsFromMessage}
                                />
                                <span className="streaming-cursor" />
                              </div>
                            </ChatBubble>
                          </AssistantStatusRow>
                        </ChatMessage>
                      </motion.div>
                    );
                  }

                  if (!msg) return null;

                  const msgUi = (msg.additional_kwargs as Record<string, unknown>)?.ui_components as Record<string, unknown> | undefined;
                  const hasSubmittedUi = !!(msgUi?.submitted || msgUi?.submitted_values);
                  const hasUiComponent = !!msgUi && msg !== activeFormMessage;
                  const shouldShowFeedback = type === 'message' && isActiveMsg && !hasSubmittedUi;
                  const retryPrompt = row.turnKey ? userMessageByTurnKey.get(row.turnKey) ?? null : null;
                  const userStartedAt = row.turnKey ? userTimestampByTurnKey.get(row.turnKey) ?? null : null;
                  const aiCreatedRaw = typeof msg.created_at === 'string' ? msg.created_at : null;
                  const aiCompletedAt = aiCreatedRaw
                    ? (() => {
                        const normalized = /(?:Z|[+-]\d{2}:\d{2})$/i.test(aiCreatedRaw) ? aiCreatedRaw : `${aiCreatedRaw}Z`;
                        const t = new Date(normalized).getTime();
                        return Number.isNaN(t) ? null : t;
                      })()
                    : null;
                  const elapsedMs = userStartedAt && aiCompletedAt ? aiCompletedAt - userStartedAt : null;

                  return (
                    <motion.div
                      key={row.key}
                      layout="position"
                      transition={chatLayoutTransition}
                      data-assistant-anchor={showAvatar ? true : undefined}
                    >
                      <ChatMessage type="ai" showAvatar={false}>
                        <AssistantStatusRow showAvatar={false}>
                          <ChatBubble role="assistant">
                            <MessageBlocks
                              msg={msg}
                              isActive={isActiveMsg}
                              setGalleryImages={setGalleryImages}
                              setShowImageGallery={setShowImageGallery}
                              setGalleryIsFromMessage={setGalleryIsFromMessage}
                            />
                          </ChatBubble>
                          {shouldShowFeedback && (
                            <MessageFeedbackControls
                              workspaceId={workspaceId ?? ''}
                              conversationId={chatId ?? ''}
                              messageId={String(
                                (msg as Record<string, unknown>).message_db_id ??
                                  (msg as Record<string, unknown>).id ??
                                  '',
                              )}
                              elapsedMs={elapsedMs}
                              onRetry={retryPrompt ? () => { void sendTextMessage(retryPrompt, { forceNewConversation: true }); } : undefined}
                              retryDisabled={isSendingMessage || !retryPrompt}
                              leadingAction={<CopyMarkdownButton markdown={content} />}
                            />
                          )}
                          {hasUiComponent && !hasSubmittedUi && (
                            <UIComponents chatId={chatId} message={msg} isActive={isActiveMsg} />
                          )}
                        </AssistantStatusRow>
                      </ChatMessage>
                    </motion.div>
                  );
                })}
                {hasActiveInteractiveComponent && (
                  <motion.div
                    key="active-form-anchor"
                    layout="position"
                    transition={chatLayoutTransition}
                    data-working-anchor
                    className="h-0"
                  />
                )}
                {hasBrowserSessions && (
                  <motion.div
                    layout="position"
                    transition={chatLayoutTransition}
                    data-browser-anchor
                  >
                    <ChatMessage type="ai" showAvatar={false}>
                      <BrowserSessionsPanel
                        sessions={browserSessions}
                        focusedSessionId={focusedBrowserSessionId}
                        browserLayoutMode={browserLayoutMode}
                        onMaximizeSession={maximizeBrowserSession}
                        onMinimizeSessions={minimizeBrowserSessions}
                        onCloseSession={removeBrowserSession}
                      />
                    </ChatMessage>
                  </motion.div>
                )}
              </motion.div>
            </motion.div>
          </LayoutGroup>
        )}

        <motion.div
          layout
          className="px-3 sm:px-6 pb-4 pt-0 max-w-[1020px] mx-auto w-full"
          transition={chatLayoutTransition}
        >
          <AnimatePresence initial={false} mode="wait">
            {activeFormMessage ? (
              <motion.div
                key="embedded-form"
                layout
                initial={{ opacity: 0, y: 16 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: 12 }}
                transition={chatLayoutTransition}
                className="w-full py-3"
                data-id="prompt-bar-form"
              >
                <div className="bg-[var(--alias-surface-basesubtle)] relative rounded-[16px] max-w-3xl mx-auto w-full">
                  <div aria-hidden="true" className="absolute border border-[var(--alias-border-subtle)] border-solid inset-[-0.5px] pointer-events-none rounded-[16.5px]" />
                  <div className="flex flex-col size-full p-[16px]">
                    <UIComponents
                      key={String((activeFormMessage as Record<string, unknown>).id ?? (activeFormMessage as Record<string, unknown>).message_db_id ?? '')}
                      chatId={chatId}
                      message={activeFormMessage}
                      isActive
                      embedded
                    />
                  </div>
                </div>
              </motion.div>
            ) : !hasBrowserSessions ? (
              <motion.div
                key="compact-prompt"
                layout
                initial={{ opacity: 0, y: 12 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: 8 }}
                transition={chatLayoutTransition}
              >
                <PromptBar
                  compact
                  isActive={true}
                  onClick={() => {}}
                  promptText={promptText}
                  setPromptText={setPromptText}
                  focusToken={promptFocusToken}
                  focusSelectionMode={promptSelectionMode}
                  handleImageUpload={handleImageUpload}
                  uploadedImages={pendingFiles}
                  removeImage={removeImage}
                  onSubmit={handleSubmit}
                  isResponding={hasAssistantActivity}
                  onStop={handleStop}
                  onViewAllImages={() => {
                    setGalleryIsFromMessage(false);
                    setShowImageGallery(true);
                  }}
                  setGalleryIsFromMessage={setGalleryIsFromMessage}
                  uploadsInProgress={uploadsInProgress}
                  hasQueuedSubmit={hasQueuedSubmit}
                  disabled={hasAssistantActivity || isSendingMessage}
                />
              </motion.div>
            ) : null
            }
          </AnimatePresence>
        </motion.div>
      </div>

      <AnimatePresence initial={false}>
        {showArtifactWorkspace && artifacts.length > 0 && (
          <motion.div
            key="artifact-workspace"
            initial={{ width: 0, opacity: 0 }}
            animate={{ width: 'auto', opacity: 1 }}
            exit={{ width: 0, opacity: 0 }}
            className="absolute inset-y-0 right-0 z-40 overflow-hidden sm:relative sm:z-0"
          >
            <ArtifactWorkspaceDrawer
              artifacts={artifacts}
              open
              onClose={() => setShowArtifactWorkspace(false)}
              isAgentWorking={hasAssistantActivity}
              editDisabled={hasAssistantActivity || isSendingMessage}
              onRequestEdit={requestArtifactEdit}
            />
          </motion.div>
        )}
      </AnimatePresence>

      <AnimatePresence>
        {showImageGallery && (
          <ImageGalleryPanel
            images={galleryIsFromMessage
              ? galleryImages.map((img, i) => ({ id: `gallery-${i}`, url: typeof img === 'string' ? img : img.url, name: typeof img === 'string' ? undefined : img.name }))
              : pendingFiles.filter((f) => f.isImage).map((f) => ({ id: f.id, url: f.previewUrl || '', name: f.file.name }))
            }
            onClose={() => setShowImageGallery(false)}
            onRemoveImage={!galleryIsFromMessage ? removeImage : undefined}
            showRemoveButton={!galleryIsFromMessage}
            inline
          />
        )}
      </AnimatePresence>
    </div>
  );
}
