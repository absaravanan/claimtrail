import { HashRouter, Routes, Route, useParams, Navigate } from 'react-router-dom';
import { WidgetShell } from './components/WidgetShell';
import { ErrorBoundary } from './components/ErrorBoundary';
import { AuthCallbackPage } from './components/auth/AuthCallbackPage';
import { ChatScreen } from './components/chat/ChatScreen';
import { ConversationsSidebar } from './components/chat/ConversationsSidebar';
import { useState, useEffect, useCallback, useRef } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { PanelLeftOpen } from 'lucide-react';
import { sendToParent } from './bridge/postMessage';
import { useThemeStore, syncDocumentTheme } from './stores/themeStore';
import { useChatStore } from './stores/chatStore';
import { useAuthStore } from './stores/authStore';
import { loadChats, loadChatsStatus } from './api/chat';
import type { Conversation } from './stores/chatStore';
import { useCompletionNotifier } from './hooks/useCompletionNotifier';
import { CompletionToast } from './components/chat/CompletionToast';
import { APP_NAME } from './config/appConfig';
import claimtrailIcon from './assets/claimtrail-icon.svg';
import { PatentWorkbench } from './components/patents/PatentWorkbench';

const MOBILE_BREAKPOINT = 640;
const CONVERSATION_STATUS_POLL_MS = 120000;

function isMobileViewport(): boolean {
  return (
    typeof window !== 'undefined' &&
    window.matchMedia(`(max-width: ${MOBILE_BREAKPOINT - 1}px)`).matches
  );
}

