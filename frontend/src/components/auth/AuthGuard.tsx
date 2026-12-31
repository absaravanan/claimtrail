import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { Loader2 } from 'lucide-react';
import { useAuthStore } from '../../stores/authStore';
import { getAuthConfig, getProfile } from '../../api/auth';
import { resolveWorkspaceIdForProfile } from '../../utils/authWorkspace';
import { LoginPage, type LoginUserData } from './LoginPage';

export function AuthGuard({ children }: { children: ReactNode }) {
  const { ready, setAuth } = useAuthStore();
  const [checking, setChecking] = useState(true);
  const [needsLogin, setNeedsLogin] = useState(false);
  const [bootstrapError, setBootstrapError] = useState<string | null>(null);
  const [retry, setRetry] = useState(0);

  const populateAuth = useCallback(
    (profile: { _id: string; email: string; name?: string; imageUrl?: string; lastActiveWorkspaceId?: string; workspaces?: Array<{ _id: string }> }) => {
      const workspaceId = resolveWorkspaceIdForProfile(profile);

      if (!workspaceId) {
        console.error('[CopilotWidget] No workspace found for user');
        return false;
      }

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
    if (ready) { setChecking(false); return; }
    let disposed = false;
    let retryTimer: ReturnType<typeof setTimeout> | undefined;
    setChecking(true);
    setNeedsLogin(false);
    setBootstrapError(null);
    async function checkExistingSession() {
      try {
        const config = await getAuthConfig();
        const profile = await getProfile({ throwOnUnavailable: true });
        if (disposed) return;
        if (profile?._id && populateAuth(profile)) {
          setNeedsLogin(false);
        } else if (config.auth_enabled) {
          setNeedsLogin(true);
        } else {
          throw new Error('The server is starting your local workspace. Retrying…');
        }
      } catch (error) {
        if (disposed) return;
        setBootstrapError(error instanceof Error ? error.message : 'Could not connect to the server. Retrying…');
        retryTimer = setTimeout(() => setRetry(value => value + 1), 4000);
      } finally {
        if (!disposed) setChecking(false);
      }
    }
    void checkExistingSession();
    return () => { disposed = true; if (retryTimer) clearTimeout(retryTimer); };
  }, [populateAuth, ready, retry]);

  const handleLoginSuccess = useCallback(
    (userData: LoginUserData) => {
      if (populateAuth(userData)) {
        setNeedsLogin(false);
      }
    },
    [populateAuth],
  );

  if (bootstrapError && !ready) {
    return <div className="h-full flex items-center justify-center p-6">
      <div role="alert" className="flex max-w-md flex-col items-center gap-3 text-center">
        <p className="text-sm">{bootstrapError}</p>
        <button className="rounded-lg bg-blue-600 px-4 py-2 text-sm text-white" onClick={() => setRetry(value => value + 1)}>Retry connection</button>
      </div>
    </div>;
  }

  if (checking && !ready) {
    return (
      <div className="h-full flex items-center justify-center">
        <div className="flex flex-col items-center gap-3">
          <Loader2 className="size-8 text-[#2d58ff] animate-spin" />
          <p className="text-[#84828e] text-sm">Connecting to your workspace...</p>
        </div>
      </div>
    );
  }

  if (needsLogin && !ready) {
    return <LoginPage onLoginSuccess={handleLoginSuccess} />;
  }

  if (!ready) return null;
  return <>{children}</>;
}
