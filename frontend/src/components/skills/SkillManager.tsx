import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ArrowLeft,
  Check,
  ChevronLeft,
  ChevronRight,
  Lock,
  Pencil,
  Plus,
  RefreshCcw,
  Trash2,
  X,
} from 'lucide-react';
import { useAuthStore } from '../../stores/authStore';
import {
  allowSkillForAgent,
  assignDefaultSkillToAgent,
  createSkill,
  deleteSkill,
  fetchMeRbac,
  getSkill,
  listAdminAgents,
  listSkills,
  listUserSkills,
  removeSkillAssignmentsForAgent,
  updateSkill,
  type AdminAgentMetadata,
  type PaginatedResult,
  type SkillCreatePayload,
  type SkillDetail,
  type SkillItem,
  type SkillUpdatePayload,
} from '../../api/admin';
import { MarkdownPreview } from '../shared/MarkdownPreview';
import { triggerAgentPlaygroundRefresh } from '../../utils/adminRefresh';

export type SkillManagerScope = 'admin' | 'user';

type ScopeFilter = '' | 'global' | 'workspace' | 'user';
type ActiveFilter = 'true' | 'false' | '';
type EditorMode = 'list' | 'create' | 'edit';
type ContentViewMode = 'preview' | 'edit';
type SkillFormPayload = {
  skill: SkillCreatePayload | SkillUpdatePayload;
  allowedAgentIds: string[];
  defaultAgentIds: string[];
};

const SCOPE_COLORS: Record<string, string> = {
  global: 'bg-[var(--alias-surface-info)] text-[var(--alias-text---icons-infocont)]',
  workspace: 'bg-[var(--alias-surface-info)] text-[var(--alias-text---icons-infocont)]',
  user: 'bg-[var(--alias-surface-warning)] text-[var(--alias-text---icons-warningcont)]',
};

interface SkillListApi {
  list: (opts: {
    page?: number;
    page_size?: number;
    scope_type?: string;
    workspace_id?: string;
    is_active?: boolean;
    include_defaults?: boolean;
    q?: string;
  }) => Promise<PaginatedResult<SkillItem>>;
}

const SKILL_LIST_API: Record<SkillManagerScope, SkillListApi> = {
  admin: {
    list: listSkills,
  },
  user: {
    list: (opts) =>
      listUserSkills({
        page: opts.page,
        page_size: opts.page_size,
        scope_type: opts.scope_type,
        is_active: opts.is_active,
        include_defaults: opts.include_defaults ?? true,
        q: opts.q,
      }),
  },
};

