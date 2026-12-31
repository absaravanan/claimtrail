import { create } from 'zustand';
import type { ConversationStatusEntry } from '../api/chat';

export interface Conversation {
  id: string;
  title: string;
  created_at?: string;
  updated_at?: string;
  meta?: Record<string, unknown>;
}

export interface Message {
  id?: string;
  message_db_id?: string;
  client_message_id?: string;
  created_at?: string | null;
  role: 'user' | 'assistant';
  type?: 'text' | 'message' | 'reasoning' | 'thinking' | 'streaming';
  content: string | null;
  hidden?: boolean;
  chatId?: string;
  request_id?: string;
  additional_kwargs?: {
    ui_components?: {
      name?: string;
      props?: Record<string, unknown>;
      submitted?: boolean;
      submitted_values?: Record<string, unknown>;
    };
    [key: string]: unknown;
  };
  meta?: Record<string, unknown>;
}

export interface CompletedNotification {
  id: string;
  chatId: string;
  title: string;
  addedAt: number;
}

export interface BrowserSession {
  sessionId: string;
  novncUrl: string;
  displayWidth?: number;
  displayHeight?: number;
  viewerRefreshVersion?: number;
}

export type BrowserLayoutMode = 'minimized' | 'maximized';

function resolveBrowserLayoutMode(
  nextSessionCount: number,
  currentMode: BrowserLayoutMode,
): BrowserLayoutMode {
  if (nextSessionCount === 0) return 'minimized';
  if (nextSessionCount === 1) return 'maximized';
  if (currentMode === 'maximized') return 'maximized';
  return 'minimized';
}

export interface ChatState {
  conversations: Conversation[];
  conversationsStatus: Record<string, ConversationStatusEntry>;
  activeChatId: string | null;
  messages: Message[];
  streamingMessage: Message | null;
  isFetchingChat: boolean;
  autonomy: number;
  selectedModel: string | null;
  completedNotifications: CompletedNotification[];
  sidebarRevealChatId: string | null;
  browserSessions: BrowserSession[];
  focusedBrowserSessionId: string | null;
  browserLayoutMode: BrowserLayoutMode;
  agentSettingsOpen: boolean;
  agentSettingsSection: string;
  agentSettingsPromptText: string | null;

  setConversations: (conversations: Conversation[]) => void;
  updateConversationTitle: (conversationId: string, title: string, updatedAt?: string) => void;
  setConversationsStatus: (status: Record<string, ConversationStatusEntry>) => void;
  setActiveChatId: (chatId: string | null) => void;
  setMessages: (messages: Message[] | ((prev: Message[]) => Message[])) => void;
  appendMessage: (message: Message) => void;
  updateMessages: (updater: (prev: Message[]) => Message[]) => void;
  setStreamingMessage: (msg: Message | null) => void;
  appendToStreamingMessage: (token: string, chatId?: string) => void;
  setIsFetchingChat: (loading: boolean) => void;
  setAutonomy: (level: number) => void;
  setSelectedModel: (model: string | null) => void;
  addCompletedNotification: (chatId: string, title: string) => void;
  removeCompletedNotification: (id: string) => void;
  setSidebarRevealChatId: (chatId: string | null) => void;
  setBrowserSessions: (sessions: BrowserSession[]) => void;
  upsertBrowserSession: (session: BrowserSession) => void;
  refreshBrowserSession: (sessionId: string) => void;
  removeBrowserSession: (sessionId: string) => void;
  clearBrowserSessions: () => void;
  setFocusedBrowserSessionId: (sessionId: string | null) => void;
  setBrowserLayoutMode: (layoutMode: BrowserLayoutMode) => void;
  maximizeBrowserSession: (sessionId: string) => void;
  minimizeBrowserSessions: () => void;
  openAgentSettings: (section?: string) => void;
  closeAgentSettings: () => void;
  setAgentSettingsPromptText: (text: string | null) => void;
  reset: () => void;
}

const STREAM_BATCH_MS = 100;
let tokenBuffer = '';
let timerId: ReturnType<typeof setTimeout> | null = null;
let pendingChatId: string | undefined;

