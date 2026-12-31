import { useEffect, useRef } from 'react';
import { useAuthStore } from '../stores/authStore';
import { refreshStandaloneSession } from '../api/client';

const KEEPALIVE_INTERVAL_MS = 10 * 60 * 1000; // 10 minutes

/**
 * Periodically refreshes the standalone JWT session while the user is active.
 * If refresh fails, clearAuth() so AuthGuard can show the login page.
 */
export function useSessionKeepalive() {
  const mode = useAuthStore((s) => s.mode);
  const ready = useAuthStore((s) => s.ready);
  const clearAuth = useAuthStore((s) => s.clearAuth);

  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const lastActivityRef = useRef(Date.now());

  useEffect(() => {
    if (mode !== 'standalone' || !ready) return;

    function onActivity() {
      lastActivityRef.current = Date.now();
    }

    const events = ['mousedown', 'keydown', 'scroll', 'touchstart'] as const;
    events.forEach((e) => window.addEventListener(e, onActivity, { passive: true }));

    async function ping() {
      if (document.visibilityState === 'hidden') return;
      if (Date.now() - lastActivityRef.current > KEEPALIVE_INTERVAL_MS) return;

      const refreshed = await refreshStandaloneSession();
      if (!refreshed) {
        clearAuth();
      }
    }

    timerRef.current = setInterval(ping, KEEPALIVE_INTERVAL_MS);

    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
      events.forEach((e) => window.removeEventListener(e, onActivity));
    };
  }, [mode, ready, clearAuth]);
}
