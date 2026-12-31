import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import {
  X, ChevronDown, ChevronLeft, ChevronRight, Settings2, Zap, Brain, FileText,
  HardDrive, RefreshCcw, Plus, Trash2, Pencil, Upload, Download, Eye, Inbox,
  File, Image, Sparkles, Play, Bot, Wrench,
} from 'lucide-react';
import { ThemeToggle } from '../ThemeToggle';
import { apiFetch } from '../../api/client';
import { useAuthStore } from '../../stores/authStore';
import {
  listUserMemories, createMemory, updateMemory, deleteMemory, deleteAllMemories,
  listDocuments, uploadAndProcessDocument, deleteDocument, getDocument,
  listFiles, uploadFile, deleteFile,
  type MemoryItem, type DocumentItem, type FileItem,
} from '../../api/admin';
import { InboxView } from '../inbox/InboxView';
import { EvalManager } from '../evals/EvalManager';
import { AgentManager } from '../agents/AgentManager';
import { ToolManager } from '../tools/ToolManager';
import { SkillManager } from '../skills/SkillManager';
import { QuickPromptsManager } from '../quick-prompts/QuickPromptsManager';

// ---------------------------------------------------------------------------
// Shared primitives
// ---------------------------------------------------------------------------

function formatTime(value?: string | null): string {
  if (!value) return '—';
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? '—' : d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
}

function formatBytes(bytes: number | null | undefined): string {
  if (bytes == null || bytes === 0) return '0 B';
  const k = 1024;
  const sizes = ['B', 'KB', 'MB', 'GB'];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  return `${parseFloat((bytes / Math.pow(k, i)).toFixed(1))} ${sizes[i]}`;
}

const textareaClass =
  'w-full rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] px-3 py-2 text-[13px] text-[var(--alias-text---icons-primary)] placeholder:text-[var(--alias-text---icons-muted)] focus:outline-none focus:border-[var(--alias-border-focus)] resize-y transition-colors';

const selectClass =
  'h-[32px] rounded-[8px] border border-[var(--alias-border-subtle)] bg-transparent px-[10px] pr-[28px] text-[12px] text-[var(--alias-text---icons-secondary)] cursor-pointer appearance-none focus:outline-none focus:border-[var(--alias-border-focus)] transition-colors';

function SelectWrap({ children }: { children: ReactNode }) {
  return (
    <div className="relative">
      {children}
      <ChevronDown className="pointer-events-none absolute right-[8px] top-1/2 -translate-y-1/2 size-[14px] text-[var(--alias-text---icons-tertiary)]" />
    </div>
  );
}

function PrimaryButton({ onClick, disabled, children, icon: Icon, type = 'button' }: {
  onClick?: () => void;
  disabled?: boolean;
  children: ReactNode;
  icon?: typeof Plus;
  type?: 'button' | 'submit';
}) {
  return (
    <button
      type={type}
      onClick={onClick}
      disabled={disabled}
      className="inline-flex items-center gap-[6px] h-[32px] px-[12px] rounded-[8px] bg-[var(--alias-text---icons-primary)] text-[var(--alias-text---icons-inverse)] text-[12px] font-medium hover:opacity-90 disabled:opacity-40 transition-opacity"
    >
      {Icon && <Icon className="size-[14px]" strokeWidth={2} />}
      {children}
    </button>
  );
}

function GhostButton({ onClick, disabled, children, icon: Icon, tone = 'neutral', type = 'button' }: {
  onClick?: () => void;
  disabled?: boolean;
  children?: ReactNode;
  icon?: typeof Plus;
  tone?: 'neutral' | 'danger';
  type?: 'button' | 'submit';
}) {
  const toneClass = tone === 'danger'
    ? 'text-[var(--alias-text---icons-errorcont)] hover:bg-[var(--alias-surface-error)]'
    : 'text-[var(--alias-text---icons-secondary)] hover:bg-[var(--alias-surface-subtle)] hover:text-[var(--alias-text---icons-primary)]';
  return (
    <button
      type={type}
      onClick={onClick}
      disabled={disabled}
      className={`inline-flex items-center gap-[6px] h-[32px] ${children ? 'px-[10px]' : 'w-[32px] justify-center'} rounded-[8px] text-[12px] font-medium transition-colors disabled:opacity-40 disabled:hover:bg-transparent ${toneClass}`}
    >
      {Icon && <Icon className="size-[14px]" strokeWidth={1.75} />}
      {children}
    </button>
  );
}

