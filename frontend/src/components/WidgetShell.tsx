import { useEffect, useState, useRef, useCallback } from 'react';
import { useAuthStore } from '../stores/authStore';
import { startPostMessageBridge, stopPostMessageBridge, setNavigateCallback } from '../bridge/postMessage';
import { useNavigate } from 'react-router-dom';
import { Loader2 } from 'lucide-react';
import { AuthGuard } from './auth/AuthGuard';
import { getProfile } from '../api/auth';
import { useSessionKeepalive } from '../hooks/useSessionKeepalive';
import { getUrlInitParams } from '../utils/urlParams';
import { resolveWorkspaceIdForProfile } from '../utils/authWorkspace';
import { AgentSettingsHost } from './AgentSettingsHost';
import { useThemeStore } from '../stores/themeStore';

const IFRAME_INIT_GRACE_MS = 5_000;

function isInIframe(): boolean {
  try {
    return window.self !== window.top;
  } catch {
    return true;
  }
}

export function WidgetShell({ children }: { children: React.ReactNode }) {
  const { ready, mode, setMode, setAuth } = useAuthStore();
  const navigate = useNavigate();
  const [iframeFallbackDone, setIframeFallbackDone] = useState(false);
  const [needsLogin, setNeedsLogin] = useState(false);
  const timeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useSessionKeepalive();

  const populateAuth = useCallback(
    (profile: { _id: string; email: string; name?: string; imageUrl?: string; lastActiveWorkspaceId?: string; workspaces?: Array<{ _id: string }> }) => {
      const workspaceId = resolveWorkspaceIdForProfile(profile);
      if (!workspaceId) return false;

      setAuth({
        encToken: '',
        workspaceId,
        userId: profile._id,
        email: profile.email,
        userName: profile.name,
        avatarUrl: profile.imageUrl,
        hideSidepane: false,
        hideNewBrief: false,
        hideNotifications: false,
      });
      return true;
    },
    [setAuth],
  );

  useEffect(() => {
    setNavigateCallback((chatId: string) => {
      navigate(chatId ? `/chat/${chatId}` : '/');
    });
  }, [navigate]);

  useEffect(() => {
    const urlParams = getUrlInitParams();
    if (urlParams) {
      setMode('iframe');
      setAuth({
        encToken: urlParams.encToken || '',
        workspaceId: urlParams.workspaceId,
        userId: urlParams.userId,
        email: urlParams.email,
        userName: urlParams.userName,
        avatarUrl: urlParams.avatarUrl,
        lockedAgentId: urlParams.lockedAgentId,
        hideSidepane: urlParams.hideSidepane,
        hideNewBrief: urlParams.hideNewBrief,
        hideNotifications: urlParams.hideNotifications,
        apiBase: urlParams.apiBase,
      });
      if (urlParams.theme) {
        useThemeStore.getState().setTheme(urlParams.theme);
      }
      startPostMessageBridge();
      return () => {
        stopPostMessageBridge();
      };
    }

    const iframe = isInIframe();
    setMode(iframe ? 'iframe' : 'standalone');

    if (iframe) {
      startPostMessageBridge();

      timeoutRef.current = setTimeout(async () => {
        const { ready: isReady } = useAuthStore.getState();
        if (isReady) return;

        try {
          const profile = await getProfile();
          if (profile?._id && populateAuth(profile)) {
            setIframeFallbackDone(true);
            return;
          }
        } catch { /* no valid session */ }

        setIframeFallbackDone(true);
        setNeedsLogin(true);
      }, IFRAME_INIT_GRACE_MS);

      return () => {
        stopPostMessageBridge();
        if (timeoutRef.current) clearTimeout(timeoutRef.current);
      };
    }
  }, [setMode, setAuth, populateAuth]);

  useEffect(() => {
    if (ready && timeoutRef.current) {
      clearTimeout(timeoutRef.current);
      timeoutRef.current = null;
    }
  }, [ready]);

  const content = <>{children}<AgentSettingsHost /></>;

  if (mode === 'unknown') {
    return (
      <div className="h-full flex items-center justify-center bg-[var(--alias-surface-canvas)]">
        <Loader2 className="size-8 text-[var(--alias-border-focus)] animate-spin" />
      </div>
    );
  }

  if (mode === 'standalone') {
    return <AuthGuard>{content}</AuthGuard>;
  }

  if (needsLogin && !ready) {
    return <AuthGuard>{content}</AuthGuard>;
  }

  if (!ready && !iframeFallbackDone) {
    return (
      <div className="h-full flex items-center justify-center bg-[var(--alias-surface-canvas)]">
        <div className="flex flex-col items-center gap-3">
          <Loader2 className="size-8 text-[var(--alias-border-focus)] animate-spin" />
          <p className="text-[var(--alias-text---icons-tertiary)] text-sm">Waiting for initialization...</p>
        </div>
      </div>
    );
  }

  return content;
}
