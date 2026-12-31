import { ResearchEvaluationResults } from './ResearchEvaluationResults';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { ExternalLink, Loader2, Play, Plus, RefreshCcw, Save, Trash2 } from 'lucide-react';

import {
  createEval,
  createUserEval,
  deleteEval,
  deleteUserEval,
  getEval,
  getEvalRun,
  getUserEval,
  getUserEvalRun,
  listAdminEvals,
  listEvalCompatibleAgents,
  listEvalPromptRuns,
  listEvalRuns,
  listUserEvalPromptRuns,
  listUserEvalRuns,
  listUserEvals,
  runEval,
  runUserEval,
  updateEval,
  updateUserEval,
  type EvalCompatibleAgent,
  type EvalCreatePayload,
  type EvalDetail,
  type EvalItem,
  type EvalPromptInput,
  type EvalPromptRunItem,
  type EvalRunItem,
  type EvalRunStatus,
  type EvalUpdatePayload,
  type PaginatedResult,
} from '../../api/admin';
import { apiUrl } from '../../api/client';
import { PaginationControls } from '../shared/PaginationControls';

export type EvalManagerScope = 'admin' | 'user';

interface EvalApi {
  list: (opts: { page?: number; page_size?: number; q?: string }) => Promise<PaginatedResult<EvalItem>>;
  get: (id: string) => Promise<EvalDetail>;
  create: (payload: EvalCreatePayload) => Promise<EvalDetail>;
  update: (id: string, payload: EvalUpdatePayload) => Promise<EvalDetail>;
  remove: (id: string) => Promise<void>;
  run: (id: string, workerCount: number) => Promise<EvalRunItem>;
  listRuns: (id: string, opts: { page?: number; page_size?: number }) => Promise<PaginatedResult<EvalRunItem>>;
  getRun: (runId: string) => Promise<EvalRunItem>;
  listPromptRuns: (
    runId: string,
    opts: { page?: number; page_size?: number },
  ) => Promise<PaginatedResult<EvalPromptRunItem>>;
}

const EVAL_API: Record<EvalManagerScope, EvalApi> = {
  admin: {
    list: listAdminEvals,
    get: getEval,
    create: createEval,
    update: updateEval,
    remove: deleteEval,
    run: runEval,
    listRuns: listEvalRuns,
    getRun: getEvalRun,
    listPromptRuns: listEvalPromptRuns,
  },
  user: {
    list: listUserEvals,
    get: getUserEval,
    create: createUserEval,
    update: updateUserEval,
    remove: deleteUserEval,
    run: runUserEval,
    listRuns: listUserEvalRuns,
    getRun: getUserEvalRun,
    listPromptRuns: listUserEvalPromptRuns,
  },
};

type ActiveTab = 'definition' | 'runs';

type PromptDraft = {
  id: string;
  name: string;
  prompt_text: string;
  expected_output: string;
  meta: Record<string, unknown>;
};

function formatTime(value?: string | null): string {
  if (!value) return '-';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? '-' : date.toLocaleString();
}

function formatOptionalValue(value?: string | null): string {
  if (!value) return '-';
  const normalized = value.trim();
  return normalized || '-';
}

function RunStatusBadge({ value }: { value: EvalRunStatus }) {
  const color =
    value === 'completed'
      ? 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-300'
      : value === 'failed'
        ? 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-300'
        : 'bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300';
  return <span className={`inline-flex rounded-full px-2 py-0.5 text-[10px] font-medium ${color}`}>{value}</span>;
}

function emptyPrompt(): PromptDraft {
  return {
    id: crypto.randomUUID(),
    name: '',
    prompt_text: '',
    expected_output: '',
    meta: {},
  };
}

function toPromptPayload(prompts: PromptDraft[]): EvalPromptInput[] {
  return prompts.filter((prompt) => prompt.prompt_text.trim()).map((prompt, index) => {
    let expected: Record<string, unknown> | null = null;
    if (prompt.expected_output.trim()) {
      try {
        const parsed = JSON.parse(prompt.expected_output);
        if (!parsed || Array.isArray(parsed) || typeof parsed !== 'object') throw new Error('Expected an object');
        expected = parsed;
      } catch {
        throw new Error(`Expected output for ${prompt.name || `prompt ${index + 1}`} must be a valid JSON object.`);
      }
    }
    return { name: prompt.name.trim() || undefined, prompt_text: prompt.prompt_text.trim(), expected_output: expected, meta: prompt.meta };
  });
}

function ExpectedProductsPreview({ value }: { value: string }) {
  let products: Array<Record<string, unknown>> = [];
  try {
    const parsed = JSON.parse(value || '{}');
    if (Array.isArray(parsed.products)) products = parsed.products.filter((p: unknown) => p && typeof p === 'object');
  } catch { return null; }
  if (!products.length) return null;
  return (
    <div className="mb-3 overflow-x-auto rounded-lg border border-[var(--alias-border-subtle)]">
      <table className="w-full text-left text-[11px]">
        <thead><tr className="bg-[var(--alias-surface-base)]"><th className="p-2">Expected product</th><th className="p-2">Company</th><th className="p-2">Label</th></tr></thead>
        <tbody>{products.map((product, index) => <tr key={String(product.row_id ?? index)} className="border-t border-[var(--alias-border-subtle)]">
          <td className="p-2">{String(product.product ?? '')}</td>
          <td className="p-2">{String(product.company ?? '')}</td>
          <td className="p-2">{product.positive === true ? 'Expected hit' : product.positive === false ? 'Known negative' : 'Unlabeled'}</td>
        </tr>)}</tbody>
      </table>
    </div>
  );
}