function SkillForm({
  initial,
  workspaceId,
  availableAgents,
  onSave,
  onCancel,
  saving,
  scope,
  readOnly = false,
}: {
  initial?: SkillDetail | null;
  workspaceId: string;
  availableAgents: AdminAgentMetadata[];
  onSave: (payload: SkillFormPayload) => void;
  onCancel: () => void;
  saving: boolean;
  scope: SkillManagerScope;
  readOnly?: boolean;
}) {
  const [name, setName] = useState(initial?.name ?? '');
  const [summary, setSummary] = useState(initial?.summary ?? '');
  const [content, setContent] = useState(initial?.content ?? '');
  const [scopeType, setScopeType] = useState<'global' | 'workspace' | 'user'>(
    initial?.scope_type ?? (scope === 'user' ? 'user' : 'global'),
  );
  const [isPublic, setIsPublic] = useState(initial?.is_public ?? false);
  const [allowedAgentIds, setAllowedAgentIds] = useState<string[]>(initial?.allowed_agent_ids ?? []);
  const [defaultAgentIds, setDefaultAgentIds] = useState<string[]>(initial?.default_agent_ids ?? []);
  const [contentViewMode, setContentViewMode] = useState<ContentViewMode>('preview');

  const toggleAllowedAgent = (agentId: string, checked: boolean) => {
    setAllowedAgentIds((current) => {
      const next = checked
        ? Array.from(new Set([...current, agentId]))
        : current.filter((value) => value !== agentId);
      return next;
    });
    if (!checked) {
      setDefaultAgentIds((current) => current.filter((value) => value !== agentId));
    }
  };

  const toggleDefaultAgent = (agentId: string, checked: boolean) => {
    setDefaultAgentIds((current) => {
      const next = checked
        ? Array.from(new Set([...current, agentId]))
        : current.filter((value) => value !== agentId);
      return next;
    });
    if (checked) {
      setAllowedAgentIds((current) => Array.from(new Set([...current, agentId])));
    }
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (readOnly) return;
    const effectiveScope = scope === 'user' ? 'user' : scopeType;
    const payload: SkillCreatePayload = {
      name,
      summary,
      content,
      scope_type: effectiveScope,
      workspace_id: effectiveScope === 'workspace' ? workspaceId : undefined,
      is_public: scope === 'admin' ? isPublic : false,
    };
    onSave({
      skill: payload,
      allowedAgentIds,
      defaultAgentIds,
    });
  };

  const inputClass =
    'w-full h-10 rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] px-3 text-[13px] text-[var(--alias-text---icons-primary)] placeholder:text-[var(--alias-text---icons-tertiary)] focus:outline-none focus:ring-1 focus:ring-[var(--alias-border-focus)] disabled:opacity-60';

  return (
    <form
      onSubmit={handleSubmit}
      className="flex min-h-full flex-col gap-4 xl:grid xl:grid-cols-[360px_minmax(0,1fr)] xl:items-start"
    >
      <div className="space-y-4 xl:sticky xl:top-0">
        {readOnly ? (
          <div className="flex items-center gap-2 rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] px-3 py-2 text-[12px] text-[var(--alias-text---icons-secondary)]">
            <Lock className="size-3.5" />
            This is a default skill managed by your admin. You can preview it but cannot edit it.
          </div>
        ) : null}
        <section className="rounded-[12px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] p-4 space-y-4">
          <div>
            <label className="block text-[12px] font-medium text-[var(--alias-text---icons-secondary)] mb-1">Name</label>
            <input className={inputClass} value={name} disabled={readOnly} onChange={(e) => setName(e.target.value)} placeholder="Skill name" required />
          </div>
          <div>
            <label className="block text-[12px] font-medium text-[var(--alias-text---icons-secondary)] mb-1">Summary</label>
            <input className={inputClass} value={summary} disabled={readOnly} onChange={(e) => setSummary(e.target.value)} placeholder="Chat description" />
          </div>
          {scope === 'admin' ? (
            <>
              <div>
                <label className="block text-[12px] font-medium text-[var(--alias-text---icons-secondary)] mb-1">Scope</label>
                <select
                  className={inputClass}
                  value={scopeType}
                  disabled={readOnly}
                  onChange={(e) => setScopeType(e.target.value as 'global' | 'workspace' | 'user')}
                >
                  <option value="global">Global</option>
                  <option value="workspace">Workspace</option>
                  <option value="user">User</option>
                </select>
              </div>
              <div className="flex items-center gap-2">
                <input
                  type="checkbox"
                  id="skill-public"
                  checked={isPublic}
                  disabled={readOnly}
                  onChange={(e) => setIsPublic(e.target.checked)}
                  className="rounded border-[var(--alias-border-subtle)]"
                />
                <label htmlFor="skill-public" className="text-[13px] text-[var(--alias-text---icons-secondary)]">
                  Public
                </label>
              </div>
            </>
          ) : (
            <p className="text-[12px] text-[var(--alias-text---icons-tertiary)]">
              Your skills are private to your account and only available to the agents you invoke.
            </p>
          )}
        </section>

        {scope === 'admin' ? (
          <section className="rounded-[12px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] p-4 space-y-3">
            <div>
              <label className="block text-[12px] font-medium text-[var(--alias-text---icons-secondary)] mb-1">Allowed Agents</label>
              <p className="text-[12px] text-[var(--alias-text---icons-tertiary)]">
                Leave all unchecked to keep the skill visible to every agent. Select agents here to scope the skill.
              </p>
            </div>
            <div className="space-y-2 max-h-[320px] overflow-y-auto pr-1 themed-scrollbar">
              {availableAgents.length === 0 ? (
                <p className="text-[12px] text-[var(--alias-text---icons-tertiary)]">Loading agents...</p>
              ) : (
                availableAgents.map((agent) => {
                  const isAllowed = allowedAgentIds.includes(agent.agent_id);
                  const isDefault = defaultAgentIds.includes(agent.agent_id);
                  return (
                    <div key={agent.agent_id} className="flex items-start justify-between gap-3 rounded-[10px] border border-[var(--alias-border-subtle)] px-3 py-2">
                      <div className="min-w-0">
                        <div className="text-[13px] font-medium text-[var(--alias-text---icons-primary)]">{agent.display_name}</div>
                        <div className="text-[11px] text-[var(--alias-text---icons-tertiary)] font-mono">{agent.agent_id}</div>
                      </div>
                      <div className="flex items-center gap-4 shrink-0">
                        <label className="flex items-center gap-2 text-[12px] text-[var(--alias-text---icons-secondary)]">
                          <input
                            type="checkbox"
                            checked={isAllowed}
                            disabled={readOnly}
                            onChange={(e) => toggleAllowedAgent(agent.agent_id, e.target.checked)}
                            className="rounded border-[var(--alias-border-subtle)]"
                          />
                          Allow
                        </label>
                        <label className="flex items-center gap-2 text-[12px] text-[var(--alias-text---icons-secondary)]">
                          <input
                            type="checkbox"
                            checked={isDefault}
                            disabled={readOnly}
                            onChange={(e) => toggleDefaultAgent(agent.agent_id, e.target.checked)}
                            className="rounded border-[var(--alias-border-subtle)]"
                          />
                          Default
                        </label>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </section>
        ) : null}

        {!readOnly ? (
          <div className="sticky bottom-0 z-10 -mx-1 mt-2 flex items-center gap-2 rounded-[12px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] px-1 py-1 shadow-[0_-8px_24px_rgba(15,23,42,0.08)]">
            <button
              type="submit"
              disabled={saving || !name.trim() || !content.trim()}
              className="inline-flex items-center gap-2 rounded-[10px] bg-[var(--alias-fill-info-solid)] px-5 py-2.5 text-[13px] font-semibold text-[var(--alias-text---icons-onfill)] shadow-sm ring-1 ring-[var(--alias-border-focus)] transition-all hover:bg-[var(--alias-fill-info-solidhover)] disabled:cursor-not-allowed disabled:opacity-50"
            >
              {initial ? <Check className="size-4" /> : <Plus className="size-4" />}
              {saving ? 'Saving...' : initial ? 'Update Skill' : 'Create Skill'}
            </button>
            <button
              type="button"
              onClick={onCancel}
              className="px-4 py-2 rounded-[10px] border border-[var(--alias-border-subtle)] text-[13px] text-[var(--alias-text---icons-secondary)] hover:bg-[var(--alias-surface-subtle)] transition-colors"
            >
              Cancel
            </button>
          </div>
        ) : (
          <div className="sticky bottom-0 z-10 -mx-1 mt-2 flex items-center gap-2 rounded-[12px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] px-1 py-1">
            <button
              type="button"
              onClick={onCancel}
              className="px-4 py-2 rounded-[10px] border border-[var(--alias-border-subtle)] text-[13px] text-[var(--alias-text---icons-secondary)] hover:bg-[var(--alias-surface-subtle)] transition-colors"
            >
              Close
            </button>
          </div>
        )}
      </div>

      <section className="min-w-0 rounded-[12px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] p-4">
        <div className="mb-3 flex items-center justify-between gap-3">
          <div>
            <label className="block text-[12px] font-medium text-[var(--alias-text---icons-secondary)] mb-1">Content</label>
            <p className="text-[12px] text-[var(--alias-text---icons-tertiary)]">
              Skill instructions are sent exactly as written to the browser/session flow.
            </p>
          </div>
          <div className="flex items-center gap-3">
            <div className="inline-flex rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] p-1">
              <button
                type="button"
                onClick={() => setContentViewMode('preview')}
                className={`rounded-[8px] px-3 py-1.5 text-[12px] transition-colors ${
                  contentViewMode === 'preview'
                    ? 'bg-[var(--alias-fill-info-soft)] text-[var(--alias-border-focus)]'
                    : 'text-[var(--alias-text---icons-secondary)] hover:bg-[var(--alias-surface-subtle)]'
                }`}
              >
                Preview
              </button>
              {!readOnly ? (
                <button
                  type="button"
                  onClick={() => setContentViewMode('edit')}
                  className={`rounded-[8px] px-3 py-1.5 text-[12px] transition-colors ${
                    contentViewMode === 'edit'
                      ? 'bg-[var(--alias-fill-info-soft)] text-[var(--alias-border-focus)]'
                      : 'text-[var(--alias-text---icons-secondary)] hover:bg-[var(--alias-surface-subtle)]'
                  }`}
                >
                  Edit
                </button>
              ) : null}
            </div>
            <span className="shrink-0 text-[11px] text-[var(--alias-text---icons-tertiary)] font-mono">
              {content.length} chars
            </span>
          </div>
        </div>
        {contentViewMode === 'preview' || readOnly ? (
          <div className="rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] px-4 py-4 text-[13px] leading-6 text-[var(--alias-text---icons-primary)]">
            <MarkdownPreview
              content={content}
              emptyState="Content preview will appear here."
              emptyClassName="flex min-h-[72vh] items-center justify-center text-center text-[13px] text-[var(--alias-text---icons-tertiary)]"
            />
          </div>
        ) : (
          <textarea
            className="w-full rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] px-3 py-3 text-[13px] leading-6 text-[var(--alias-text---icons-primary)] placeholder:text-[var(--alias-text---icons-tertiary)] focus:outline-none focus:ring-1 focus:ring-[var(--alias-border-focus)] font-mono min-h-[60vh] xl:min-h-[72vh] resize-y"
            value={content}
            onChange={(e) => setContent(e.target.value)}
            placeholder="Skill content (markdown / instructions)"
            spellCheck={false}
            required
          />
        )}
      </section>
    </form>
  );
}

function SkillListItem({
  skill,
  isSelected,
  onEdit,
  onDelete,
  confirmDelete,
  setConfirmDelete,
  isDefault,
}: {
  skill: SkillItem;
  isSelected: boolean;
  onEdit: (skillId: string) => void;
  onDelete: (skillId: string) => void;
  confirmDelete: string | null;
  setConfirmDelete: (skillId: string | null) => void;
  isDefault: boolean;
}) {
  const assignmentSummary = [];
  if (skill.allowed_agent_ids.length > 0) {
    assignmentSummary.push(`${skill.allowed_agent_ids.length} allowed`);
  }
  if (skill.default_agent_ids.length > 0) {
    assignmentSummary.push(`${skill.default_agent_ids.length} default`);
  }

  return (
    <div
      role="button"
      tabIndex={0}
      onClick={() => onEdit(skill.skill_id)}
      onKeyDown={(event) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          onEdit(skill.skill_id);
        }
      }}
      className={`w-full cursor-pointer rounded-[10px] border px-2.5 py-2 text-left transition-colors ${
        isSelected
          ? 'border-[var(--alias-border-focus)] bg-[var(--alias-fill-info-soft)]'
          : 'border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] hover:bg-[var(--alias-surface-subtle)]'
      }`}
    >
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            <span className="truncate text-[12px] font-medium text-[var(--alias-text---icons-primary)]">{skill.name}</span>
            <span className={`inline-flex items-center rounded-full px-1.5 py-0.5 text-[10px] font-medium ${SCOPE_COLORS[skill.scope_type] || ''}`}>
              {skill.scope_type}
            </span>
            {isDefault ? (
              <span className="inline-flex items-center gap-1 rounded-full bg-[var(--alias-surface-subtle)] px-1.5 py-0.5 text-[10px] font-medium text-[var(--alias-text---icons-tertiary)]">
                <Lock className="size-2.5" /> Default
              </span>
            ) : null}
          </div>
          {skill.summary && (
            <p className="mt-0.5 line-clamp-1 text-[11px] text-[var(--alias-text---icons-secondary)]">{skill.summary}</p>
          )}
          {assignmentSummary.length > 0 && (
            <div className="mt-1 flex items-center gap-2 overflow-hidden text-[10px] text-[var(--alias-text---icons-tertiary)]">
              <span className="truncate">{assignmentSummary.join(' • ')}</span>
            </div>
          )}
        </div>
        <div className="flex items-center gap-1 shrink-0">
          <div
            onClick={(event) => event.stopPropagation()}
            onMouseDown={(event) => event.stopPropagation()}
            className="flex items-center gap-1"
          >
            <span className="rounded-md p-1 text-[var(--alias-text---icons-secondary)]">
              <Pencil className="size-3.5" />
            </span>
            {isDefault ? null : confirmDelete === skill.skill_id ? (
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  onClick={() => onDelete(skill.skill_id)}
                  className="rounded-md bg-[var(--alias-fill-error-solid)] px-2 py-1 text-[10px] font-medium text-[var(--alias-text---icons-onfill)] hover:bg-[var(--alias-fill-error-solidactive)]"
                >
                  Confirm
                </button>
                <button
                  type="button"
                  onClick={() => setConfirmDelete(null)}
                  className="rounded-md border border-[var(--alias-border-subtle)] px-2 py-1 text-[10px] hover:bg-[var(--alias-surface-subtle)]"
                >
                  Cancel
                </button>
              </div>
            ) : (
              <button
                type="button"
                onClick={() => setConfirmDelete(skill.skill_id)}
                className="rounded-md p-1 text-[var(--alias-text---icons-errorcont)] transition-colors hover:bg-[var(--alias-surface-error)]"
                title="Deactivate"
              >
                <Trash2 className="size-3.5" />
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

export function SkillEditorPane({
  mode,
  selectedSkill,
  availableAgents,
  workspaceId,
  saving,
  onSave,
  onCancel,
  onBack,
  scope = 'admin',
  readOnly = false,
}: {
  mode: EditorMode;
  selectedSkill: SkillDetail | null;
  availableAgents: AdminAgentMetadata[];
  workspaceId: string;
  saving: boolean;
  onSave: (payload: SkillFormPayload) => void;
  onCancel: () => void;
  onBack: () => void;
  scope?: SkillManagerScope;
  readOnly?: boolean;
}) {
  if (mode === 'list') {
    return (
      <div className="flex h-full items-center justify-center rounded-[14px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] px-6 text-center">
        <div>
          <h2 className="text-[18px] font-medium text-[var(--alias-text---icons-primary)]">
            Select a skill
          </h2>
          <p className="mt-2 text-[13px] text-[var(--alias-text---icons-secondary)]">
            Choose a skill from the list to edit its metadata, assignments, and full instruction content.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="flex h-full min-h-0 flex-col rounded-[14px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)]">
      <div className="shrink-0 border-b border-[var(--alias-border-subtle)] px-4 py-4 md:px-5">
        <div className="flex items-start gap-3">
          <button
            type="button"
            onClick={onBack}
            className="rounded-[10px] border border-[var(--alias-border-subtle)] p-2 text-[var(--alias-text---icons-secondary)] hover:bg-[var(--alias-surface-subtle)] transition-colors lg:hidden"
            aria-label="Back to skills list"
          >
            <ArrowLeft className="size-4" />
          </button>
          <div className="min-w-0">
            <h2 className="text-[16px] font-medium text-[var(--alias-text---icons-primary)]">
              {mode === 'create' ? 'Create New Skill' : `Edit: ${selectedSkill?.name ?? 'Skill'}`}
            </h2>
            <p className="mt-1 text-[13px] text-[var(--alias-text---icons-secondary)]">
              {mode === 'create'
                ? 'Create a new reusable skill and assign it to the right agents.'
                : readOnly
                  ? 'Preview a default skill managed by your admin.'
                  : 'Update metadata, agent assignment, and the full skill instructions.'}
            </p>
          </div>
        </div>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto themed-scrollbar p-4 md:p-5">
        <SkillForm
          initial={mode === 'edit' ? selectedSkill : null}
          workspaceId={workspaceId}
          availableAgents={availableAgents}
          onSave={onSave}
          onCancel={onCancel}
          saving={saving}
          scope={scope}
          readOnly={readOnly}
        />
      </div>
    </div>
  );
}

export function SkillManager({ scope = 'admin' }: { scope?: SkillManagerScope }) {
  const { workspaceId: authWorkspaceId, userId: currentUserId } = useAuthStore();
  const [canCreateSkill, setCanCreateSkill] = useState(scope === 'user');
  const [rbacWorkspaceId, setRbacWorkspaceId] = useState<string | null>(null);
  const [workspaceFilter, setWorkspaceFilter] = useState('');
  const [skills, setSkills] = useState<SkillItem[]>([]);
  const [availableAgents, setAvailableAgents] = useState<AdminAgentMetadata[]>([]);
  const [totalCount, setTotalCount] = useState(0);
  const [page, setPage] = useState(1);
  const pageSize = 20;
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [scopeFilter, setScopeFilter] = useState<ScopeFilter>('');
  const [activeFilter, setActiveFilter] = useState<ActiveFilter>('true');

  const [mode, setMode] = useState<EditorMode>('list');
  const [selectedSkill, setSelectedSkill] = useState<SkillDetail | null>(null);
  const [saving, setSaving] = useState(false);
  const [editorLoading, setEditorLoading] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null);

  const effectiveWriteWorkspace =
    workspaceFilter || rbacWorkspaceId || authWorkspaceId || '';
  const totalPages = Math.max(1, Math.ceil(totalCount / pageSize));

  const api = SKILL_LIST_API[scope];

  const isDefaultSkill = useCallback(
    (skill: Pick<SkillItem, 'scope_type' | 'user_id'> & { is_public?: boolean; created_by?: string | null; meta?: Record<string, unknown> }) => {
      if (scope !== 'user') return false;
      if (skill.scope_type !== 'global') return skill.user_id !== currentUserId;
      const metaPublic = Boolean(
        (skill.meta as Record<string, unknown> | undefined)?.is_public ?? skill.is_public,
      );
      return metaPublic;
    },
    [scope, currentUserId],
  );

  const fetchAgents = useCallback(async () => {
    if (scope !== 'admin') return;
    try {
      const result = await listAdminAgents();
      const sortedAgents = [...result.agents].sort((left, right) => {
        if (left.agent_id === 'browser_agent') return -1;
        if (right.agent_id === 'browser_agent') return 1;
        return left.display_name.localeCompare(right.display_name);
      });
      setAvailableAgents(sortedAgents);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load agents');
    }
  }, [scope]);

  const fetchSkills = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const result = await api.list({
        page,
        page_size: pageSize,
        scope_type: scopeFilter || undefined,
        workspace_id: scope === 'admin' ? (workspaceFilter || undefined) : undefined,
        is_active: activeFilter === '' ? undefined : activeFilter === 'true',
        include_defaults: scope === 'user' ? true : undefined,
      });
      setSkills(result.data);
      setTotalCount(result.total_count);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load skills');
    } finally {
      setLoading(false);
    }
  }, [api, workspaceFilter, page, scopeFilter, activeFilter, scope]);

  useEffect(() => {
    fetchSkills();
  }, [fetchSkills]);

  useEffect(() => {
    fetchAgents();
  }, [fetchAgents]);

  useEffect(() => {
    if (scope === 'user') {
      setCanCreateSkill(true);
      return;
    }
    let cancelled = false;
    (async () => {
      try {
        const rbac = await fetchMeRbac({ includeWorkspaceHeader: false });
        if (!cancelled) {
          setCanCreateSkill(rbac.permissions.includes('skill:create'));
          setRbacWorkspaceId(rbac.workspace_id);
        }
      } catch {
        if (!cancelled) {
          setCanCreateSkill(false);
          setRbacWorkspaceId(null);
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [scope]);

  const syncSkillAssignments = useCallback(async (
    skillId: string,
    allowedAgentIds: string[],
    defaultAgentIds: string[],
    previousSkill?: SkillDetail | null,
  ) => {
    if (scope !== 'admin') return;
    const normalizedAllowedAgentIds = Array.from(
      new Set(allowedAgentIds.map((value) => value.trim()).filter(Boolean)),
    );
    const normalizedDefaultAgentIds = Array.from(
      new Set(
        defaultAgentIds
          .map((value) => value.trim())
          .filter((value) => normalizedAllowedAgentIds.includes(value)),
      ),
    );
    const previousAllowedAgentIds = previousSkill?.allowed_agent_ids ?? [];
    const previousDefaultAgentIds = previousSkill?.default_agent_ids ?? [];
    const agentIdsToSync = Array.from(
      new Set([
        ...normalizedAllowedAgentIds,
        ...normalizedDefaultAgentIds,
        ...previousAllowedAgentIds,
        ...previousDefaultAgentIds,
      ]),
    );

    for (const agentId of agentIdsToSync) {
      if (!normalizedAllowedAgentIds.includes(agentId)) {
        await removeSkillAssignmentsForAgent(agentId, skillId);
        continue;
      }
      if (normalizedDefaultAgentIds.includes(agentId)) {
        await allowSkillForAgent(agentId, skillId, { source: 'admin_skills_page' });
        await assignDefaultSkillToAgent(agentId, skillId, { source: 'admin_skills_page' });
        continue;
      }
      await removeSkillAssignmentsForAgent(agentId, skillId);
      await allowSkillForAgent(agentId, skillId, { source: 'admin_skills_page' });
    }
  }, [scope]);

  const handleCreate = async (payload: SkillFormPayload) => {
    setSaving(true);
    try {
      const createPayload: SkillCreatePayload =
        scope === 'user'
          ? { ...payload.skill, scope_type: 'user', is_public: false } as SkillCreatePayload
          : payload.skill as SkillCreatePayload;
      const createdSkill = await createSkill(createPayload);
      await syncSkillAssignments(
        createdSkill.skill_id,
        payload.allowedAgentIds,
        payload.defaultAgentIds,
        null,
      );
      const detail = await getSkill(createdSkill.skill_id);
      setSelectedSkill(detail);
      setMode('edit');
      await fetchSkills();
      await fetchAgents();
      triggerAgentPlaygroundRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create skill');
    } finally {
      setSaving(false);
    }
  };

  const handleEdit = async (skillId: string) => {
    setEditorLoading(true);
    try {
      const detail = await getSkill(skillId);
      setSelectedSkill(detail);
      setMode('edit');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load skill');
    } finally {
      setEditorLoading(false);
    }
  };

  const handleUpdate = async (payload: SkillFormPayload) => {
    if (!selectedSkill) return;
    setSaving(true);
    try {
      const updatePayload: SkillUpdatePayload =
        scope === 'user'
          ? {
              name: (payload.skill as SkillUpdatePayload).name,
              summary: (payload.skill as SkillUpdatePayload).summary,
              content: (payload.skill as SkillUpdatePayload).content,
            }
          : (payload.skill as SkillUpdatePayload);
      await updateSkill(selectedSkill.skill_id, updatePayload);
      await syncSkillAssignments(
        selectedSkill.skill_id,
        payload.allowedAgentIds,
        payload.defaultAgentIds,
        selectedSkill,
      );
      const detail = await getSkill(selectedSkill.skill_id);
      setSelectedSkill(detail);
      setMode('edit');
      await fetchSkills();
      await fetchAgents();
      triggerAgentPlaygroundRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update skill');
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (skillId: string) => {
    try {
      await deleteSkill(skillId);
      setConfirmDelete(null);
      if (selectedSkill?.skill_id === skillId) {
        setSelectedSkill(null);
        setMode('list');
      }
      await fetchSkills();
      await fetchAgents();
      triggerAgentPlaygroundRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to delete skill');
    }
  };

  const inputClass =
    'h-10 rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] px-3 text-[13px] text-[var(--alias-text---icons-primary)] focus:outline-none focus:ring-1 focus:ring-[var(--alias-border-focus)]';

  const handleCloseEditor = () => {
    setMode('list');
    setSelectedSkill(null);
  };

  const selectedSkillId = mode === 'edit' ? selectedSkill?.skill_id ?? null : null;
  const selectedIsDefault = useMemo(
    () => (selectedSkill ? isDefaultSkill(selectedSkill) : false),
    [selectedSkill, isDefaultSkill],
  );
  const readOnly = mode === 'edit' && selectedIsDefault;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="shrink-0 px-6 py-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h1 className="text-[22px] font-semibold tracking-tight text-[var(--alias-text---icons-primary)]">Skills</h1>
            <p className="mt-0.5 text-[12px] text-[var(--alias-text---icons-secondary)]">
              {scope === 'user'
                ? 'Your private skills are only visible to you. Default skills are shown as read-only.'
                : 'Manage agent skills and edit their full instruction content with a dedicated side pane.'}
            </p>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <button
              onClick={fetchSkills}
              className="inline-flex h-9 items-center justify-center rounded-[10px] border border-[var(--alias-border-subtle)] px-3 hover:bg-[var(--alias-surface-subtle)] transition-colors"
              title="Refresh"
            >
              <RefreshCcw className={`size-3.5 text-[var(--alias-text---icons-secondary)] ${loading ? 'animate-spin' : ''}`} />
            </button>
            {canCreateSkill && (
              <button
                onClick={() => {
                  setSelectedSkill(null);
                  setMode('create');
                }}
                className="flex h-9 items-center gap-1.5 rounded-[10px] bg-[var(--alias-fill-info-solid)] px-3 text-[12px] font-medium text-[var(--alias-text---icons-onfill)] transition-colors hover:bg-[var(--alias-fill-info-solidhover)]"
              >
                <Plus className="size-3.5" />
                New Skill
              </button>
            )}
          </div>
        </div>
      </div>

      {error && (
        <div className="shrink-0 px-6 pb-4">
          <div className="rounded-[10px] border border-[var(--alias-border-error)] bg-[var(--alias-surface-error)] px-4 py-3 text-[13px] text-[var(--alias-text---icons-errorcont)] flex items-center justify-between">
            <span>{error}</span>
            <button onClick={() => setError(null)}><X className="size-4" /></button>
          </div>
        </div>
      )}

      <div className="min-h-0 flex-1 overflow-hidden px-6 pb-6">
        <div className="flex h-full min-h-0 flex-col gap-4 lg:flex-row">
          <div
            className={`flex min-h-0 flex-col overflow-hidden rounded-[14px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] lg:w-[390px] lg:shrink-0 ${
              mode === 'list' ? 'flex' : 'hidden lg:flex'
            }`}
          >
            <div className="shrink-0 border-b border-[var(--alias-border-subtle)] p-2.5">
              <div className="flex items-center gap-1.5">
                {scope === 'admin' ? (
                  <input
                    type="text"
                    className={`${inputClass} h-8 min-w-0 flex-1 px-2.5 text-[11px]`}
                    placeholder="Workspace"
                    value={workspaceFilter}
                    onChange={(e) => { setWorkspaceFilter(e.target.value); setPage(1); }}
                  />
                ) : null}
                <select className={`${inputClass} h-8 w-[96px] px-2 text-[11px] ${scope === 'user' ? 'flex-1' : ''}`} value={scopeFilter} onChange={(e) => { setScopeFilter(e.target.value as ScopeFilter); setPage(1); }}>
                  <option value="">All Scopes</option>
                  <option value="global">{scope === 'user' ? 'Defaults' : 'Global'}</option>
                  {scope === 'admin' ? <option value="workspace">Workspace</option> : null}
                  <option value="user">{scope === 'user' ? 'Mine' : 'User'}</option>
                </select>
                <select className={`${inputClass} h-8 w-[76px] px-2 text-[11px]`} value={activeFilter} onChange={(e) => { setActiveFilter(e.target.value as ActiveFilter); setPage(1); }}>
                  <option value="true">Active</option>
                  <option value="false">Inactive</option>
                  <option value="">All</option>
                </select>
                <span className="inline-flex h-8 shrink-0 items-center rounded-[8px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] px-2 text-[11px] text-[var(--alias-text---icons-tertiary)]">
                  {totalCount}
                </span>
              </div>
            </div>

            <div className="min-h-0 flex-1 overflow-y-auto themed-scrollbar p-1.5">
              {loading && skills.length === 0 ? (
                <div className="flex items-center justify-center py-12 text-[var(--alias-text---icons-tertiary)]">
                  <RefreshCcw className="size-5 animate-spin" />
                </div>
              ) : skills.length === 0 ? (
                <p className="text-center py-12 text-[14px] text-[var(--alias-text---icons-tertiary)]">No skills found.</p>
              ) : (
                <div className="space-y-1.5">
                  {skills.map((skill) => (
                    <SkillListItem
                      key={skill.skill_id}
                      skill={skill}
                      isSelected={selectedSkillId === skill.skill_id}
                      onEdit={handleEdit}
                      onDelete={handleDelete}
                      confirmDelete={confirmDelete}
                      setConfirmDelete={setConfirmDelete}
                      isDefault={isDefaultSkill(skill)}
                    />
                  ))}
                </div>
              )}

              {totalPages > 1 && (
                <div className="flex items-center justify-between px-2 pt-3 pb-1">
                  <button
                    onClick={() => setPage((p) => Math.max(1, p - 1))}
                    disabled={page <= 1}
                    className="flex items-center gap-1 px-3 py-1.5 rounded-[10px] border border-[var(--alias-border-subtle)] text-[13px] disabled:opacity-40 hover:bg-[var(--alias-surface-subtle)] transition-colors"
                  >
                    <ChevronLeft className="size-4" /> Prev
                  </button>
                  <span className="text-[12px] text-[var(--alias-text---icons-tertiary)]">
                    Page {page} of {totalPages}
                  </span>
                  <button
                    onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                    disabled={page >= totalPages}
                    className="flex items-center gap-1 px-3 py-1.5 rounded-[10px] border border-[var(--alias-border-subtle)] text-[13px] disabled:opacity-40 hover:bg-[var(--alias-surface-subtle)] transition-colors"
                  >
                    Next <ChevronRight className="size-4" />
                  </button>
                </div>
              )}
            </div>
          </div>

          <div
            className={`min-h-0 flex-1 ${
              mode !== 'list' ? 'flex flex-col' : 'hidden lg:flex lg:flex-col'
            }`}
          >
            {editorLoading ? (
              <div className="flex h-full items-center justify-center rounded-[14px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] px-6 text-center">
                <div className="text-[13px] text-[var(--alias-text---icons-secondary)]">
                  Loading skill editor...
                </div>
              </div>
            ) : (
              <SkillEditorPane
                key={mode === 'edit' ? selectedSkill?.skill_id ?? 'edit-empty' : mode}
                mode={mode}
                selectedSkill={selectedSkill}
                availableAgents={availableAgents}
                workspaceId={effectiveWriteWorkspace}
                saving={saving}
                onSave={mode === 'create' ? handleCreate : handleUpdate}
                onCancel={handleCloseEditor}
                onBack={handleCloseEditor}
                scope={scope}
                readOnly={readOnly}
              />
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

export default SkillManager;
