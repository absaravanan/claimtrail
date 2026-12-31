import { useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { getProfile } from '../../api/auth';
import { useAuthStore } from '../../stores/authStore';

export function AuthCallbackPage() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const [error, setError] = useState('');

  useEffect(() => {
    let cancelled = false;

    async function completeCallback() {
      const accessToken = searchParams.get('access_token');
      const refreshToken = searchParams.get('refresh_token');

      if (!accessToken || !refreshToken) {
        if (!cancelled) {
          setError('Missing authentication tokens in the callback URL');
        }
        return;
      }

      useAuthStore.getState().setSessionTokens({
        accessToken,
        refreshToken,
      });

      const profile = await getProfile().catch(() => null);
      if (!profile?._id) {
        useAuthStore.getState().clearAuth();
        if (!cancelled) {
          setError('Signed in with Google, but failed to load your profile');
        }
        return;
      }

      if (!cancelled) {
        navigate('/', { replace: true });
      }
    }

    void completeCallback();
    return () => {
      cancelled = true;
    };
  }, [navigate, searchParams]);

  return (
    <div className="flex min-h-screen items-center justify-center bg-[var(--alias-surface-canvas)] px-6">
      <div className="flex flex-col items-center gap-3 text-center">
        {error ? (
          <>
            <p className="text-[16px] font-medium text-[var(--alias-text---icons-primary)]">
              Authentication failed
            </p>
            <p className="max-w-md text-[14px] text-[var(--alias-text---icons-secondary)]">
              {error}
            </p>
          </>
        ) : (
          <>
            <Loader2 className="size-8 animate-spin text-[var(--alias-border-focus)]" />
            <p className="text-[14px] text-[var(--alias-text---icons-secondary)]">
              Completing sign-in...
            </p>
          </>
        )}
      </div>
    </div>
  );
}
