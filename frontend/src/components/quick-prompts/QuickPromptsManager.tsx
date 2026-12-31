import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import { Check, ChevronLeft, ChevronRight, Pencil, Plus, RefreshCcw, Trash2, X } from 'lucide-react';

import {
  createAdminQuickPrompt,
  deleteAdminQuickPrompt,
  listAdminQuickPrompts,
  updateAdminQuickPrompt,
  type QuickPromptCreatePayload,
  type QuickPromptItem,
  type QuickPromptUpdatePayload,
} from '../../api/admin';
import {
  createQuickPrompt,
  deleteQuickPrompt,
  listQuickPrompts,
  updateQuickPrompt,
} from '../../api/quickPrompts';

type ManagerMode = 'admin' | 'settings';
type EditorMode = 'list' | 'create' | 'edit';
type ActiveFilter = 'true' | 'false' | '';

const inputClass =
  'w-full h-10 rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] px-3 text-[13px] text-[var(--alias-text---icons-primary)] placeholder:text-[var(--alias-text---icons-tertiary)] focus:outline-none focus:ring-1 focus:ring-[var(--alias-border-focus)]';

function Pagination({
  page,
  totalPages,
  setPage,
}: {
  page: number;
  totalPages: number;
  setPage: (fn: (page: number) => number) => void;
}) {
  if (totalPages <= 1) return null;
  return (
    <div className="flex items-center justify-between pt-3">
      <button
        type="button"
        onClick={() => setPage((current) => Math.max(1, current - 1))}
        disabled={page <= 1}
        className="flex items-center gap-1 rounded-[10px] border border-[var(--alias-border-subtle)] px-3 py-1.5 text-[13px] transition-colors hover:bg-[var(--alias-surface-subtle)] disabled:opacity-40"
      >
        <ChevronLeft className="size-4" /> Prev
      </button>
      <span className="text-[12px] text-[var(--alias-text---icons-tertiary)]">
        Page {page} of {totalPages}
      </span>
      <button
        type="button"
        onClick={() => setPage((current) => Math.min(totalPages, current + 1))}
        disabled={page >= totalPages}
        className="flex items-center gap-1 rounded-[10px] border border-[var(--alias-border-subtle)] px-3 py-1.5 text-[13px] transition-colors hover:bg-[var(--alias-surface-subtle)] disabled:opacity-40"
      >
        Next <ChevronRight className="size-4" />
      </button>
    </div>
  );
}

