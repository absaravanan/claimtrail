export const ADMIN_AGENT_PLAYGROUND_REFRESH_EVENT = 'admin-agent-playground-refresh';

export function triggerAgentPlaygroundRefresh(): void {
  if (typeof window === 'undefined') return;
  window.dispatchEvent(new CustomEvent(ADMIN_AGENT_PLAYGROUND_REFRESH_EVENT));
}

export function subscribeAgentPlaygroundRefresh(callback: () => void): () => void {
  if (typeof window === 'undefined') {
    return () => {};
  }

  const listener = () => callback();
  window.addEventListener(ADMIN_AGENT_PLAYGROUND_REFRESH_EVENT, listener);
  return () => window.removeEventListener(ADMIN_AGENT_PLAYGROUND_REFRESH_EVENT, listener);
}
