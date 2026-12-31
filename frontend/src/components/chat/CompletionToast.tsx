import { useEffect, useRef, useCallback, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { motion, AnimatePresence } from 'framer-motion';
import { X, MessageSquare, ArrowRight } from 'lucide-react';
import { useChatStore } from '../../stores/chatStore';
import { useAuthStore } from '../../stores/authStore';
import { markConversationRead } from '../../api/chat';

const AUTO_DISMISS_MS = 20_000;

export function CompletionToast() {
  const navigate = useNavigate();
  const workspaceId = useAuthStore((s) => s.workspaceId);
  const hideNotifications = useAuthStore((s) => s.hideNotifications);
  const notifications = useChatStore((s) => s.completedNotifications);
  const removeNotification = useChatStore((s) => s.removeCompletedNotification);
  const setSidebarRevealChatId = useChatStore((s) => s.setSidebarRevealChatId);

  const [expanded, setExpanded] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const timersRef = useRef<Map<string, ReturnType<typeof setTimeout>>>(new Map());

  // Auto-dismiss timers
  useEffect(() => {
    for (const notif of notifications) {
      if (timersRef.current.has(notif.id)) continue;
      const timer = setTimeout(() => {
        timersRef.current.delete(notif.id);
        removeNotification(notif.id);
      }, AUTO_DISMISS_MS);
      timersRef.current.set(notif.id, timer);
    }

    return () => {
      for (const timer of timersRef.current.values()) clearTimeout(timer);
      timersRef.current.clear();
    };
  }, [notifications, removeNotification]);

  // Collapse when notifications drop to 0 or 1
  useEffect(() => {
    if (notifications.length <= 1) setExpanded(false);
  }, [notifications.length]);

  // Click-outside closes dropdown
  useEffect(() => {
    if (!expanded) return;
    const handler = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setExpanded(false);
      }
    };
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, [expanded]);

  const single = notifications.length === 1;

  const handlePillClick = useCallback(() => {
    if (single) {
      const notif = notifications[0];
      removeNotification(notif.id);
      if (workspaceId) markConversationRead(workspaceId, notif.chatId);
      setSidebarRevealChatId(notif.chatId);
      navigate(`/chat/${notif.chatId}`);
    } else {
      setExpanded((v) => !v);
    }
  }, [single, notifications, removeNotification, workspaceId, navigate, setSidebarRevealChatId]);

  const handleNavigate = useCallback(
    (chatId: string, notifId: string) => {
      removeNotification(notifId);
      if (workspaceId) markConversationRead(workspaceId, chatId);
      setSidebarRevealChatId(chatId);
      setExpanded(false);
      navigate(`/chat/${chatId}`);
    },
    [removeNotification, workspaceId, navigate, setSidebarRevealChatId],
  );

  const handleDismissAll = useCallback(
    (e: React.MouseEvent) => {
      e.stopPropagation();
      for (const n of notifications) removeNotification(n.id);
      setExpanded(false);
    },
    [notifications, removeNotification],
  );

  if (hideNotifications || notifications.length === 0) return null;

  const title = single ? notifications[0].title : undefined;

  return (
    <div ref={containerRef} className="absolute top-14 right-4 z-50">
      <AnimatePresence>
        <motion.button
          key="pill"
          initial={{ opacity: 0, x: 16 }}
          animate={{ opacity: 1, x: 0 }}
          exit={{ opacity: 0, x: 16 }}
          transition={{ type: 'spring', stiffness: 500, damping: 30 }}
          onClick={handlePillClick}
          className="flex items-center gap-2 whitespace-nowrap rounded-full bg-[var(--alias-fill-info-solid)] pl-3 pr-2 py-1.5 font-['Inter',sans-serif] text-[var(--alias-text---icons-onfill)] shadow-lg transition-all active:scale-[0.97] cursor-pointer hover:bg-[var(--alias-fill-info-solidhover)]"
        >
          <MessageSquare className="size-3.5 shrink-0" />
          <span className="text-[12px] font-semibold leading-none">
            {single
              ? 'Response ready'
              : `${notifications.length} responses ready`}
          </span>
          {title && (
            <>
              <span className="text-[12px] text-white/50 leading-none">&middot;</span>
              <span className="text-[12px] text-white/80 leading-none max-w-[140px] truncate">
                {title}
              </span>
            </>
          )}
          <span
            role="button"
            tabIndex={0}
            onClick={handleDismissAll}
            onKeyDown={(e) => { if (e.key === 'Enter') handleDismissAll(e as unknown as React.MouseEvent); }}
            className="ml-0.5 p-0.5 rounded-full hover:bg-white/20 transition-colors"
            aria-label="Dismiss"
          >
            <X className="size-3" />
          </span>
        </motion.button>
      </AnimatePresence>

      <AnimatePresence>
        {expanded && (
          <motion.div
            key="dropdown"
            initial={{ opacity: 0, y: -4, scale: 0.95 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: -4, scale: 0.95 }}
            transition={{ type: 'spring', stiffness: 500, damping: 30 }}
            className="mt-1.5 w-[280px] rounded-[12px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] shadow-xl overflow-hidden font-['Inter',sans-serif]"
            style={{ originX: 1, originY: 0 }}
          >
            <div className="py-1">
              {notifications.map((notif) => (
                <button
                  key={notif.id}
                  onClick={() => handleNavigate(notif.chatId, notif.id)}
                  className="flex items-center gap-2.5 w-full px-3 py-2.5 text-left hover:bg-[var(--alias-surface-subtle)] transition-colors group"
                >
                  <MessageSquare className="size-3.5 text-[var(--alias-text---icons-link)] shrink-0" />
                  <span className="flex-1 min-w-0 text-[13px] font-medium text-[var(--alias-text---icons-primary)] truncate">
                    {notif.title}
                  </span>
                  <ArrowRight className="size-3.5 text-[var(--alias-text---icons-muted)] opacity-0 group-hover:opacity-100 transition-opacity shrink-0" />
                </button>
              ))}
            </div>
            <div className="border-t border-[var(--alias-border-subtle)] px-3 py-2">
              <button
                onClick={handleDismissAll}
                className="text-[11px] font-medium text-[var(--alias-text---icons-muted)] hover:text-[var(--alias-text---icons-secondary)] transition-colors"
              >
                Dismiss all
              </button>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