function QuickPromptForm({
  initial,
  saving,
  submitLabel,
  onSave,
  onCancel,
}: {
  initial?: QuickPromptItem | null;
  saving: boolean;
  submitLabel: string;
  onSave: (payload: QuickPromptCreatePayload | QuickPromptUpdatePayload) => void;
  onCancel: () => void;
}) {
  const [title, setTitle] = useState(initial?.title ?? '');
  const [text, setText] = useState(initial?.text ?? '');
  const [sortOrder, setSortOrder] = useState(String(initial?.sort_order ?? 0));
  const [isActive, setIsActive] = useState(initial?.is_active ?? true);
  const [showInEmptyChat, setShowInEmptyChat] = useState(initial?.show_in_empty_chat ?? true);

  useEffect(() => {
    setTitle(initial?.title ?? '');
    setText(initial?.text ?? '');
    setSortOrder(String(initial?.sort_order ?? 0));
    setIsActive(initial?.is_active ?? true);
    setShowInEmptyChat(initial?.show_in_empty_chat ?? true);
  }, [initial]);

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    const payload = {
      title,
      text,
      icon: null,
      sort_order: Number(sortOrder || 0),
      show_in_empty_chat: showInEmptyChat,
      ...(initial ? { is_active: isActive } : {}),
    };
    onSave(payload);
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div className="space-y-1.5">
        <label className="text-[12px] font-medium text-[var(--alias-text---icons-secondary)]">Title</label>
        <input
          className={inputClass}
          value={title}
          onChange={(event) => setTitle(event.target.value)}
          placeholder="Shown in the prompt template chip"
          required
        />
      </div>

      <div className="space-y-1.5">
        <label className="text-[12px] font-medium text-[var(--alias-text---icons-secondary)]">Prompt Text</label>
        <textarea
          className={`${inputClass} !h-auto min-h-[180px] resize-y py-3`}
          value={text}
          onChange={(event) => setText(event.target.value)}
          placeholder="Pasted into the composer when clicked"
          required
        />
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <div className="space-y-1.5">
          <label className="text-[12px] font-medium text-[var(--alias-text---icons-secondary)]">Sort Order</label>
          <input
            type="number"
            min={0}
            max={9999}
            className={inputClass}
            value={sortOrder}
            onChange={(event) => setSortOrder(event.target.value)}
          />
        </div>
        {initial && (
          <label className="flex items-center gap-2 self-end pb-2 text-[13px] text-[var(--alias-text---icons-secondary)]">
            <input
              type="checkbox"
              checked={isActive}
              onChange={(event) => setIsActive(event.target.checked)}
              className="rounded border-[var(--alias-border-subtle)]"
            />
            Active
          </label>
        )}
      </div>

      <label className="flex items-center gap-2 text-[13px] text-[var(--alias-text---icons-secondary)]">
        <input
          type="checkbox"
          checked={showInEmptyChat}
          onChange={(event) => setShowInEmptyChat(event.target.checked)}
          className="rounded border-[var(--alias-border-subtle)]"
        />
        Show in empty chat
      </label>

      <div className="flex items-center gap-2">
        <button
          type="submit"
          disabled={saving || !title.trim() || !text.trim()}
          className="inline-flex items-center gap-2 rounded-[10px] bg-[var(--alias-fill-info-solid)] px-4 py-2 text-[13px] font-medium text-[var(--alias-text---icons-onfill)] transition-colors hover:bg-[var(--alias-fill-info-solidhover)] disabled:opacity-50"
        >
          {initial ? <Check className="size-4" /> : <Plus className="size-4" />}
          {saving ? 'Saving...' : submitLabel}
        </button>
        <button
          type="button"
          onClick={onCancel}
          className="rounded-[10px] border border-[var(--alias-border-subtle)] px-4 py-2 text-[13px] text-[var(--alias-text---icons-secondary)] transition-colors hover:bg-[var(--alias-surface-subtle)]"
        >
          Cancel
        </button>
      </div>
    </form>
  );
}

