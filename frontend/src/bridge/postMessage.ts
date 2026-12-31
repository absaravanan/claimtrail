import { useAuthStore } from '../stores/authStore';
import { useChatStore } from '../stores/chatStore';
import { useThemeStore, type ThemePreference } from '../stores/themeStore';

export interface ChatInitPayload {
  encToken?: string;
  workspaceId: string;
  userId: string;
  email: string;
  userName?: string;
  avatarUrl?: string;
  lockedAgentId?: string;
  hideSidepane?: boolean;
  hideNewBrief?: boolean;
  hideNotifications?: boolean;
  apiBase?: string;
  theme?: ThemePreference;
}

interface ChatInitMessage {
  type: 'chat:init';
  payload: ChatInitPayload;
}

interface ChatTokenRefreshMessage {
  type: 'chat:token-refresh';
  payload: { encToken: string };
}

interface ChatNavigateMessage {
  type: 'chat:navigate';
  payload: { chatId: string };
}

interface ChatNewMessage {
  type: 'chat:new';
}

interface ChatSwitchWorkspaceMessage {
  type: 'chat:switch-workspace';
  payload: { workspaceId: string };
}

interface ChatSetThemeMessage {
  type: 'chat:set-theme';
  payload: { theme: ThemePreference };
}

type ParentMessage =
  | ChatInitMessage
  | ChatTokenRefreshMessage
  | ChatNavigateMessage
  | ChatNewMessage
  | ChatSwitchWorkspaceMessage
  | ChatSetThemeMessage;

type NavigateCallback = (chatId: string) => void;

let navigateCallback: NavigateCallback | null = null;
let lockedParentOrigin: string | null = null;

function parseOrigin(value?: string | null): string | null {
  if (!value) return null;
  try {
    return new URL(value).origin;
  } catch {
    return null;
  }
}

function getParentOriginFromQuery(): string | null {
  return parseOrigin(new URLSearchParams(window.location.search).get('parentOrigin'));
}

function getParentOriginFromReferrer(): string | null {
  return parseOrigin(document.referrer);
}

function getExpectedParentOrigin(): string | null {
  if (lockedParentOrigin) return lockedParentOrigin;

  const queryOrigin = getParentOriginFromQuery();
  const referrerOrigin = getParentOriginFromReferrer();

  if (queryOrigin && referrerOrigin && queryOrigin !== referrerOrigin) {
    console.warn('[CopilotWidget] parentOrigin query param does not match document.referrer; using referrer origin');
    return referrerOrigin;
  }

  return referrerOrigin ?? queryOrigin;
}

function isTrustedParentEvent(event: MessageEvent): boolean {
  if (event.source !== window.parent) return false;
  if (typeof event.origin !== 'string' || !event.origin || event.origin === 'null') return false;

  const expectedOrigin = getExpectedParentOrigin();
  if (expectedOrigin && event.origin !== expectedOrigin) {
    console.warn('[CopilotWidget] Ignoring message from unexpected origin', event.origin);
    return false;
  }

  lockedParentOrigin = event.origin;
  return true;
}

export function setNavigateCallback(cb: NavigateCallback) {
  navigateCallback = cb;
}

function handleParentMessage(event: MessageEvent) {
  if (!isTrustedParentEvent(event)) return;

  const data = event.data as ParentMessage;
  if (!data || typeof data.type !== 'string') return;

  const store = useAuthStore.getState();

  switch (data.type) {
    case 'chat:init': {
      const p = data.payload;
      if (!p?.workspaceId || !p?.userId || !p?.email) {
        console.warn('[CopilotWidget] chat:init missing required fields', p);
        return;
      }
      store.setAuth({
        encToken: p.encToken || '',
        workspaceId: p.workspaceId,
        userId: p.userId,
        email: p.email,
        userName: p.userName,
        avatarUrl: p.avatarUrl,
        lockedAgentId: p.lockedAgentId,
        hideSidepane: p.hideSidepane,
        hideNewBrief: p.hideNewBrief,
        hideNotifications: p.hideNotifications,
        apiBase: p.apiBase,
      });
      if (p.theme) {
        useThemeStore.getState().setTheme(p.theme);
      }
      break;
    }
    case 'chat:token-refresh': {
      const p = data.payload;
      if (p?.encToken) {
        store.refreshToken(p.encToken);
      }
      break;
    }
    case 'chat:navigate': {
      const p = data.payload;
      if (p?.chatId && navigateCallback) {
        navigateCallback(p.chatId);
      }
      break;
    }
    case 'chat:new': {
      if (navigateCallback) {
        navigateCallback('');
      }
      break;
    }
    case 'chat:switch-workspace': {
      const p = data.payload;
      if (!p?.workspaceId) {
        console.warn('[CopilotWidget] chat:switch-workspace missing workspaceId', p);
        return;
      }
      store.switchWorkspace(p.workspaceId);
      useChatStore.getState().reset();
      if (navigateCallback) {
        navigateCallback('');
      }
      sendToParent({
        type: 'chat:workspace-switched',
        payload: { workspaceId: p.workspaceId },
      });
      break;
    }
    case 'chat:set-theme': {
      const p = data.payload;
      if (p?.theme && ['light', 'dark', 'system'].includes(p.theme)) {
        useThemeStore.getState().setTheme(p.theme);
      }
      break;
    }
  }
}

/** Outbound message: widget -> parent when processing finishes and user is inactive. */
export interface ChatProcessingCompleteMessage {
  type: 'chat:processing-complete';
  payload: { title: string; body: string };
}

/** Outbound message: widget -> parent when a displayed UI component needs user attention. */
export interface ChatAttentionNeededMessage {
  type: 'chat:attention-needed';
  payload: { title: string; body: string };
}

export function sendToParent(message: { type: string; payload?: unknown }) {
  if (window.parent && window.parent !== window) {
    const targetOrigin = getExpectedParentOrigin();
    if (targetOrigin) {
      window.parent.postMessage(message, targetOrigin);
      return;
    }

    if (message.type === 'chat:ready') {
      window.parent.postMessage(message, '*');
      return;
    }

    console.warn('[CopilotWidget] Skipping postMessage because parent origin is unknown', message.type);
  }
}

export function startPostMessageBridge() {
  window.addEventListener('message', handleParentMessage);
  sendToParent({ type: 'chat:ready' });
}

export function stopPostMessageBridge() {
  window.removeEventListener('message', handleParentMessage);
  lockedParentOrigin = null;
}