function WidgetLayout({ patentWorkbench = false }: { patentWorkbench?: boolean }) {
  const { chatId } = useParams();
  const [isMobile, setIsMobile] = useState(() => isMobileViewport());
  const [sidebarCollapsed, setSidebarCollapsed] = useState(() => isMobileViewport());
  const lockedAgentId = useAuthStore((s) => s.lockedAgentId);
  const hideSidepane = useAuthStore((s) => s.hideSidepane);
  const isLockedAgentMode = Boolean(lockedAgentId);
  const isSidebarAvailable = !isLockedAgentMode && !hideSidepane;

  const handleResize = useCallback(() => {
    sendToParent({
      type: 'chat:resize',
      payload: {
        width: document.documentElement.scrollWidth,
        height: document.documentElement.scrollHeight,
      },
    });
  }, []);

  useEffect(() => {
    const mql = window.matchMedia(`(max-width: ${MOBILE_BREAKPOINT - 1}px)`);
    const onChange = (e: MediaQueryListEvent) => {
      setIsMobile(e.matches);
      setSidebarCollapsed(e.matches);
    };
    mql.addEventListener('change', onChange);
    return () => mql.removeEventListener('change', onChange);
  }, []);

  useEffect(() => {
    const ro = new ResizeObserver(handleResize);
    ro.observe(document.documentElement);
    return () => ro.disconnect();
  }, [handleResize]);

  useCompletionNotifier();
  const hasUnread = useChatStore((s) => s.completedNotifications.length > 0);
  const conversations = useChatStore((s) => s.conversations);
  const setConversationsStatus = useChatStore((s) => s.setConversationsStatus);
  const setConversations = useChatStore((s) => s.setConversations);
  const sidebarRevealChatId = useChatStore((s) => s.sidebarRevealChatId);
  const setSidebarRevealChatId = useChatStore((s) => s.setSidebarRevealChatId);
  const { workspaceId } = useAuthStore();
  const activeChatTitle = chatId
    ? conversations.find((conversation) => conversation.id === chatId)?.title ?? 'New chat'
    : null;

  useEffect(() => {
    if (!workspaceId) return;
    let cancelled = false;

    const fetchStatus = async () => {
      if (document.visibilityState === 'hidden') return;
      const statuses = await loadChatsStatus(workspaceId);
      if (cancelled) return;
      setConversationsStatus(statuses);
    };

    const fetchConversations = async () => {
      const chats = await loadChats(workspaceId);
      if (cancelled) return;
      setConversations(
        chats.map((c: Record<string, unknown>) => ({
          id: c.conversation_id || c.id || c._id,
          title: c.title || 'New chat',
          created_at: c.created_at as string,
          updated_at: c.updated_at as string,
          meta: c.meta as Record<string, unknown>,
        })) as Conversation[],
      );
    };

    const handleVisibilityChange = () => {
      if (document.visibilityState === 'visible') {
        void fetchStatus();
      }
    };

    fetchConversations().then(fetchStatus);
    const interval = setInterval(fetchStatus, CONVERSATION_STATUS_POLL_MS);
    document.addEventListener('visibilitychange', handleVisibilityChange);
    return () => {
      cancelled = true;
      clearInterval(interval);
      document.removeEventListener('visibilitychange', handleVisibilityChange);
    };
  }, [workspaceId, setConversationsStatus, setConversations]);
  useEffect(() => {
    sendToParent({
      type: 'chat:navigated',
      payload: { chatId: chatId ?? null },
    });
  }, [chatId]);

  const handleCloseSidebar = useCallback(() => {
    setSidebarCollapsed(true);
    if (sidebarRevealChatId) setSidebarRevealChatId(null);
  }, [sidebarRevealChatId, setSidebarRevealChatId]);
  const isSidebarVisible = isSidebarAvailable && (!sidebarCollapsed || Boolean(sidebarRevealChatId));

  return (
    <div
      className="relative h-full w-full overflow-hidden bg-[var(--alias-surface-canvas)] text-[var(--alias-text---icons-primary)]"
      data-theme="Mode 1"
    >
      <div
        className="absolute inset-0"
        style={{
          backgroundImage:
            'radial-gradient(circle, var(--alias-fill-neutral-neutral) 1px, transparent 1px)',
          backgroundSize: '24px 24px',
        }}
      />
      <div className="absolute inset-0 pointer-events-none">
        <div
          className="absolute inset-0"
          style={{
            background:
              'linear-gradient(to bottom, color-mix(in oklch, var(--alias-surface-canvas) 92%, transparent) 0%, var(--alias-surface-canvas) 100%)',
          }}
        />
      </div>
      <div className="relative z-10 flex h-full">
        <AnimatePresence initial={false}>
          {isSidebarVisible && (
            <motion.div
              key="sidebar"
              initial={{ width: 0, opacity: 0 }}
              animate={{ width: isMobile ? '100%' : 280, opacity: 1 }}
              exit={{ width: 0, opacity: 0 }}
              transition={{ duration: 0.35, ease: [0.4, 0, 0.2, 1] }}
              className="shrink-0 overflow-hidden h-full"
            >
              <ConversationsSidebar onClose={handleCloseSidebar} />
            </motion.div>
          )}
        </AnimatePresence>
        <div className="relative flex flex-col flex-1 min-w-0">
          <CompletionToast />
          <div className="flex items-center justify-between gap-3 px-[16px] h-[52px] shrink-0 bg-[var(--alias-surface-canvas)]">
            <div className="flex min-w-0 items-center gap-3">
              {isLockedAgentMode ? (
                <div className="flex items-center gap-2 rounded-[8px] bg-[var(--alias-surface-subtle)] px-[10px] h-[32px]">
                  <span className="text-[14px] font-semibold leading-none text-[var(--alias-text---icons-primary)] tracking-[-0.01em]">
                    Agent Playground
                  </span>
                  <span className="rounded-full bg-[var(--alias-surface-base)] border border-[var(--alias-border-subtle)] px-[8px] py-[2px] font-mono text-[11px] text-[var(--alias-text---icons-tertiary)] leading-none">
                    {lockedAgentId}
                  </span>
                </div>
              ) : isSidebarAvailable && sidebarCollapsed ? (
                <div className="flex items-center gap-[6px]">
                  <button
                    onClick={() => setSidebarCollapsed(false)}
                    className="flex items-center justify-center size-[32px] rounded-[8px] text-[var(--alias-text---icons-secondary)] hover:bg-[var(--alias-surface-subtle)] hover:text-[var(--alias-text---icons-primary)] transition-colors"
                    aria-label="Open sidebar"
                    title="Open sidebar"
                  >
                    <PanelLeftOpen className="size-[18px]" />
                  </button>
                  <div className="flex items-center gap-[8px] pl-[4px] pr-[10px] h-[32px] relative">
                    <span
                      aria-hidden="true"
                      className="inline-block size-[22px] shrink-0 bg-[var(--alias-text---icons-primary)]"
                      style={{
                        maskImage: `url("${claimtrailIcon}")`,
                        WebkitMaskImage: `url("${claimtrailIcon}")`,
                        maskSize: 'contain',
                        WebkitMaskSize: 'contain',
                        maskRepeat: 'no-repeat',
                        WebkitMaskRepeat: 'no-repeat',
                        maskPosition: 'center',
                        WebkitMaskPosition: 'center',
                      }}
                    />
                    <span className="text-[16px] font-semibold leading-none tracking-[-0.02em] lowercase text-[var(--alias-text---icons-primary)]">
                      {APP_NAME}
                    </span>
                    {hasUnread && (
                      <span className="absolute -top-[1px] left-[14px] size-[7px] rounded-full bg-[var(--alias-fill-info-solid)] ring-2 ring-[var(--alias-surface-canvas)] animate-pulse" />
                    )}
                  </div>
                </div>
              ) : null}
              {chatId && (
                <div className="min-w-0 px-[4px]">
                  <p className="truncate font-['Inter',sans-serif] text-[14px] font-semibold leading-[20px] tracking-[-0.01em] text-[var(--alias-text---icons-primary)]">
                    {activeChatTitle}
                  </p>
                </div>
              )}
            </div>
          </div>
          {patentWorkbench ? <PatentWorkbench /> : <ChatScreen />}
        </div>
      </div>
    </div>
  );
}