function IconButton({ onClick, label, icon: Icon, tone = 'neutral', disabled }: {
  onClick?: () => void;
  label: string;
  icon: typeof Pencil;
  tone?: 'neutral' | 'danger';
  disabled?: boolean;
}) {
  const toneClass = tone === 'danger'
    ? 'text-[var(--alias-text---icons-tertiary)] hover:bg-[var(--alias-surface-error)] hover:text-[var(--alias-text---icons-errorcont)]'
    : 'text-[var(--alias-text---icons-tertiary)] hover:bg-[var(--alias-surface-subtle)] hover:text-[var(--alias-text---icons-primary)]';
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      title={label}
      aria-label={label}
      className={`inline-flex items-center justify-center size-[28px] rounded-[8px] transition-colors disabled:opacity-40 ${toneClass}`}
    >
      <Icon className="size-[14px]" strokeWidth={1.75} />
    </button>
  );
}

function Tag({ children, tone = 'neutral' }: { children: ReactNode; tone?: 'neutral' | 'danger' }) {
  const toneClass = tone === 'danger'
    ? 'bg-[var(--alias-surface-error)] text-[var(--alias-text---icons-errorcont)]'
    : 'bg-[var(--alias-surface-subtle)] text-[var(--alias-text---icons-secondary)]';
  return (
    <span className={`inline-flex items-center rounded-[4px] px-[6px] h-[18px] text-[10px] font-medium tracking-[0.01em] ${toneClass}`}>
      {children}
    </span>
  );
}

function PanelHeader({ title, description, actions }: {
  title: string;
  description?: string;
  actions?: ReactNode;
}) {
  return (
    <div className="flex items-start justify-between gap-4 mb-[18px]">
      <div className="min-w-0">
        <h3 className="text-[18px] font-semibold leading-[24px] tracking-[-0.01em] text-[var(--alias-text---icons-primary)]">{title}</h3>
        {description && (
          <p className="text-[13px] leading-[18px] text-[var(--alias-text---icons-tertiary)] mt-[2px]">{description}</p>
        )}
      </div>
      {actions && <div className="flex items-center gap-[4px] shrink-0">{actions}</div>}
    </div>
  );
}

function SettingRow({ label, description, children }: {
  label: string;
  description?: string;
  children: ReactNode;
}) {
  return (
    <div className="flex items-start justify-between gap-6 py-[18px]">
      <div className="min-w-0 max-w-[260px]">
        <div className="text-[13px] font-medium text-[var(--alias-text---icons-primary)]">{label}</div>
        {description && (
          <p className="text-[12px] leading-[17px] text-[var(--alias-text---icons-tertiary)] mt-[2px]">{description}</p>
        )}
      </div>
      <div className="flex-1 max-w-[320px]">{children}</div>
    </div>
  );
}

function ErrorBanner({ message, onDismiss }: { message: string; onDismiss: () => void }) {
  return (
    <div className="flex items-center justify-between gap-2 text-[12px] text-[var(--alias-text---icons-errorcont)] bg-[var(--alias-surface-error)] rounded-[8px] px-[10px] py-[8px] mb-[12px]">
      <span className="truncate">{message}</span>
      <button onClick={onDismiss} className="text-[var(--alias-text---icons-errorcont)] hover:opacity-70 shrink-0"><X className="size-[14px]" /></button>
    </div>
  );
}

function EmptyState({ message }: { message: string }) {
  return (
    <p className="text-center py-10 text-[13px] text-[var(--alias-text---icons-tertiary)]">{message}</p>
  );
}

function LoadingRow() {
  return (
    <div className="flex items-center justify-center py-10">
      <RefreshCcw className="size-[16px] text-[var(--alias-text---icons-tertiary)] animate-spin" />
    </div>
  );
}

function RowMeta({ parts }: { parts: Array<string | null | undefined> }) {
  const nonEmpty = parts.filter(Boolean) as string[];
  if (nonEmpty.length === 0) return null;
  return (
    <div className="mt-[3px] text-[11px] text-[var(--alias-text---icons-tertiary)]">
      {nonEmpty.map((p, i) => (
        <span key={i}>{i > 0 && <span className="mx-[6px] opacity-50">·</span>}{p}</span>
      ))}
    </div>
  );
}