function AutoGrowTextarea({
  value,
  onChange,
  placeholder,
  className,
  minRows = 3,
}: {
  value: string;
  onChange: (event: React.ChangeEvent<HTMLTextAreaElement>) => void;
  placeholder?: string;
  className?: string;
  minRows?: number;
}) {
  const handleInput = useCallback((event: React.ChangeEvent<HTMLTextAreaElement>) => {
    const el = event.target;
    el.style.height = 'auto';
    el.style.height = `${el.scrollHeight}px`;
    onChange(event);
  }, [onChange]);

  const ref = useCallback((el: HTMLTextAreaElement | null) => {
    if (el) {
      el.style.height = 'auto';
      el.style.height = `${el.scrollHeight}px`;
    }
  }, []);

  return (
    <textarea
      ref={ref}
      rows={minRows}
      className={className}
      value={value}
      onChange={handleInput}
      placeholder={placeholder}
    />
  );
}

function EvalForm({
  name,
  description,
  agentId,
  prompts,
  agents,
  saving,
  onNameChange,
  onDescriptionChange,
  onAgentChange,
  onPromptChange,
  onPromptAdd,
  onPromptRemove,
  onSave,
}: {
  name: string;
  description: string;
  agentId: string;
  prompts: PromptDraft[];
  agents: EvalCompatibleAgent[];
  saving: boolean;
  onNameChange: (value: string) => void;
  onDescriptionChange: (value: string) => void;
  onAgentChange: (value: string) => void;
  onPromptChange: (promptId: string, field: 'name' | 'prompt_text' | 'expected_output', value: string) => void;
  onPromptAdd: () => void;
  onPromptRemove: (promptId: string) => void;
  onSave: () => void;
}) {
  const inputClass =
    'w-full h-10 rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] px-3 text-[13px] text-[var(--alias-text---icons-primary)] placeholder:text-[var(--alias-text---icons-tertiary)] focus:outline-none focus:ring-2 focus:ring-[var(--alias-border-focus)] focus:border-transparent transition-shadow';
  const textareaClass =
    'w-full resize-none overflow-hidden rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] px-3 py-2.5 text-[13px] leading-relaxed text-[var(--alias-text---icons-primary)] placeholder:text-[var(--alias-text---icons-tertiary)] focus:outline-none focus:ring-2 focus:ring-[var(--alias-border-focus)] focus:border-transparent transition-shadow';
  const promptTextareaClass =
    'w-full resize-none overflow-hidden rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] px-3 py-2.5 font-mono text-[12.5px] leading-relaxed text-[var(--alias-text---icons-primary)] placeholder:text-[var(--alias-text---icons-tertiary)] focus:outline-none focus:ring-2 focus:ring-[var(--alias-border-focus)] focus:border-transparent transition-shadow';
  const labelClass = 'block text-[12px] font-medium text-[var(--alias-text---icons-secondary)] mb-1.5';

  return (
    <div className="flex h-full flex-col overflow-hidden rounded-[16px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)]">
      <div className="flex items-center justify-between gap-4 border-b border-[var(--alias-border-subtle)] px-6 py-4">
        <div>
          <h2 className="text-[16px] font-semibold text-[var(--alias-text---icons-primary)]">Eval definition</h2>
          <p className="mt-0.5 text-[12px] text-[var(--alias-text---icons-secondary)]">
            Configure your eval and its prompts. Each prompt runs as a separate chat conversation.
          </p>
        </div>
        <button
          type="button"
          onClick={onSave}
          disabled={saving}
          className="inline-flex items-center gap-2 rounded-[10px] bg-[var(--alias-fill-info-soft)] px-4 py-2 text-[12px] font-semibold text-[var(--alias-border-focus)] transition-all hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-60"
        >
          {saving ? <Loader2 className="size-4 animate-spin" /> : <Save className="size-4" />}
          Save eval
        </button>
      </div>

      <div className="flex-1 overflow-y-auto px-6 py-6 themed-scrollbar">
        <div className="mx-auto max-w-[780px] space-y-8">
          <section className="space-y-4">
            <div className="grid gap-4 sm:grid-cols-2">
              <label>
                <span className={labelClass}>Name</span>
                <input
                  className={inputClass}
                  value={name}
                  onChange={(event) => onNameChange(event.target.value)}
                  placeholder="e.g. Customer support quality"
                />
              </label>
              <label>
                <span className={labelClass}>Agent</span>
                <select className={inputClass} value={agentId} onChange={(event) => onAgentChange(event.target.value)}>
                  <option value="">Select an agent...</option>
                  {agents.map((agent) => (
                    <option key={agent.agent_id} value={agent.agent_id}>
                      {agent.display_name}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <label>
              <span className={labelClass}>Description</span>
              <AutoGrowTextarea
                className={textareaClass}
                value={description}
                onChange={(event) => onDescriptionChange(event.target.value)}
                placeholder="What does this eval measure? Add context for your team."
                minRows={3}
              />
            </label>
          </section>

          <div className="border-t border-[var(--alias-border-subtle)]" />

          <section className="space-y-4">
            <div className="flex items-center justify-between gap-4">
              <div>
                <h3 className="text-[14px] font-semibold text-[var(--alias-text---icons-primary)]">Prompts</h3>
                <p className="mt-0.5 text-[12px] text-[var(--alias-text---icons-secondary)]">
                  Each prompt creates a separate conversation. They run in the order listed below.
                </p>
              </div>
              <button
                type="button"
                onClick={onPromptAdd}
                className="inline-flex items-center gap-1.5 rounded-[10px] border border-dashed border-[var(--alias-border-subtle)] px-3 py-2 text-[12px] font-medium text-[var(--alias-text---icons-secondary)] transition-colors hover:border-[var(--alias-border-focus)] hover:text-[var(--alias-border-focus)] hover:bg-[var(--alias-fill-info-soft)]"
              >
                <Plus className="size-4" />
                Add prompt
              </button>
            </div>
            <div className="space-y-4">
              {prompts.map((prompt, index) => (
                <div
                  key={prompt.id}
                  className="group relative rounded-[14px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] transition-colors hover:border-[color-mix(in_srgb,var(--alias-border-subtle)_50%,var(--alias-border-focus)_50%)]"
                >
                  <div className="flex items-center justify-between gap-3 border-b border-[var(--alias-border-subtle)] px-4 py-2.5">
                    <div className="flex items-center gap-2.5">
                      <span className="flex size-6 items-center justify-center rounded-full bg-[var(--alias-fill-info-soft)] text-[11px] font-bold text-[var(--alias-border-focus)]">
                        {index + 1}
                      </span>
                      <input
                        className="h-7 rounded-[8px] border-none bg-transparent px-1 text-[13px] font-medium text-[var(--alias-text---icons-primary)] placeholder:text-[var(--alias-text---icons-tertiary)] focus:outline-none focus:ring-0"
                        value={prompt.name}
                        onChange={(event) => onPromptChange(prompt.id, 'name', event.target.value)}
                        placeholder="Untitled prompt"
                      />
                    </div>
                    <button
                      type="button"
                      onClick={() => onPromptRemove(prompt.id)}
                      disabled={prompts.length <= 1}
                      className="inline-flex items-center gap-1 rounded-[8px] px-2 py-1 text-[12px] text-[var(--alias-text---icons-tertiary)] opacity-0 transition-all group-hover:opacity-100 hover:bg-red-50 hover:text-red-600 dark:hover:bg-red-950/30 dark:hover:text-red-400 disabled:cursor-not-allowed disabled:opacity-0"
                    >
                      <Trash2 className="size-3.5" />
                      Remove
                    </button>
                  </div>
                  <div className="p-4">
                    <AutoGrowTextarea
                      className={promptTextareaClass}
                      value={prompt.prompt_text}
                      onChange={(event) => onPromptChange(prompt.id, 'prompt_text', event.target.value)}
                      placeholder="Enter the prompt text to send as a chat message..."
                      minRows={4}
                    />
                    <div className="mt-4 border-t border-[var(--alias-border-subtle)] pt-4">
                      <label className="block text-[12px] font-semibold text-[var(--alias-text---icons-primary)]" htmlFor={`expected-${prompt.id}`}>
                        Expected output / ground truth
                      </label>
                      <p className="mb-2 mt-1 text-[11px] text-[var(--alias-text---icons-secondary)]">
                        Evaluator-only JSON. Saved with the definition and frozen for each run; never sent to the research agent. Use products with positive true/false to distinguish expected hits from known negatives.
                      </p>
                      <ExpectedProductsPreview value={prompt.expected_output} />
                      <textarea
                        id={`expected-${prompt.id}`}
                        aria-label={`Expected output for ${prompt.name || `prompt ${index + 1}`}`}
                        className={`${promptTextareaClass} min-h-[180px] font-mono`}
                        rows={8}
                        value={prompt.expected_output}
                        onChange={(event) => onPromptChange(prompt.id, 'expected_output', event.target.value)}
                        placeholder={'{"patent":"EP...B1","products":[{"company":"Seller","product":"Model","positive":true}]}'}
                      />
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}

export function EvalManager({ scope = 'admin' }: { scope?: EvalManagerScope } = {}) {
  const [showResearchResults, setShowResearchResults] = useState(true);
  const api = EVAL_API[scope];
  const isUserScope = scope === 'user';
  const [items, setItems] = useState<EvalItem[]>([]);
  const [agents, setAgents] = useState<EvalCompatibleAgent[]>([]);
  const [selectedEvalId, setSelectedEvalId] = useState<string | null>(null);
  const [isCreatingNew, setIsCreatingNew] = useState(false);
  const [activeTab, setActiveTab] = useState<ActiveTab>('definition');
  const [selectedRun, setSelectedRun] = useState<EvalRunItem | null>(null);
  const [runs, setRuns] = useState<EvalRunItem[]>([]);
  const [promptRuns, setPromptRuns] = useState<EvalPromptRunItem[]>([]);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [agentId, setAgentId] = useState('');
  const [prompts, setPrompts] = useState<PromptDraft[]>([emptyPrompt()]);
  const [workerCount, setWorkerCount] = useState(2);
  const [page, setPage] = useState(1);
  const [totalCount, setTotalCount] = useState(0);
  const [runsPage, setRunsPage] = useState(1);
  const [runsTotalCount, setRunsTotalCount] = useState(0);
  const [promptRunsPage, setPromptRunsPage] = useState(1);
  const [promptRunsTotalCount, setPromptRunsTotalCount] = useState(0);
  const [search, setSearch] = useState('');
  const [loading, setLoading] = useState(false);
  const [runsLoading, setRunsLoading] = useState(false);
  const [promptRunsLoading, setPromptRunsLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const pageSize = 20;
  const runsPageSize = 10;
  const promptRunsPageSize = 20;
  const totalPages = Math.max(1, Math.ceil(totalCount / pageSize));
  const runTotalPages = Math.max(1, Math.ceil(runsTotalCount / runsPageSize));
  const promptRunTotalPages = Math.max(1, Math.ceil(promptRunsTotalCount / promptRunsPageSize));
  const selectedRunId = selectedRun?.run_id ?? null;
  const selectedRunStatus = selectedRun?.status ?? null;

  const resetForm = useCallback(() => {
    setIsCreatingNew(true);
    setSelectedEvalId(null);
    setSelectedRun(null);
    setPromptRuns([]);
    setRuns([]);
    setName('');
    setDescription('');
    setAgentId('');
    setPrompts([emptyPrompt()]);
    setActiveTab('definition');
  }, []);

  const hydrateForm = useCallback((detail: EvalDetail) => {
    setIsCreatingNew(false);
    setSelectedEvalId(detail.eval_id);
    setSelectedRun(null);
    setPromptRuns([]);
    setName(detail.name);
    setDescription(detail.description);
    setAgentId(detail.agent_id);
    setPrompts(
      detail.prompts.length
        ? detail.prompts.map((prompt) => ({
            id: prompt.prompt_id,
            name: prompt.name ?? '',
            prompt_text: prompt.prompt_text,
            expected_output: prompt.expected_output || prompt.meta?.expected_output ? JSON.stringify(prompt.expected_output ?? prompt.meta.expected_output, null, 2) : '',
            meta: prompt.meta ?? {},
          }))
        : [emptyPrompt()],
    );
  }, []);

  const fetchItems = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const result = await api.list({
        page,
        page_size: pageSize,
        q: search.trim() || undefined,
      });
      setItems(result.data);
      setTotalCount(result.total_count);
      if (!selectedEvalId && !isCreatingNew && result.data.length > 0) {
        setSelectedEvalId(result.data[0].eval_id);
      }
      if (selectedEvalId && !result.data.some((item) => item.eval_id === selectedEvalId)) {
        setSelectedEvalId(result.data[0]?.eval_id ?? null);
        setIsCreatingNew(false);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load evals');
    } finally {
      setLoading(false);
    }
  }, [api, isCreatingNew, page, search, selectedEvalId]);

  const fetchAgents = useCallback(async () => {
    try {
      setAgents(await listEvalCompatibleAgents());
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load agents');
    }
  }, []);

  const fetchSelectedEval = useCallback(async () => {
    if (!selectedEvalId) return;
    try {
      const detail = await api.get(selectedEvalId);
      hydrateForm(detail);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load eval');
    }
  }, [api, hydrateForm, selectedEvalId]);

  const fetchRuns = useCallback(async () => {
    if (!selectedEvalId) return;
    setRunsLoading(true);
    try {
      const result = await api.listRuns(selectedEvalId, {
        page: runsPage,
        page_size: runsPageSize,
      });
      setRuns(result.data);
      setRunsTotalCount(result.total_count);
      if (selectedRunId) {
        const updated = result.data.find((item) => item.run_id === selectedRunId);
        if (updated) {
          setSelectedRun(updated);
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load eval runs');
    } finally {
      setRunsLoading(false);
    }
  }, [api, runsPage, selectedEvalId, selectedRunId]);

  const fetchPromptRuns = useCallback(async () => {
    if (!selectedRunId) return;
    setPromptRunsLoading(true);
    try {
      const [runDetail, result] = await Promise.all([
        api.getRun(selectedRunId),
        api.listPromptRuns(selectedRunId, {
          page: promptRunsPage,
          page_size: promptRunsPageSize,
        }),
      ]);
      setSelectedRun(runDetail);
      setPromptRuns(result.data);
      setPromptRunsTotalCount(result.total_count);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load prompt runs');
    } finally {
      setPromptRunsLoading(false);
    }
  }, [api, promptRunsPage, selectedRunId]);

  useEffect(() => {
    fetchItems();
  }, [fetchItems]);

  useEffect(() => {
    fetchAgents();
  }, [fetchAgents]);

  useEffect(() => {
    fetchSelectedEval();
  }, [fetchSelectedEval]);

  useEffect(() => {
    if (activeTab === 'runs') {
      fetchRuns();
    }
  }, [activeTab, fetchRuns]);

  useEffect(() => {
    if (activeTab === 'runs' && selectedRunId) {
      fetchPromptRuns();
    }
  }, [activeTab, fetchPromptRuns, selectedRunId]);

  useEffect(() => {
    if (activeTab !== 'runs') return;
    if (!selectedRunId) return;
    if (selectedRunStatus !== 'pending' && selectedRunStatus !== 'processing') return;
    const interval = window.setInterval(() => {
      void fetchRuns();
      void fetchPromptRuns();
    }, 3000);
    return () => window.clearInterval(interval);
  }, [activeTab, fetchPromptRuns, fetchRuns, selectedRunId, selectedRunStatus]);

  const selectedListItem = useMemo(
    () => items.find((item) => item.eval_id === selectedEvalId) ?? null,
    [items, selectedEvalId],
  );

  const handlePromptChange = useCallback((promptId: string, field: 'name' | 'prompt_text' | 'expected_output', value: string) => {
    setPrompts((current) => current.map((prompt) => (
      prompt.id === promptId ? { ...prompt, [field]: value } : prompt
    )));
  }, []);

  const handleSave = useCallback(async () => {
    let normalizedPrompts: EvalPromptInput[];
    try { normalizedPrompts = toPromptPayload(prompts); }
    catch (err) { setError(err instanceof Error ? err.message : 'Invalid expected output JSON'); return; }
    if (!name.trim()) {
      setError('Eval name is required.');
      return;
    }
    if (!agentId) {
      setError('Choose an agent.');
      return;
    }
    if (!normalizedPrompts.length) {
      setError('Add at least one prompt.');
      return;
    }
    setSaving(true);
    setError(null);
    try {
      if (selectedEvalId) {
        const payload: EvalUpdatePayload = {
          name: name.trim(),
          description: description.trim(),
          agent_id: agentId,
          prompts: normalizedPrompts,
        };
        const detail = await api.update(selectedEvalId, payload);
        hydrateForm(detail);
      } else {
        const payload: EvalCreatePayload = {
          name: name.trim(),
          description: description.trim(),
          agent_id: agentId,
          prompts: normalizedPrompts,
        };
        const detail = await api.create(payload);
        hydrateForm(detail);
      }
      await fetchItems();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save eval');
    } finally {
      setSaving(false);
    }
  }, [api, agentId, description, fetchItems, hydrateForm, name, prompts, selectedEvalId]);

  const handleDelete = useCallback(async () => {
    if (!selectedEvalId) return;
    setSaving(true);
    setError(null);
    try {
      await api.remove(selectedEvalId);
      resetForm();
      await fetchItems();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to delete eval');
    } finally {
      setSaving(false);
    }
  }, [api, fetchItems, resetForm, selectedEvalId]);

  const handleRunNow = useCallback(async () => {
    if (!selectedEvalId) return;
    setRunning(true);
    setError(null);
    try {
      setActiveTab('runs');
      const run = await api.run(selectedEvalId, workerCount);
      setSelectedRun(run);
      setRunsPage(1);
      await fetchRuns();
      await fetchPromptRuns();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to start eval run');
    } finally {
      setRunning(false);
    }
  }, [api, fetchPromptRuns, fetchRuns, selectedEvalId, workerCount]);

  if (showResearchResults) return <ResearchEvaluationResults onPlatform={() => setShowResearchResults(false)} />;

  return (
    <div className="flex h-full min-h-0 overflow-hidden bg-[var(--alias-surface-canvas)]">
      <aside className="flex w-[320px] shrink-0 flex-col border-r border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)]">
        <div className="space-y-3 border-b border-[var(--alias-border-subtle)] p-4">
          <div className="flex items-center justify-between gap-3">
            <div>
              <h1 className="text-[16px] font-semibold text-[var(--alias-text---icons-primary)]">Platform evaluations</h1>
              <button className="text-xs text-blue-600 underline" onClick={() => setShowResearchResults(true)}>Research benchmark results</button>
              {!isUserScope && <a className="text-xs underline" href={apiUrl('/research/evaluations')} target="_blank" rel="noreferrer">Research benchmark reports</a>}
              <p className="text-[12px] text-[var(--alias-text---icons-secondary)]">
                {isUserScope
                  ? 'Your private evals — only visible to you.'
                  : 'Admin-only eval definitions and runs.'}
              </p>
            </div>
            <button
              type="button"
              onClick={resetForm}
              className="inline-flex items-center gap-2 rounded-[10px] border border-[var(--alias-border-subtle)] px-3 py-2 text-[12px] font-medium text-[var(--alias-text---icons-secondary)] transition-colors hover:bg-[var(--alias-surface-subtle)]"
            >
              <Plus className="size-4" />
              New
            </button>
          </div>
          <div className="flex items-center gap-2">
            <input
              value={search}
              onChange={(event) => {
                setSearch(event.target.value);
                setPage(1);
              }}
              placeholder="Search evals"
              className="h-10 min-w-0 flex-1 rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] px-3 text-[13px] text-[var(--alias-text---icons-primary)] focus:outline-none focus:ring-1 focus:ring-[var(--alias-border-focus)]"
            />
            <button
              type="button"
              onClick={() => void fetchItems()}
              className="inline-flex h-10 w-10 items-center justify-center rounded-[10px] border border-[var(--alias-border-subtle)] text-[var(--alias-text---icons-secondary)] transition-colors hover:bg-[var(--alias-surface-subtle)]"
            >
              <RefreshCcw className={`size-4 ${loading ? 'animate-spin' : ''}`} />
            </button>
          </div>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto themed-scrollbar">
          {loading ? (
            <div className="flex items-center justify-center px-4 py-8 text-[13px] text-[var(--alias-text---icons-secondary)]">
              Loading evals...
            </div>
          ) : items.length === 0 ? (
            <div className="px-4 py-8 text-[13px] text-[var(--alias-text---icons-secondary)]">
              No evals yet. Create one to start running prompt sets against real conversations.
            </div>
          ) : (
            <div className="p-3">
              {items.map((item) => {
                const active = item.eval_id === selectedEvalId;
                return (
                  <button
                    key={item.eval_id}
                    type="button"
                    onClick={() => {
                      setIsCreatingNew(false);
                      setSelectedEvalId(item.eval_id);
                    }}
                    className={`mb-2 flex w-full flex-col rounded-[14px] border px-4 py-3 text-left transition-colors ${
                      active
                        ? 'border-[var(--alias-border-focus)] bg-[var(--alias-fill-info-soft)]'
                        : 'border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] hover:bg-[var(--alias-surface-subtle)]'
                    }`}
                  >
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <div className="truncate text-[13px] font-semibold text-[var(--alias-text---icons-primary)]">
                          {item.name}
                        </div>
                        <div className="mt-1 line-clamp-2 text-[12px] text-[var(--alias-text---icons-secondary)]">
                          {item.description || 'No description'}
                        </div>
                      </div>
                      {!item.is_active && (
                        <span className="inline-flex rounded-full bg-[var(--alias-surface-subtle)] px-2 py-0.5 text-[10px] font-medium text-[var(--alias-text---icons-secondary)]">
                          inactive
                        </span>
                      )}
                    </div>
                    <div className="mt-3 flex items-center justify-between gap-2 text-[11px] text-[var(--alias-text---icons-tertiary)]">
                      <span>{item.prompt_count} prompts</span>
                      <span>{item.agent_id}</span>
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </div>
        <PaginationControls
          page={page}
          totalPages={totalPages}
          totalCount={totalCount}
          pageSize={pageSize}
          itemLabel="evals"
          onPageChange={setPage}
        />
      </aside>

      <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
        <div className="flex items-center justify-between gap-3 border-b border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] px-5 py-4">
          <div className="min-w-0">
            <div className="text-[12px] uppercase tracking-wide text-[var(--alias-text---icons-tertiary)]">
              {selectedListItem ? 'Selected eval' : 'New eval'}
            </div>
            <h2 className="truncate text-[16px] font-semibold text-[var(--alias-text---icons-primary)]">
              {selectedListItem?.name ?? 'Create evaluation'}
            </h2>
          </div>
          <div className="flex items-center gap-2">
            {selectedEvalId && (
              <>
                <label className="flex items-center gap-2 rounded-[10px] border border-[var(--alias-border-subtle)] px-3 py-2 text-[12px] text-[var(--alias-text---icons-secondary)]">
                  Workers
                  <input
                    type="number"
                    min={1}
                    max={20}
                    value={workerCount}
                    onChange={(event) => setWorkerCount(Math.max(1, Math.min(20, Number(event.target.value) || 1)))}
                    className="h-7 w-16 rounded-[8px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] px-2 text-[12px] text-[var(--alias-text---icons-primary)] focus:outline-none"
                  />
                </label>
                <button
                  type="button"
                  onClick={() => void handleRunNow()}
                  disabled={running}
                  className="inline-flex items-center gap-2 rounded-[10px] bg-[var(--alias-fill-info-soft)] px-3 py-2 text-[12px] font-medium text-[var(--alias-border-focus)] transition-colors hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-60"
                >
                  {running ? <Loader2 className="size-4 animate-spin" /> : <Play className="size-4" />}
                  Run eval
                </button>
                <button
                  type="button"
                  onClick={() => void handleDelete()}
                  disabled={saving}
                  className="inline-flex items-center gap-2 rounded-[10px] border border-[var(--alias-border-subtle)] px-3 py-2 text-[12px] font-medium text-[var(--alias-text---icons-secondary)] transition-colors hover:bg-[var(--alias-surface-subtle)] disabled:cursor-not-allowed disabled:opacity-60"
                >
                  <Trash2 className="size-4" />
                  Deactivate
                </button>
              </>
            )}
          </div>
        </div>

        <div className="flex items-center gap-2 border-b border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] px-5 py-3">
          {(['definition', 'runs'] as const).map((tab) => (
            <button
              key={tab}
              type="button"
              onClick={() => setActiveTab(tab)}
              className={`rounded-[10px] px-3 py-1.5 text-[12px] font-medium transition-colors ${
                activeTab === tab
                  ? 'bg-[var(--alias-fill-info-soft)] text-[var(--alias-border-focus)]'
                  : 'text-[var(--alias-text---icons-secondary)] hover:bg-[var(--alias-surface-subtle)]'
              }`}
            >
              {tab === 'definition' ? 'Definition' : 'Runs'}
            </button>
          ))}
        </div>

        {error && (
          <div className="border-b border-[var(--alias-border-subtle)] bg-red-50 px-5 py-3 text-[13px] text-red-700 dark:bg-red-950/20 dark:text-red-300">
            {error}
          </div>
        )}

        <div className="min-h-0 flex-1 overflow-hidden p-5">
          {activeTab === 'definition' ? (
            <EvalForm
              name={name}
              description={description}
              agentId={agentId}
              prompts={prompts}
              agents={agents}
              saving={saving}
              onNameChange={setName}
              onDescriptionChange={setDescription}
              onAgentChange={setAgentId}
              onPromptChange={handlePromptChange}
              onPromptAdd={() => setPrompts((current) => [...current, emptyPrompt()])}
              onPromptRemove={(promptId) => {
                setPrompts((current) => (
                  current.length <= 1 ? current : current.filter((prompt) => prompt.id !== promptId)
                ));
              }}
              onSave={() => void handleSave()}
            />
          ) : (
            <div className="grid h-full min-h-0 gap-5 xl:grid-cols-[minmax(320px,360px)_minmax(0,1fr)]">
              <div className="flex min-h-0 flex-col overflow-hidden rounded-[16px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)]">
                <div className="flex items-center justify-between gap-3 border-b border-[var(--alias-border-subtle)] px-5 py-4">
                  <div>
                    <h2 className="text-[16px] font-semibold text-[var(--alias-text---icons-primary)]">Runs</h2>
                    <p className="text-[12px] text-[var(--alias-text---icons-secondary)]">
                      Launches of this eval with configurable parallel workers.
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => void fetchRuns()}
                    className="inline-flex h-9 w-9 items-center justify-center rounded-[10px] border border-[var(--alias-border-subtle)] text-[var(--alias-text---icons-secondary)] transition-colors hover:bg-[var(--alias-surface-subtle)]"
                  >
                    <RefreshCcw className={`size-4 ${runsLoading ? 'animate-spin' : ''}`} />
                  </button>
                </div>
                <div className="min-h-0 flex-1 overflow-y-auto p-3 themed-scrollbar">
                  {!selectedEvalId ? (
                    <div className="px-3 py-6 text-[13px] text-[var(--alias-text---icons-secondary)]">
                      Save or select an eval to see runs.
                    </div>
                  ) : runs.length === 0 && !runsLoading ? (
                    <div className="px-3 py-6 text-[13px] text-[var(--alias-text---icons-secondary)]">
                      No runs yet.
                    </div>
                  ) : (
                    runs.map((run) => (
                      <button
                        key={run.run_id}
                        type="button"
                        onClick={() => {
                          setSelectedRun(run);
                          setPromptRunsPage(1);
                        }}
                        className={`mb-2 flex w-full flex-col rounded-[14px] border px-4 py-3 text-left transition-colors ${
                          selectedRun?.run_id === run.run_id
                            ? 'border-[var(--alias-border-focus)] bg-[var(--alias-fill-info-soft)]'
                            : 'border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] hover:bg-[var(--alias-surface-subtle)]'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-3">
                          <div className="text-[13px] font-semibold text-[var(--alias-text---icons-primary)]">
                            {formatTime(run.created_at)}
                          </div>
                          <RunStatusBadge value={run.status} />
                        </div>
                        <div className="mt-2 text-[12px] text-[var(--alias-text---icons-secondary)]">
                          {run.completed_prompt_count}/{run.total_prompts} completed, {run.failed_prompt_count} failed
                        </div>
                        <div className="mt-1 text-[11px] text-[var(--alias-text---icons-tertiary)]">
                          workers: {run.worker_count}
                        </div>
                      </button>
                    ))
                  )}
                </div>
                <PaginationControls
                  page={runsPage}
                  totalPages={runTotalPages}
                  totalCount={runsTotalCount}
                  pageSize={runsPageSize}
                  itemLabel="runs"
                  onPageChange={setRunsPage}
                />
              </div>

              <div className="flex min-h-0 flex-col overflow-hidden rounded-[16px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)]">
                <div className="border-b border-[var(--alias-border-subtle)] px-5 py-4">
                  <div className="flex items-center justify-between gap-3">
                    <div>
                      <h2 className="text-[16px] font-semibold text-[var(--alias-text---icons-primary)]">Prompt results</h2>
                      <p className="text-[12px] text-[var(--alias-text---icons-secondary)]">
                        Each row links to the exact chat conversation created by that prompt run.
                      </p>
                    </div>
                    {selectedRun && (
                      <button
                        type="button"
                        onClick={() => void fetchPromptRuns()}
                        className="inline-flex h-9 w-9 items-center justify-center rounded-[10px] border border-[var(--alias-border-subtle)] text-[var(--alias-text---icons-secondary)] transition-colors hover:bg-[var(--alias-surface-subtle)]"
                      >
                        <RefreshCcw className={`size-4 ${promptRunsLoading ? 'animate-spin' : ''}`} />
                      </button>
                    )}
                  </div>
                  {selectedRun && (
                    <div className="mt-3 flex flex-wrap items-center gap-3 text-[12px] text-[var(--alias-text---icons-secondary)]">
                      <RunStatusBadge value={selectedRun.status} />
                      <span>
                        Workspace: <span className="font-mono text-[11px]">{formatOptionalValue(selectedRun.workspace_id)}</span>
                      </span>
                      <span>Started: {formatTime(selectedRun.started_at)}</span>
                      <span>Completed: {formatTime(selectedRun.completed_at)}</span>
                    </div>
                  )}
                </div>
                <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4 themed-scrollbar">
                  {!selectedRun ? (
                    <div className="py-8 text-[13px] text-[var(--alias-text---icons-secondary)]">
                      Select a run to inspect prompt-level results.
                    </div>
                  ) : promptRuns.length === 0 && !promptRunsLoading ? (
                    <div className="py-8 text-[13px] text-[var(--alias-text---icons-secondary)]">
                      No prompt runs to display yet.
                    </div>
                  ) : (
                    <div className="space-y-3">
                      {promptRuns.map((promptRun) => (
                        <div
                          key={promptRun.prompt_run_id}
                          className="rounded-[14px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] p-4"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-3">
                            <div>
                              <div className="text-[13px] font-semibold text-[var(--alias-text---icons-primary)]">
                                {promptRun.prompt_name || `Prompt ${promptRun.position + 1}`}
                              </div>
                              <div className="mt-1 text-[12px] text-[var(--alias-text---icons-secondary)]">
                                {promptRun.prompt_text}
                              </div>
                            </div>
                            <div className="flex items-center gap-2">
                              <RunStatusBadge value={promptRun.status} />
                              {promptRun.conversation_id && (
                                <a
                                  href={`#/chat/${promptRun.conversation_id}`}
                                  className="inline-flex items-center gap-1 rounded-[10px] border border-[var(--alias-border-subtle)] px-3 py-1.5 text-[12px] font-medium text-[var(--alias-text---icons-secondary)] transition-colors hover:bg-[var(--alias-surface-subtle)]"
                                >
                                  Open chat
                                  <ExternalLink className="size-3.5" />
                                </a>
                              )}
                            </div>
                          </div>
                          <div className="mt-3 flex flex-wrap items-center gap-3 text-[11px] text-[var(--alias-text---icons-tertiary)]">
                            <span>
                              Workspace: <span className="font-mono">{formatOptionalValue(selectedRun?.workspace_id)}</span>
                            </span>
                            {promptRun.conversation_id && (
                              <span>
                                Conversation: <span className="font-mono">{promptRun.conversation_id}</span>
                              </span>
                            )}
                            {promptRun.request_id && (
                              <span>
                                Request: <span className="font-mono">{promptRun.request_id}</span>
                              </span>
                            )}
                          </div>
                          <div className="mt-3 grid gap-3 text-[12px] text-[var(--alias-text---icons-tertiary)] sm:grid-cols-2">
                            <div>Started: {formatTime(promptRun.started_at)}</div>
                            <div>Completed: {formatTime(promptRun.completed_at)}</div>
                          </div>
                          {Boolean(promptRun.expected_output || promptRun.meta?.expected_output) && (
                            <details className="mt-3 rounded-[12px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] p-3">
                              <summary className="cursor-pointer text-[12px] font-semibold">Expected output (frozen for this run)</summary>
                              <pre className="mt-2 max-h-80 overflow-auto whitespace-pre-wrap text-[11px]">{JSON.stringify(promptRun.expected_output ?? promptRun.meta.expected_output, null, 2)}</pre>
                            </details>
                          )}
                          {typeof promptRun.meta?.research_report === 'string' && (
                            <a className="text-sm underline" href={promptRun.meta.research_report} target="_blank" rel="noreferrer">Open product matching and evidence report</a>
                          )}
                          {promptRun.final_output && (
                            <div className="mt-3 rounded-[12px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] p-3">
                              <div className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-[var(--alias-text---icons-tertiary)]">
                                Final output
                              </div>
                              <div className="whitespace-pre-wrap text-[12px] text-[var(--alias-text---icons-secondary)]">
                                {promptRun.final_output}
                              </div>
                            </div>
                          )}
                          {promptRun.error_message && (
                            <div className="mt-3 rounded-[12px] border border-red-200 bg-red-50 p-3 text-[12px] text-red-700 dark:border-red-900/50 dark:bg-red-950/20 dark:text-red-300">
                              {promptRun.error_message}
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
                <PaginationControls
                  page={promptRunsPage}
                  totalPages={promptRunTotalPages}
                  totalCount={promptRunsTotalCount}
                  pageSize={promptRunsPageSize}
                  itemLabel="prompt runs"
                  onPageChange={setPromptRunsPage}
                />
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
