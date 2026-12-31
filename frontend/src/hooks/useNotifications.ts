import { useCallback, useEffect, useRef } from 'react';
import { useAuthStore } from '../stores/authStore';
import { sendToParent } from '../bridge/postMessage';
import { APP_NAME } from '../config/appConfig';

const DEFAULT_NOTIFICATION_TITLE = APP_NAME;
const PROCESSING_COMPLETE_BODY = 'Your request has been processed.';
const ATTENTION_NEEDED_BODY = 'An input form is ready for your attention.';
const COMPLETION_NOTIFICATION_DELAY_MS = 400;
const RECENT_ATTENTION_WINDOW_MS = 2_000;

interface NotificationPayload {
  title: string;
  body: string;
}

interface AttentionNotificationPayload extends Partial<NotificationPayload> {
  dedupeKey?: string;
}

interface UseNotificationsOptions {
  hasPendingAttentionInput?: () => boolean;
}

let lastAttentionNotificationAt = 0;
const recentAttentionNotificationKeys = new Map<string, number>();

function markAttentionNotification() {
  lastAttentionNotificationAt = Date.now();
}

function hasRecentAttentionNotification() {
  return Date.now() - lastAttentionNotificationAt < RECENT_ATTENTION_WINDOW_MS;
}

function hasRecentAttentionNotificationKey(dedupeKey?: string) {
  if (!dedupeKey) return false;
  const lastSeenAt = recentAttentionNotificationKeys.get(dedupeKey);
  if (!lastSeenAt) return false;
  return Date.now() - lastSeenAt < RECENT_ATTENTION_WINDOW_MS;
}

function showNativeNotification(title: string, body: string) {
  console.info('[notifications] showing native notification', { title, body });
  const n = new Notification(title, { body });
  n.onclick = () => {
    window.focus();
    n.close();
  };
}

function tryShowNativeNotification(payload: NotificationPayload): boolean {
  if (!('Notification' in window)) return false;
  if (Notification.permission !== 'granted') return false;
  showNativeNotification(payload.title, payload.body);
  return true;
}

function dispatchNotification(
  type: 'chat:processing-complete' | 'chat:attention-needed',
  payload: NotificationPayload,
  mode: 'iframe' | 'standalone' | 'unknown',
  requestPermissionInStandalone = false,
) {
  console.info('[notifications] dispatch', {
    type,
    mode,
    permission: 'Notification' in window ? Notification.permission : 'unsupported',
    hidden: document.hidden,
    hasFocus: typeof document.hasFocus === 'function' ? document.hasFocus() : undefined,
    requestPermissionInStandalone,
    payload,
  });
  if (mode === 'iframe') {
    if (tryShowNativeNotification(payload)) {
      return;
    }
    console.info('[notifications] falling back to parent postMessage', { type });
    sendToParent({
      type,
      payload,
    });
    return;
  }

  if (tryShowNativeNotification(payload)) {
    return;
  }

  if (
    requestPermissionInStandalone &&
    'Notification' in window &&
    Notification.permission === 'default'
  ) {
    console.info('[notifications] requesting permission');
    Notification.requestPermission().then((p) => {
      console.info('[notifications] permission result', { permission: p });
      if (p === 'granted') {
        showNativeNotification(payload.title, payload.body);
      }
    });
  } else if ('Notification' in window && Notification.permission !== 'granted') {
    console.warn('[notifications] notification not shown', {
      reason: 'permission-not-granted',
      permission: Notification.permission,
      type,
      mode,
    });
  } else if (!('Notification' in window)) {
    console.warn('[notifications] notification API unsupported');
  }
}

export function notifyAttentionNeeded(payload?: AttentionNotificationPayload) {
  const mode = useAuthStore.getState().mode;
  const isActivePage = !document.hidden && document.hasFocus();
  console.info('[notifications] attention needed requested', { mode, payload });
  if (isActivePage) {
    console.info('[notifications] skipping attention notification because page is active');
    return;
  }
  if (hasRecentAttentionNotificationKey(payload?.dedupeKey)) {
    console.info('[notifications] skipping duplicate attention notification', {
      dedupeKey: payload?.dedupeKey,
    });
    return;
  }
  markAttentionNotification();
  if (payload?.dedupeKey) {
    recentAttentionNotificationKeys.set(payload.dedupeKey, Date.now());
  }
  dispatchNotification(
    'chat:attention-needed',
    {
      title: payload?.title || DEFAULT_NOTIFICATION_TITLE,
      body: payload?.body || ATTENTION_NEEDED_BODY,
    },
    mode,
    true,
  );
}

export function useNotifications(options: UseNotificationsOptions = {}) {
  const mode = useAuthStore((s) => s.mode);
  const completionTimeoutRef = useRef<number | null>(null);
  const hasPendingAttentionInputRef = useRef(options.hasPendingAttentionInput);

  useEffect(() => {
    hasPendingAttentionInputRef.current = options.hasPendingAttentionInput;
  }, [options.hasPendingAttentionInput]);

  useEffect(() => {
    return () => {
      if (completionTimeoutRef.current !== null) {
        window.clearTimeout(completionTimeoutRef.current);
      }
    };
  }, []);

  const notifyProcessingComplete = useCallback(() => {
    const payload = {
      title: DEFAULT_NOTIFICATION_TITLE,
      body: PROCESSING_COMPLETE_BODY,
    };
    const isInactivePage = document.hidden || !document.hasFocus();
    console.info('[notifications] processing complete callback', {
      mode,
      hidden: document.hidden,
      hasFocus: document.hasFocus(),
      isInactivePage,
    });
    if (isInactivePage) {
      if (completionTimeoutRef.current !== null) {
        window.clearTimeout(completionTimeoutRef.current);
      }
      completionTimeoutRef.current = window.setTimeout(() => {
        completionTimeoutRef.current = null;
        if (hasRecentAttentionNotification()) {
          console.info('[notifications] skipping generic processing notification because recent ask_user_input notification exists');
          return;
        }
        if (hasPendingAttentionInputRef.current?.()) {
          console.info('[notifications] skipping generic processing notification because a pending attention input exists');
          return;
        }
        dispatchNotification('chat:processing-complete', payload, mode, true);
      }, COMPLETION_NOTIFICATION_DELAY_MS);
    } else {
      console.info('[notifications] skipping processing notification because page is active');
    }
  }, [mode]);

  return { notifyAttentionNeeded, notifyProcessingComplete };
}