function withRefreshVersion(
  sessions: BrowserSession[],
  previousSessions: BrowserSession[],
): BrowserSession[] {
  const previousById = new Map(
    previousSessions.map((session) => [session.sessionId, session.viewerRefreshVersion]),
  );
  return sessions.map((session) => ({
    ...session,
    viewerRefreshVersion: session.viewerRefreshVersion ?? previousById.get(session.sessionId) ?? 0,
  }));
}

export const useChatStore = create<ChatState>((set) => ({
  conversations: [],
  conversationsStatus: {},
  activeChatId: null,
  messages: [],
  streamingMessage: null,
  isFetchingChat: false,
  autonomy: 3,
  selectedModel: null,
  completedNotifications: [],
  sidebarRevealChatId: null,
  browserSessions: [],
  focusedBrowserSessionId: null,
  browserLayoutMode: 'minimized',
  agentSettingsOpen: false,
  agentSettingsSection: 'general',
  agentSettingsPromptText: null,

  openAgentSettings: (section = 'general') =>
    set({ agentSettingsOpen: true, agentSettingsSection: section }),
  closeAgentSettings: () => set({ agentSettingsOpen: false }),
  setAgentSettingsPromptText: (agentSettingsPromptText) => set({ agentSettingsPromptText }),

  setConversations: (conversations) => set({ conversations }),
  updateConversationTitle: (conversationId, title, updatedAt) =>
    set((state) => {
      const existingConversation = state.conversations.find(
        (conversation) => conversation.id === conversationId,
      );
      if (!existingConversation) {
        return {
          conversations: [
            {
              id: conversationId,
              title,
              updated_at: updatedAt,
            },
            ...state.conversations,
          ],
        };
      }
      return {
        conversations: state.conversations.map((conversation) =>
          conversation.id === conversationId
            ? {
                ...conversation,
                title,
                updated_at: updatedAt ?? conversation.updated_at,
              }
            : conversation,
        ),
      };
    }),
  setConversationsStatus: (conversationsStatus) => set({ conversationsStatus }),
  setActiveChatId: (activeChatId) => set({ activeChatId }),
  setMessages: (messagesOrUpdater) =>
    set((state) => ({
      messages:
        typeof messagesOrUpdater === 'function'
          ? messagesOrUpdater(state.messages)
          : messagesOrUpdater,
    })),
  appendMessage: (message) =>
    set((state) => ({ messages: [...state.messages, message] })),
  updateMessages: (updater) =>
    set((state) => ({ messages: updater(state.messages) })),
  setStreamingMessage: (msg) => {
    if (msg === null && tokenBuffer) {
      if (timerId !== null) { clearTimeout(timerId); timerId = null; }
      const buffered = tokenBuffer;
      tokenBuffer = '';
      set((state) => ({
        streamingMessage: state.streamingMessage
          ? { ...state.streamingMessage, content: (state.streamingMessage.content ?? '') + buffered }
          : state.streamingMessage,
      }));
    }
    set({ streamingMessage: msg });
  },
  appendToStreamingMessage: (token, chatId) => {
    tokenBuffer += token;
    pendingChatId = chatId;
    if (timerId !== null) return;
    timerId = setTimeout(() => {
      const buffered = tokenBuffer;
      const cid = pendingChatId;
      tokenBuffer = '';
      timerId = null;
      set((state) => {
        if (state.streamingMessage) {
          return {
            streamingMessage: {
              ...state.streamingMessage,
              content: (state.streamingMessage.content ?? '') + buffered,
            },
          };
        }
        return {
          streamingMessage: {
            id: `streaming-${Date.now()}`,
            role: 'assistant' as const,
            type: 'streaming' as const,
            content: buffered,
            chatId: cid,
          },
        };
      });
    }, STREAM_BATCH_MS);
  },
  setIsFetchingChat: (isFetchingChat) => set({ isFetchingChat }),
  setAutonomy: (autonomy) => set({ autonomy }),
  setSelectedModel: (selectedModel) => set({ selectedModel }),
  addCompletedNotification: (chatId, title) =>
    set((state) => {
      if (state.completedNotifications.some((n) => n.chatId === chatId)) return state;
      return {
        completedNotifications: [
          ...state.completedNotifications,
          { id: `notif-${Date.now()}-${chatId}`, chatId, title, addedAt: Date.now() },
        ],
      };
    }),
  removeCompletedNotification: (id) =>
    set((state) => ({
      completedNotifications: state.completedNotifications.filter((n) => n.id !== id),
    })),
  setSidebarRevealChatId: (sidebarRevealChatId) => set({ sidebarRevealChatId }),
  setBrowserSessions: (browserSessions) =>
    set((state) => {
      const nextSessions = withRefreshVersion(browserSessions, state.browserSessions);
      const nextFocus =
        nextSessions.some((session) => session.sessionId === state.focusedBrowserSessionId)
          ? state.focusedBrowserSessionId
          : nextSessions[0]?.sessionId ?? null;
      return {
        browserSessions: nextSessions,
        focusedBrowserSessionId: nextFocus,
        browserLayoutMode: resolveBrowserLayoutMode(
          nextSessions.length,
          state.browserLayoutMode,
        ),
      };
    }),
  upsertBrowserSession: (browserSession) =>
    set((state) => {
      const existingIndex = state.browserSessions.findIndex(
        (session) => session.sessionId === browserSession.sessionId,
      );
      const nextSessions = existingIndex === -1
        ? [
            {
              ...browserSession,
              viewerRefreshVersion: browserSession.viewerRefreshVersion ?? 0,
            },
            ...state.browserSessions,
          ]
        : state.browserSessions.map((session, index) =>
            index === existingIndex
              ? {
                  ...session,
                  ...browserSession,
                  viewerRefreshVersion:
                    (browserSession.viewerRefreshVersion ?? session.viewerRefreshVersion ?? 0) + 1,
                }
              : session,
          );
      return {
        browserSessions: nextSessions,
        focusedBrowserSessionId: state.focusedBrowserSessionId ?? browserSession.sessionId,
        browserLayoutMode: resolveBrowserLayoutMode(
          nextSessions.length,
          state.browserLayoutMode,
        ),
      };
    }),
  refreshBrowserSession: (sessionId) =>
    set((state) => ({
      browserSessions: state.browserSessions.map((session) =>
        session.sessionId === sessionId
          ? {
              ...session,
              viewerRefreshVersion: (session.viewerRefreshVersion ?? 0) + 1,
            }
          : session,
      ),
    })),
  removeBrowserSession: (sessionId) =>
    set((state) => {
      const nextSessions = state.browserSessions.filter((session) => session.sessionId !== sessionId);
      return {
        browserSessions: nextSessions,
        focusedBrowserSessionId:
          state.focusedBrowserSessionId === sessionId
            ? nextSessions[0]?.sessionId ?? null
            : state.focusedBrowserSessionId,
        browserLayoutMode: resolveBrowserLayoutMode(
          nextSessions.length,
          state.browserLayoutMode,
        ),
      };
    }),
  clearBrowserSessions: () => set({
    browserSessions: [],
    focusedBrowserSessionId: null,
    browserLayoutMode: 'minimized',
  }),
  setFocusedBrowserSessionId: (focusedBrowserSessionId) => set({ focusedBrowserSessionId }),
  setBrowserLayoutMode: (browserLayoutMode) => set({ browserLayoutMode }),
  maximizeBrowserSession: (sessionId) =>
    set((state) => {
      const targetSession = state.browserSessions.find((session) => session.sessionId === sessionId);
      if (!targetSession) return state;
      return {
        focusedBrowserSessionId: sessionId,
        browserLayoutMode: 'maximized',
      };
    }),
  minimizeBrowserSessions: () => set((state) => ({
    browserLayoutMode: state.browserSessions.length === 1 ? 'maximized' : 'minimized',
  })),
  reset: () =>
    set({
      conversations: [],
      conversationsStatus: {},
      activeChatId: null,
      messages: [],
      streamingMessage: null,
      isFetchingChat: false,
      completedNotifications: [],
      sidebarRevealChatId: null,
      browserSessions: [],
      focusedBrowserSessionId: null,
      browserLayoutMode: 'minimized',
    }),
}));
