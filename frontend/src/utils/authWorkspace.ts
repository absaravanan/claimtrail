export interface WorkspaceProfile {
  lastActiveWorkspaceId?: string;
  workspaces?: Array<{ _id: string }>;
}

const LAST_WORKSPACE_STORAGE_KEY = 'copilot:last-workspace-id';

export function getStoredWorkspaceId(): string | null {
  if (typeof window === 'undefined') return null;
  return window.localStorage?.getItem(LAST_WORKSPACE_STORAGE_KEY) ?? null;
}

export function storeWorkspaceId(workspaceId: string | null): void {
  if (typeof window === 'undefined') return;
  if (!window.localStorage) return;
  if (workspaceId) {
    window.localStorage.setItem(LAST_WORKSPACE_STORAGE_KEY, workspaceId);
    return;
  }
  window.localStorage.removeItem(LAST_WORKSPACE_STORAGE_KEY);
}

export function resolveWorkspaceIdForProfile(profile: WorkspaceProfile): string {
  const availableWorkspaceIds = (profile.workspaces ?? [])
    .map((workspace) => workspace._id)
    .filter(Boolean);
  const storedWorkspaceId = getStoredWorkspaceId();

  if (storedWorkspaceId && availableWorkspaceIds.includes(storedWorkspaceId)) {
    return storedWorkspaceId;
  }

  if (
    profile.lastActiveWorkspaceId &&
    (availableWorkspaceIds.length === 0 || availableWorkspaceIds.includes(profile.lastActiveWorkspaceId))
  ) {
    return profile.lastActiveWorkspaceId;
  }

  return availableWorkspaceIds[0] ?? '';
}