function Pagination({ page, totalPages, setPage }: { page: number; totalPages: number; setPage: (fn: (p: number) => number) => void }) {
  if (totalPages <= 1) return null;
  return (
    <div className="flex items-center justify-between pt-[14px] mt-[6px] border-t border-[var(--alias-border-subtle)]">
      <button
        onClick={() => setPage((p) => Math.max(1, p - 1))}
        disabled={page <= 1}
        className="flex items-center gap-[4px] h-[28px] px-[8px] rounded-[6px] text-[12px] text-[var(--alias-text---icons-secondary)] disabled:opacity-40 hover:bg-[var(--alias-surface-subtle)] hover:text-[var(--alias-text---icons-primary)] transition-colors"
      >
        <ChevronLeft className="size-[14px]" /> Prev
      </button>
      <span className="text-[11px] text-[var(--alias-text---icons-tertiary)]">
        Page {page} of {totalPages}
      </span>
      <button
        onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
        disabled={page >= totalPages}
        className="flex items-center gap-[4px] h-[28px] px-[8px] rounded-[6px] text-[12px] text-[var(--alias-text---icons-secondary)] disabled:opacity-40 hover:bg-[var(--alias-surface-subtle)] hover:text-[var(--alias-text---icons-primary)] transition-colors"
      >
        Next <ChevronRight className="size-[14px]" />
      </button>
    </div>
  );
}

function FormFooter({ onCancel, submitLabel, disabled, onSubmit }: {
  onCancel: () => void;
  submitLabel: string;
  disabled?: boolean;
  onSubmit?: () => void;
}) {
  return (
    <div className="flex items-center justify-end gap-[6px] pt-[4px]">
      <GhostButton onClick={onCancel}>Cancel</GhostButton>
      <PrimaryButton disabled={disabled} onClick={onSubmit} type={onSubmit ? 'button' : 'submit'}>{submitLabel}</PrimaryButton>
    </div>
  );
}

function InlineFormContainer({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="mb-[18px] pb-[18px] border-b border-[var(--alias-border-subtle)]">
      <div className="text-[13px] font-medium text-[var(--alias-text---icons-primary)] mb-[10px]">{title}</div>
      {children}
    </div>
  );
}

function DeleteInline({ confirming, onConfirm, onRequest, onCancel, disabled }: {
  confirming: boolean;
  onConfirm: () => void;
  onRequest: () => void;
  onCancel: () => void;
  disabled?: boolean;
}) {
  if (confirming) {
    return (
      <div className="flex items-center gap-[4px]">
        <button
          onClick={onConfirm}
          className="h-[26px] px-[10px] rounded-[6px] bg-[var(--alias-fill-error-solid)] text-[var(--alias-text---icons-onfill)] text-[11px] font-medium hover:opacity-90"
        >
          Delete
        </button>
        <button
          onClick={onCancel}
          className="h-[26px] px-[8px] rounded-[6px] text-[11px] text-[var(--alias-text---icons-secondary)] hover:bg-[var(--alias-surface-subtle)]"
        >
          Cancel
        </button>
      </div>
    );
  }
  return <IconButton label="Delete" icon={Trash2} tone="danger" onClick={onRequest} disabled={disabled} />;
}

// ---------------------------------------------------------------------------
// General Panel
// ---------------------------------------------------------------------------

const AUTONOMY_LABELS: Record<number, string> = {
  1: 'Asks before every action',
  2: 'Asks on important actions',
  3: 'Balanced decision-making',
  4: 'Mostly independent',
  5: 'Fully autonomous',
};