function WidgetRoutes() {
  return (
    <WidgetShell>
      <Routes>
        <Route path="/" element={<WidgetLayout />} />
        <Route path="/chat/:chatId" element={<WidgetLayout />} />
        <Route path="/patents" element={<WidgetLayout patentWorkbench />} />
        <Route path="/patents/:runId" element={<WidgetLayout patentWorkbench />} />
      </Routes>
    </WidgetShell>
  );
}

function usePostHogIdentify() {
  const ready = useAuthStore((s) => s.ready);
  const userId = useAuthStore((s) => s.userId);
  const email = useAuthStore((s) => s.email);
  const userName = useAuthStore((s) => s.userName);
  const prevReady = useRef(false);

  useEffect(() => {
    const ph = window.posthog;
    if (!ph || typeof ph.identify !== 'function') return;

    if (ready && userId) {
      ph.identify(userId, {
        email: email ?? undefined,
        name: userName ?? undefined,
        userId,
      });
    } else if (prevReady.current && !ready) {
      ph.reset();
    }
    prevReady.current = ready;
  }, [ready, userId, email, userName]);
}

export default function App() {
  usePostHogIdentify();

  const theme = useThemeStore((s) => s.theme);
  const colorMode = useThemeStore((s) => s.colorMode);
  const syncWithSystem = useThemeStore((s) => s.syncWithSystem);

  useEffect(() => {
    syncDocumentTheme(colorMode);
  }, [colorMode]);

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const media = window.matchMedia('(prefers-color-scheme: dark)');
    const onChange = () => syncWithSystem();
    media.addEventListener('change', onChange);
    if (theme === 'system') syncWithSystem();
    return () => media.removeEventListener('change', onChange);
  }, [theme, syncWithSystem]);


  return (
    <div data-theme="Mode 1" data-color-mode={colorMode} className="h-full w-full">
      <ErrorBoundary>
        <HashRouter>
          <Routes>
            <Route path="/auth/callback" element={<AuthCallbackPage />} />
            <Route path="/docs/*" element={<Navigate to="/" replace />} />
            {/* Retired console URLs return to the chat workspace. */}
            <Route path="/admin/*" element={<Navigate to="/" replace />} />
            <Route path="/*" element={<WidgetRoutes />} />
          </Routes>
        </HashRouter>
      </ErrorBoundary>
    </div>
  );
}