export function QuickPromptListItem({
  prompt,
  isSelected,
  confirmDelete,
  mode,
  onEdit,
  onUse,
  onDelete,
  setConfirmDelete,
}: {
  prompt: QuickPromptItem;
  isSelected: boolean;
  confirmDelete: string | null;
  mode: ManagerMode;
  onEdit: (prompt: QuickPromptItem) => void;
  onUse?: (prompt: QuickPromptItem) => void;
  onDelete: (promptId: string) => void;
  setConfirmDelete: (promptId: string | null) => void;
}) {
  return (
    <div
      role="button"
      tabIndex={0}
      onClick={() => onEdit(prompt)}
      onKeyDown={(event) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          onEdit(prompt);
        }
      }}
      className={`w-full cursor-pointer rounded-[10px] border px-3 py-3 text-left transition-colors ${
        isSelected
          ? 'border-[var(--alias-border-focus)] bg-[var(--alias-fill-info-soft)]'
          : 'border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] hover:bg-[var(--alias-surface-subtle)]'
      }`}
    >
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <span className="truncate text-[13px] font-medium text-[var(--alias-text---icons-primary)]">
              {prompt.title}
            </span>
            <span className="rounded-full bg-[var(--alias-fill-neutral-neutral)] px-1.5 py-0.5 text-[10px] font-medium text-[var(--alias-text---icons-secondary)]">
              {prompt.scope_type}
            </span>
            {!prompt.is_active && (
              <span className="rounded-full bg-[var(--alias-surface-warning)] px-1.5 py-0.5 text-[10px] font-medium text-[var(--alias-text---icons-warningcont)]">
                inactive
              </span>
            )}
          </div>
          <p className="mt-1 line-clamp-2 whitespace-pre-wrap text-[12px] text-[var(--alias-text---icons-secondary)]">
            {prompt.text}
          </p>
        </div>
        <div
          className="flex shrink-0 items-center gap-1"
          onClick={(event) => event.stopPropagation()}
          onMouseDown={(event) => event.stopPropagation()}
        >
          {mode === 'settings' && onUse && (
            <button
              type="button"
              onClick={() => onUse(prompt)}
              className="rounded-md border border-[var(--alias-border-focus)] px-2.5 py-1 text-[10px] font-medium text-[var(--alias-border-focus)] transition-colors hover:bg-[var(--alias-fill-info-soft)]"
            >
              Use
            </button>
          )}
          <span className="rounded-md p-1 text-[var(--alias-text---icons-secondary)]">
            <Pencil className="size-3.5" />
          </span>
          {confirmDelete === prompt.quick_prompt_id ? (
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={() => onDelete(prompt.quick_prompt_id)}
                className="rounded-md bg-[var(--alias-fill-error-solid)] px-2 py-1 text-[10px] font-medium text-[var(--alias-text---icons-onfill)]"
              >
                Confirm
              </button>
              <button
                type="button"
                onClick={() => setConfirmDelete(null)}
                className="rounded-md border border-[var(--alias-border-subtle)] px-2 py-1 text-[10px]"
              >
                Cancel
              </button>
            </div>
          ) : (
            <button
              type="button"
              onClick={() => setConfirmDelete(prompt.quick_prompt_id)}
              className="rounded-md p-1 text-[var(--alias-text---icons-errorcont)] transition-colors hover:bg-[var(--alias-surface-error)]"
              title="Delete"
            >
              <Trash2 className="size-3.5" />
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

export function QuickPromptsEditorPane({
  mode,
  prompt,
  saving,
  managerMode,
  onSave,
  onCancel,
}: {
  mode: EditorMode;
  prompt: QuickPromptItem | null;
  saving: boolean;
  managerMode: ManagerMode;
  onSave: (payload: QuickPromptCreatePayload | QuickPromptUpdatePayload) => void;
  onCancel: () => void;
}) {
  if (mode === 'list') {
    return (
      <div className="flex min-h-[280px] items-center justify-center rounded-[14px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] px-6 text-center">
        <div>
          <h2 className="text-[18px] font-medium text-[var(--alias-text---icons-primary)]">
            Select a prompt template
          </h2>
          <p className="mt-2 text-[13px] text-[var(--alias-text---icons-secondary)]">
            {managerMode === 'admin'
              ? 'Choose a global sample to edit its pasted text and order.'
              : 'Choose one of your personal prompt samples to edit or deactivate it.'}
          </p>
        </div>
      </div>
    );
  }

  const isEditing = mode === 'edit';
  return (
    <div className="rounded-[14px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)]">
      <div className="border-b border-[var(--alias-border-subtle)] px-4 py-4 md:px-5">
        <h2 className="text-[16px] font-medium text-[var(--alias-text---icons-primary)]">
          {isEditing ? `Edit: ${prompt?.title ?? 'Prompt Template'}` : 'Create Prompt Template'}
        </h2>
        <p className="mt-1 text-[13px] text-[var(--alias-text---icons-secondary)]">
          {managerMode === 'admin'
            ? 'Global prompts appear for everyone on the empty chat screen.'
            : 'Personal prompts appear only for you in the empty chat screen.'}
        </p>
      </div>
      <div className="p-4 md:p-5">
        <QuickPromptForm
          key={isEditing ? prompt?.quick_prompt_id ?? 'edit-empty' : 'create'}
          initial={isEditing ? prompt : null}
          saving={saving}
          submitLabel={isEditing ? 'Update Prompt' : 'Create Prompt'}
          onSave={onSave}
          onCancel={onCancel}
        />
      </div>
    </div>
  );
}

export function QuickPromptsManager({
  mode,
  onUsePrompt,
}: {
  mode: ManagerMode;
  onUsePrompt?: (text: string) => void;
}) {
  const [prompts, setPrompts] = useState<QuickPromptItem[]>([]);
  const [totalCount, setTotalCount] = useState(0);
  const [page, setPage] = useState(1);
  const pageSize = mode === 'admin' ? 20 : 15;
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [activeFilter, setActiveFilter] = useState<ActiveFilter>('true');
  const [editorMode, setEditorMode] = useState<EditorMode>('list');
  const [selectedPrompt, setSelectedPrompt] = useState<QuickPromptItem | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null);

  const totalPages = Math.max(1, Math.ceil(totalCount / pageSize));

  const title = 'Prompt Templates';
  const subtitle = mode === 'admin'
    ? 'Manage the global prompt samples shown on empty chat.'
    : 'Manage your personal prompt samples for the empty chat screen.';

  const fetchPrompts = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const result = mode === 'admin'
        ? await listAdminQuickPrompts({
            page,
            page_size: pageSize,
            is_active: activeFilter === '' ? undefined : activeFilter === 'true',
          })
        : await listQuickPrompts({
            page,
            page_size: pageSize,
            is_active: activeFilter === '' ? undefined : activeFilter === 'true',
          });
      setPrompts(result.data);
      setTotalCount(result.total_count);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load prompt templates');
    } finally {
      setLoading(false);
    }
  }, [activeFilter, mode, page, pageSize]);

  useEffect(() => {
    void fetchPrompts();
  }, [fetchPrompts]);

  const handleCreate = async (payload: QuickPromptCreatePayload | QuickPromptUpdatePayload) => {
    setSaving(true);
    try {
      const created = mode === 'admin'
        ? await createAdminQuickPrompt(payload as QuickPromptCreatePayload)
        : await createQuickPrompt(payload as QuickPromptCreatePayload);
      setSelectedPrompt(created);
      setEditorMode('edit');
      await fetchPrompts();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create prompt template');
    } finally {
      setSaving(false);
    }
  };

  const handleUpdate = async (payload: QuickPromptCreatePayload | QuickPromptUpdatePayload) => {
    if (!selectedPrompt) return;
    setSaving(true);
    try {
      const updated = mode === 'admin'
        ? await updateAdminQuickPrompt(selectedPrompt.quick_prompt_id, payload as QuickPromptUpdatePayload)
        : await updateQuickPrompt(selectedPrompt.quick_prompt_id, payload as QuickPromptUpdatePayload);
      setSelectedPrompt(updated);
      setEditorMode('edit');
      await fetchPrompts();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update prompt template');
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (promptId: string) => {
    try {
      if (mode === 'admin') {
        await deleteAdminQuickPrompt(promptId);
      } else {
        await deleteQuickPrompt(promptId);
      }
      setConfirmDelete(null);
      if (selectedPrompt?.quick_prompt_id === promptId) {
        setSelectedPrompt(null);
        setEditorMode('list');
      }
      await fetchPrompts();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to delete prompt template');
    }
  };

  const selectedPromptId = useMemo(
    () => (editorMode === 'edit' ? selectedPrompt?.quick_prompt_id ?? null : null),
    [editorMode, selectedPrompt],
  );

  return (
    <div className="flex min-h-0 flex-col">
      <div className="shrink-0">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h1 className="text-[22px] font-semibold tracking-tight text-[var(--alias-text---icons-primary)]">
              {title}
            </h1>
            <p className="mt-0.5 text-[12px] text-[var(--alias-text---icons-secondary)]">
              {subtitle}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => void fetchPrompts()}
              className="inline-flex h-9 items-center justify-center rounded-[10px] border border-[var(--alias-border-subtle)] px-3 transition-colors hover:bg-[var(--alias-surface-subtle)]"
              title="Refresh"
            >
              <RefreshCcw className={`size-3.5 text-[var(--alias-text---icons-secondary)] ${loading ? 'animate-spin' : ''}`} />
            </button>
            <button
              type="button"
              onClick={() => {
                setSelectedPrompt(null);
                setEditorMode('create');
              }}
              className="inline-flex h-9 items-center gap-1.5 rounded-[10px] bg-[var(--alias-fill-info-solid)] px-3 text-[12px] font-medium text-[var(--alias-text---icons-onfill)] transition-colors hover:bg-[var(--alias-fill-info-solidhover)]"
            >
              <Plus className="size-3.5" />
              New Prompt
            </button>
          </div>
        </div>
      </div>

      {error && (
        <div className="mt-4 shrink-0 rounded-[10px] border border-[var(--alias-border-error)] bg-[var(--alias-surface-error)] px-4 py-3 text-[13px] text-[var(--alias-text---icons-errorcont)]">
          <div className="flex items-center justify-between gap-3">
            <span>{error}</span>
            <button type="button" onClick={() => setError(null)}>
              <X className="size-4" />
            </button>
          </div>
        </div>
      )}

      <div className="mt-4 flex min-h-0 flex-col gap-4 lg:flex-row">
        <div className={`flex min-h-0 flex-col overflow-hidden rounded-[14px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] lg:w-[360px] lg:shrink-0 ${editorMode === 'list' ? 'flex' : 'hidden lg:flex'}`}>
          <div className="border-b border-[var(--alias-border-subtle)] p-3">
            <div className="flex items-center gap-2">
              <select
                className={`${inputClass} h-8 min-w-0 flex-1 px-2 text-[11px]`}
                value={activeFilter}
                onChange={(event) => {
                  setActiveFilter(event.target.value as ActiveFilter);
                  setPage(1);
                }}
              >
                <option value="true">Active</option>
                <option value="false">Inactive</option>
                <option value="">All</option>
              </select>
              <span className="inline-flex h-8 shrink-0 items-center rounded-[8px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] px-2 text-[11px] text-[var(--alias-text---icons-tertiary)]">
                {totalCount}
              </span>
            </div>
          </div>

          <div className="min-h-0 flex-1 overflow-y-auto p-2 themed-scrollbar">
            {loading && prompts.length === 0 ? (
              <div className="flex items-center justify-center py-12 text-[var(--alias-text---icons-tertiary)]">
                <RefreshCcw className="size-5 animate-spin" />
              </div>
            ) : prompts.length === 0 ? (
              <p className="py-12 text-center text-[13px] text-[var(--alias-text---icons-tertiary)]">
                No prompt templates found.
              </p>
            ) : (
              <div className="space-y-2">
                {prompts.map((prompt) => (
                  <QuickPromptListItem
                    key={prompt.quick_prompt_id}
                    prompt={prompt}
                    isSelected={selectedPromptId === prompt.quick_prompt_id}
                    confirmDelete={confirmDelete}
                    mode={mode}
                    onEdit={(value) => {
                      setSelectedPrompt(value);
                      setEditorMode('edit');
                    }}
                    onUse={onUsePrompt ? (value) => onUsePrompt(value.text) : undefined}
                    onDelete={handleDelete}
                    setConfirmDelete={setConfirmDelete}
                  />
                ))}
              </div>
            )}
            <Pagination page={page} totalPages={totalPages} setPage={setPage} />
          </div>
        </div>

        <div className={`min-h-0 flex-1 ${editorMode !== 'list' ? 'flex flex-col' : 'hidden lg:flex lg:flex-col'}`}>
          <QuickPromptsEditorPane
            mode={editorMode}
            prompt={selectedPrompt}
            saving={saving}
            managerMode={mode}
            onSave={editorMode === 'create' ? handleCreate : handleUpdate}
            onCancel={() => {
              setEditorMode('list');
              setSelectedPrompt(null);
            }}
          />
        </div>
      </div>
    </div>
  );
}