function GeneralPanel({ autonomy, setAutonomy }: { autonomy: number; setAutonomy: (n: number) => void }) {
  const [configuredModel, setConfiguredModel] = useState('Loading…');
  useEffect(() => {
    let active = true;
    apiFetch('/models').then(async (response) => {
      if (!response.ok) throw new Error('Model unavailable');
      const payload = await response.json();
      if (active) setConfiguredModel(payload.data?.[0]?.id || 'Not configured');
    }).catch(() => { if (active) setConfiguredModel('Unavailable'); });
    return () => { active = false; };
  }, []);
  return (
    <div>
      <PanelHeader title="General" description="Core behaviour and appearance of the agent." />
      <div className="divide-y divide-[var(--alias-border-subtle)] -mt-[18px]">
        <SettingRow label="Model" description="Default model configured for agent runs.">
          <div className="rounded-[10px] border border-[var(--alias-border-subtle)] px-3 py-2 text-[13px] text-[var(--alias-text---icons-primary)]">{configuredModel}</div>
        </SettingRow>

        <SettingRow label="Autonomy" description={AUTONOMY_LABELS[autonomy]}>
          <div className="inline-flex items-center gap-[4px] p-[3px] rounded-[10px] bg-[var(--alias-surface-subtle)] w-full">
            {[1, 2, 3, 4, 5].map((level) => (
              <button
                key={level}
                type="button"
                onClick={() => setAutonomy(level)}
                className={`flex-1 h-[28px] rounded-[7px] text-[12px] font-medium transition-all cursor-pointer ${
                  autonomy === level
                    ? 'bg-[var(--alias-surface-base)] text-[var(--alias-text---icons-primary)] shadow-[0_1px_2px_0_rgba(0,0,0,0.04)]'
                    : 'text-[var(--alias-text---icons-tertiary)] hover:text-[var(--alias-text---icons-primary)]'
                }`}
              >
                {level}
              </button>
            ))}
          </div>
        </SettingRow>

        <SettingRow label="Theme" description="Light, dark, or follow system.">
          <ThemeToggle />
        </SettingRow>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Memory Panel
// ---------------------------------------------------------------------------

function MemoryPanel({ workspaceId }: { workspaceId: string }) {
  const [memories, setMemories] = useState<MemoryItem[]>([]);
  const [totalCount, setTotalCount] = useState(0);
  const [page, setPage] = useState(1);
  const pageSize = 15;
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [scopeFilter, setScopeFilter] = useState<'' | 'user' | 'workspace'>('');
  const [mode, setMode] = useState<'list' | 'create' | 'edit'>('list');
  const [editingMemory, setEditingMemory] = useState<MemoryItem | null>(null);
  const [saving, setSaving] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null);
  const [confirmDeleteAll, setConfirmDeleteAll] = useState(false);
  const totalPages = Math.max(1, Math.ceil(totalCount / pageSize));

  const [formContent, setFormContent] = useState('');
  const [formContext, setFormContext] = useState('');

  const fetchMemories = useCallback(async () => {
    setLoading(true); setError(null);
    try {
      const r = await listUserMemories(workspaceId, { page, page_size: pageSize, scope_type: scopeFilter || undefined });
      setMemories(r.data); setTotalCount(r.total_count);
    } catch (err) { setError(err instanceof Error ? err.message : 'Failed to load memories'); }
    finally { setLoading(false); }
  }, [workspaceId, page, scopeFilter]);

  useEffect(() => { fetchMemories(); }, [fetchMemories]);

  const handleCreate = async () => {
    setSaving(true);
    try { await createMemory(workspaceId, { content: formContent, context: formContext || undefined }); setMode('list'); setFormContent(''); setFormContext(''); fetchMemories(); }
    catch (err) { setError(err instanceof Error ? err.message : 'Failed to create memory'); }
    finally { setSaving(false); }
  };
  const handleUpdate = async () => {
    if (!editingMemory) return; setSaving(true);
    try { await updateMemory(workspaceId, editingMemory.memory_id, { content: formContent, context: formContext || undefined }); setMode('list'); setEditingMemory(null); setFormContent(''); setFormContext(''); fetchMemories(); }
    catch (err) { setError(err instanceof Error ? err.message : 'Failed to update memory'); }
    finally { setSaving(false); }
  };
  const handleDelete = async (id: string) => {
    try { await deleteMemory(workspaceId, id); setConfirmDelete(null); fetchMemories(); }
    catch (err) { setError(err instanceof Error ? err.message : 'Failed to delete memory'); }
  };
  const handleDeleteAll = async () => {
    try { await deleteAllMemories(workspaceId); setConfirmDeleteAll(false); fetchMemories(); }
    catch (err) { setError(err instanceof Error ? err.message : 'Failed to delete all'); }
  };

  return (
    <div>
      <PanelHeader
        title="Memory"
        description="Facts and context the agent remembers across conversations."
        actions={
          mode === 'list' ? (
            <>
              {totalCount > 0 && (confirmDeleteAll ? (
                <div className="flex items-center gap-[4px]">
                  <button onClick={handleDeleteAll} className="h-[32px] px-[10px] rounded-[8px] bg-[var(--alias-fill-error-solid)] text-[var(--alias-text---icons-onfill)] text-[12px] font-medium hover:opacity-90">Confirm clear all</button>
                  <GhostButton onClick={() => setConfirmDeleteAll(false)}>Cancel</GhostButton>
                </div>
              ) : (
                <GhostButton icon={Trash2} tone="danger" onClick={() => setConfirmDeleteAll(true)}>Clear all</GhostButton>
              ))}
              <PrimaryButton icon={Plus} onClick={() => { setMode('create'); setEditingMemory(null); setFormContent(''); setFormContext(''); }}>New memory</PrimaryButton>
            </>
          ) : undefined
        }
      />

      {error && <ErrorBanner message={error} onDismiss={() => setError(null)} />}

      {(mode === 'create' || mode === 'edit') && (
        <InlineFormContainer title={mode === 'create' ? 'New memory' : 'Edit memory'}>
          <div className="space-y-[10px]">
            <textarea
              className={`${textareaClass} min-h-[100px]`}
              value={formContent}
              onChange={(e) => setFormContent(e.target.value)}
              placeholder="Memory content"
            />
            <textarea
              className={`${textareaClass} min-h-[60px]`}
              value={formContext}
              onChange={(e) => setFormContext(e.target.value)}
              placeholder="Context (optional)"
            />
            <FormFooter
              onCancel={() => { setMode('list'); setEditingMemory(null); }}
              submitLabel={saving ? 'Saving…' : mode === 'create' ? 'Create' : 'Update'}
              disabled={saving || !formContent.trim()}
              onSubmit={mode === 'create' ? handleCreate : handleUpdate}
            />
          </div>
        </InlineFormContainer>
      )}

      {mode === 'list' && (
        <>
          <div className="flex items-center gap-[6px] mb-[6px]">
            <SelectWrap>
              <select className={selectClass} value={scopeFilter} onChange={(e) => { setScopeFilter(e.target.value as typeof scopeFilter); setPage(1); }}>
                <option value="">All scopes</option>
                <option value="user">User</option>
                <option value="workspace">Workspace</option>
              </select>
            </SelectWrap>
            <span className="ml-auto text-[11px] text-[var(--alias-text---icons-tertiary)]">{totalCount} {totalCount === 1 ? 'memory' : 'memories'}</span>
          </div>

          <div className="divide-y divide-[var(--alias-border-subtle)]">
            {loading && memories.length === 0 ? (
              <LoadingRow />
            ) : memories.length === 0 ? (
              <EmptyState message="No memories saved yet." />
            ) : memories.map((m) => (
              <div key={m.memory_id} className="group flex items-start gap-3 py-[12px]">
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-[6px] flex-wrap">
                    {m.title && <span className="text-[13px] font-medium text-[var(--alias-text---icons-primary)]">{m.title}</span>}
                    {m.scope_type && <Tag>{m.scope_type}</Tag>}
                    {m.memory_type && <Tag>{m.memory_type}</Tag>}
                    {m.status && m.status !== 'active' && <Tag tone={m.status === 'deleted' ? 'danger' : 'neutral'}>{m.status}</Tag>}
                  </div>
                  <p className="mt-[3px] text-[12px] leading-[17px] text-[var(--alias-text---icons-secondary)] line-clamp-2 whitespace-pre-wrap">{m.content}</p>
                  <RowMeta parts={[`Updated ${formatTime(m.updated_at)}`]} />
                </div>
                <div className="flex items-center gap-[2px] shrink-0 opacity-0 group-hover:opacity-100 transition-opacity">
                  <IconButton
                    label="Edit"
                    icon={Pencil}
                    onClick={() => { setEditingMemory(m); setFormContent(m.content); setFormContext(m.context); setMode('edit'); }}
                  />
                  <DeleteInline
                    confirming={confirmDelete === m.memory_id}
                    onRequest={() => setConfirmDelete(m.memory_id)}
                    onCancel={() => setConfirmDelete(null)}
                    onConfirm={() => handleDelete(m.memory_id)}
                  />
                </div>
              </div>
            ))}
          </div>
          <Pagination page={page} totalPages={totalPages} setPage={setPage} />
        </>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Documents Panel
// ---------------------------------------------------------------------------

function DocumentsPanel({ workspaceId }: { workspaceId: string }) {
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [totalCount, setTotalCount] = useState(0);
  const [page, setPage] = useState(1);
  const pageSize = 15;
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState('');
  const [selectedDoc, setSelectedDoc] = useState<DocumentItem | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<number | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const totalPages = Math.max(1, Math.ceil(totalCount / pageSize));

  const fetchDocuments = useCallback(async () => {
    setLoading(true); setError(null);
    try {
      const r = await listDocuments({ page, page_size: pageSize, workspace_id: workspaceId });
      setDocuments(r.data); setTotalCount(r.total_count);
    } catch (err) { setError(err instanceof Error ? err.message : 'Failed to load documents'); }
    finally { setLoading(false); }
  }, [workspaceId, page]);

  useEffect(() => { fetchDocuments(); }, [fetchDocuments]);

  const handleUpload = async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    setUploading(true); setError(null);
    try {
      for (let i = 0; i < files.length; i++) {
        setUploadProgress(`Processing ${files[i].name} (${i + 1}/${files.length})…`);
        await uploadAndProcessDocument(workspaceId, files[i]);
      }
      setUploadProgress(''); fetchDocuments();
    } catch (err) { setError(err instanceof Error ? err.message : 'Failed to upload'); }
    finally { setUploading(false); setUploadProgress(''); if (fileInputRef.current) fileInputRef.current.value = ''; }
  };
  const handleDelete = async (id: number) => {
    try { await deleteDocument(id); setConfirmDelete(null); if (selectedDoc?.data_id === id) setSelectedDoc(null); fetchDocuments(); }
    catch (err) { setError(err instanceof Error ? err.message : 'Failed to delete'); }
  };
  const handleViewDetail = async (id: number) => {
    try { setSelectedDoc(await getDocument(id)); }
    catch (err) { setError(err instanceof Error ? err.message : 'Failed to load details'); }
  };

  return (
    <div>
      <PanelHeader
        title="Documents"
        description="Processed for retrieval and referenced during conversations."
        actions={
          <>
            <input ref={fileInputRef} type="file" className="hidden" multiple onChange={(e) => handleUpload(e.target.files)} />
            <PrimaryButton icon={Upload} onClick={() => fileInputRef.current?.click()} disabled={uploading}>
              {uploading ? 'Uploading…' : 'Upload'}
            </PrimaryButton>
          </>
        }
      />

      {error && <ErrorBanner message={error} onDismiss={() => setError(null)} />}
      {uploadProgress && (
        <div className="flex items-center gap-[8px] text-[12px] text-[var(--alias-text---icons-secondary)] mb-[12px]">
          <RefreshCcw className="size-[14px] animate-spin" />{uploadProgress}
        </div>
      )}

      {selectedDoc && (
        <InlineFormContainer title={selectedDoc.title || 'Document details'}>
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0 flex-1">
              {selectedDoc.description && <p className="text-[12px] text-[var(--alias-text---icons-secondary)] mb-[8px]">{selectedDoc.description}</p>}
              <div className="grid grid-cols-2 gap-x-4 gap-y-[6px] text-[12px]">
                <div><span className="text-[var(--alias-text---icons-tertiary)]">Type</span> <span className="text-[var(--alias-text---icons-primary)] ml-[6px]">{selectedDoc.file_type || '—'}</span></div>
                <div><span className="text-[var(--alias-text---icons-tertiary)]">Chunks</span> <span className="text-[var(--alias-text---icons-primary)] ml-[6px]">{selectedDoc.data_size ?? '—'}</span></div>
                <div><span className="text-[var(--alias-text---icons-tertiary)]">Source</span> <span className="text-[var(--alias-text---icons-primary)] ml-[6px] truncate">{selectedDoc.source_file_name || '—'}</span></div>
                <div><span className="text-[var(--alias-text---icons-tertiary)]">Created</span> <span className="text-[var(--alias-text---icons-primary)] ml-[6px]">{formatTime(selectedDoc.created_at)}</span></div>
              </div>
            </div>
            <IconButton label="Close" icon={X} onClick={() => setSelectedDoc(null)} />
          </div>
        </InlineFormContainer>
      )}

      <div className="flex items-center mb-[6px]">
        <span className="ml-auto text-[11px] text-[var(--alias-text---icons-tertiary)]">{totalCount} {totalCount === 1 ? 'document' : 'documents'}</span>
      </div>

      <div className="divide-y divide-[var(--alias-border-subtle)]">
        {loading && documents.length === 0 ? (
          <LoadingRow />
        ) : documents.length === 0 ? (
          <EmptyState message="No documents uploaded yet." />
        ) : documents.map((doc) => (
          <div
            key={doc.data_id}
            className={`group flex items-center gap-3 py-[12px] cursor-pointer transition-colors ${
              selectedDoc?.data_id === doc.data_id ? 'bg-[var(--alias-surface-subtle)] -mx-[8px] px-[8px] rounded-[8px]' : ''
            }`}
            onClick={() => handleViewDetail(doc.data_id)}
          >
            <div className="flex items-center justify-center size-[32px] rounded-[8px] bg-[var(--alias-surface-subtle)] shrink-0">
              <FileText className="size-[15px] text-[var(--alias-text---icons-secondary)]" />
            </div>
            <div className="flex-1 min-w-0">
              <span className="text-[13px] font-medium text-[var(--alias-text---icons-primary)] truncate block">{doc.title || doc.source_file_name || 'Untitled'}</span>
              <RowMeta parts={[
                doc.data_size != null ? `${doc.data_size} chunks` : null,
                `Created ${formatTime(doc.created_at)}`,
              ]} />
            </div>
            <div className="flex items-center gap-[2px] shrink-0 opacity-0 group-hover:opacity-100 transition-opacity" onClick={(e) => e.stopPropagation()}>
              <IconButton label="Details" icon={Eye} onClick={() => handleViewDetail(doc.data_id)} />
              <DeleteInline
                confirming={confirmDelete === doc.data_id}
                onRequest={() => setConfirmDelete(doc.data_id)}
                onCancel={() => setConfirmDelete(null)}
                onConfirm={() => handleDelete(doc.data_id)}
              />
            </div>
          </div>
        ))}
      </div>
      <Pagination page={page} totalPages={totalPages} setPage={setPage} />
    </div>
  );
}

// ---------------------------------------------------------------------------
// Files Panel
// ---------------------------------------------------------------------------

function isImageType(ft?: string): boolean {
  return !!ft && ft.startsWith('image/');
}

function FilesPanel({ workspaceId }: { workspaceId: string }) {
  const [files, setFiles] = useState<FileItem[]>([]);
  const [totalCount, setTotalCount] = useState(0);
  const [page, setPage] = useState(1);
  const pageSize = 15;
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState<number | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const totalPages = Math.max(1, Math.ceil(totalCount / pageSize));

  const fetchFiles = useCallback(async () => {
    setLoading(true); setError(null);
    try {
      const r = await listFiles({ page, page_size: pageSize, workspace_id: workspaceId });
      setFiles(r.data); setTotalCount(r.total_count);
    } catch (err) { setError(err instanceof Error ? err.message : 'Failed to load files'); }
    finally { setLoading(false); }
  }, [workspaceId, page]);

  useEffect(() => { fetchFiles(); }, [fetchFiles]);

  const handleUpload = async (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0) return;
    setUploading(true); setError(null);
    try { for (let i = 0; i < fileList.length; i++) await uploadFile(workspaceId, fileList[i]); fetchFiles(); }
    catch (err) { setError(err instanceof Error ? err.message : 'Failed to upload'); }
    finally { setUploading(false); if (fileInputRef.current) fileInputRef.current.value = ''; }
  };
  const handleDelete = async (id: number) => {
    try { await deleteFile(id); setConfirmDelete(null); fetchFiles(); }
    catch (err) { setError(err instanceof Error ? err.message : 'Failed to delete'); }
  };

  return (
    <div>
      <PanelHeader
        title="Files"
        description="Raw uploads attached to conversations and agents."
        actions={
          <>
            <input ref={fileInputRef} type="file" className="hidden" multiple onChange={(e) => handleUpload(e.target.files)} />
            <PrimaryButton icon={Upload} onClick={() => fileInputRef.current?.click()} disabled={uploading}>
              {uploading ? 'Uploading…' : 'Upload'}
            </PrimaryButton>
          </>
        }
      />

      {error && <ErrorBanner message={error} onDismiss={() => setError(null)} />}

      <div className="flex items-center mb-[6px]">
        <span className="ml-auto text-[11px] text-[var(--alias-text---icons-tertiary)]">{totalCount} {totalCount === 1 ? 'file' : 'files'}</span>
      </div>

      <div className="divide-y divide-[var(--alias-border-subtle)]">
        {loading && files.length === 0 ? (
          <LoadingRow />
        ) : files.length === 0 ? (
          <EmptyState message="No files uploaded yet." />
        ) : files.map((file) => (
          <div key={file.file_id} className="group flex items-center gap-3 py-[12px]">
            <div className="flex items-center justify-center size-[32px] rounded-[8px] bg-[var(--alias-surface-subtle)] shrink-0">
              {isImageType(file.file_type) ? <Image className="size-[15px] text-[var(--alias-text---icons-secondary)]" /> : <File className="size-[15px] text-[var(--alias-text---icons-secondary)]" />}
            </div>
            <div className="flex-1 min-w-0">
              <div className="flex items-center gap-[8px] flex-wrap">
                <span className="text-[13px] font-medium text-[var(--alias-text---icons-primary)] truncate">{file.source_reference}</span>
                <Tag>{file.file_extension || file.file_type}</Tag>
              </div>
              <RowMeta parts={[formatBytes(file.file_size), `Created ${formatTime(file.created_at)}`]} />
            </div>
            <div className="flex items-center gap-[2px] shrink-0 opacity-0 group-hover:opacity-100 transition-opacity">
              {file.download_url && (
                <a
                  href={file.download_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  title="Download"
                  aria-label="Download"
                  className="inline-flex items-center justify-center size-[28px] rounded-[8px] text-[var(--alias-text---icons-tertiary)] hover:bg-[var(--alias-surface-subtle)] hover:text-[var(--alias-text---icons-primary)] transition-colors"
                >
                  <Download className="size-[14px]" strokeWidth={1.75} />
                </a>
              )}
              <DeleteInline
                confirming={confirmDelete === file.file_id}
                onRequest={() => setConfirmDelete(file.file_id)}
                onCancel={() => setConfirmDelete(null)}
                onConfirm={() => handleDelete(file.file_id)}
              />
            </div>
          </div>
        ))}
      </div>
      <Pagination page={page} totalPages={totalPages} setPage={setPage} />
    </div>
  );
}

// ---------------------------------------------------------------------------
// Section navigation metadata
// ---------------------------------------------------------------------------

type Section = 'general' | 'quickPrompts' | 'inbox' | 'evals' | 'agents' | 'tools' | 'skills' | 'memory' | 'documents' | 'files';

const NAV_ITEMS: { id: Section; label: string; icon: typeof Settings2 }[] = [
  { id: 'general', label: 'General', icon: Settings2 },
  { id: 'quickPrompts', label: 'Prompt Templates', icon: Sparkles },
  { id: 'inbox', label: 'Inbox', icon: Inbox },
  { id: 'evals', label: 'Evals', icon: Play },
  { id: 'agents', label: 'Agents', icon: Bot },
  { id: 'tools', label: 'Tools', icon: Wrench },
  { id: 'skills', label: 'Skills', icon: Zap },
  { id: 'memory', label: 'Memory', icon: Brain },
  { id: 'documents', label: 'Documents', icon: FileText },
  { id: 'files', label: 'Files', icon: HardDrive },
];

const WIDE_SECTIONS: ReadonlySet<Section> = new Set(['evals', 'agents', 'tools', 'skills']);

// ---------------------------------------------------------------------------
// Main Dialog
// ---------------------------------------------------------------------------

export function AgentSettingsDialog({
  autonomy,
  setAutonomy,
  onClose,
  initialSection = 'general',
  onUseQuickPrompt,
}: {
  autonomy: number;
  setAutonomy: (level: number) => void;
  onClose: () => void;
  initialSection?: Section;
  onUseQuickPrompt?: (text: string) => void;
}) {
  const activeSection: Section = initialSection;
  const { workspaceId } = useAuthStore();
  const activeNavItem = NAV_ITEMS.find((item) => item.id === activeSection);
  const isWide = WIDE_SECTIONS.has(activeSection);
  const noPadding =
    activeSection === 'evals' ||
    activeSection === 'agents' ||
    activeSection === 'tools' ||
    activeSection === 'skills';

  return (
    <div className="fixed inset-0 bg-black/40 backdrop-blur-[2px] flex items-center justify-center z-50 p-4" onClick={onClose}>
      <div
        className={`${isWide ? 'w-[1200px] h-[88vh] max-h-[920px]' : 'w-[760px] h-[84vh] max-h-[760px]'} max-w-full rounded-[16px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] overflow-hidden shadow-[0_24px_48px_-12px_rgba(0,0,0,0.18)] flex flex-col`}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between px-[24px] h-[52px] shrink-0 border-b border-[var(--alias-border-subtle)]">
          <span className="text-[12px] font-medium tracking-[0.04em] uppercase text-[var(--alias-text---icons-muted)]">
            {activeNavItem?.label ?? 'Settings'}
          </span>
          <button
            onClick={onClose}
            className="inline-flex items-center justify-center size-[28px] rounded-[8px] text-[var(--alias-text---icons-tertiary)] hover:bg-[var(--alias-surface-subtle)] hover:text-[var(--alias-text---icons-primary)] transition-colors"
            aria-label="Close settings"
          >
            <X className="size-[16px]" />
          </button>
        </div>
        <div className={`flex-1 min-h-0 ${noPadding ? 'overflow-hidden' : 'overflow-y-auto px-[24px] py-[20px]'}`}>
          {activeSection === 'general' && <GeneralPanel autonomy={autonomy} setAutonomy={setAutonomy} />}
          {activeSection === 'quickPrompts' && (
            <QuickPromptsManager mode="settings" onUsePrompt={onUseQuickPrompt} />
          )}
          {activeSection === 'inbox' && <InboxView compact />}
          {activeSection === 'evals' && <EvalManager scope="user" />}
          {activeSection === 'agents' && <AgentManager scope="user" />}
          {activeSection === 'tools' && <ToolManager scope="user" />}
          {activeSection === 'skills' && <SkillManager scope="user" />}
          {activeSection === 'memory' && workspaceId && <MemoryPanel workspaceId={workspaceId} />}
          {activeSection === 'documents' && workspaceId && <DocumentsPanel workspaceId={workspaceId} />}
          {activeSection === 'files' && workspaceId && <FilesPanel workspaceId={workspaceId} />}
        </div>
      </div>
    </div>
  );
}
