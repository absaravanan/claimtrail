import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { ArrowLeft, Check, Copy, ExternalLink, Eye, Lock, MessageSquare, Pencil, Plus, RefreshCcw, Search, Trash2, X } from 'lucide-react';
import {
  createAdminAgent,
  createUserAgent,
  deleteAdminAgent,
  deleteUserAgent,
  getAdminAgent,
  getUserAgent,
  listAgentDefinitions,
  listAgentToolCatalog,
  listUserAgentToolCatalog,
  listUserAgents,
  updateAdminAgent,
  updateUserAgent,
  type AgentCreatePayload,
  type AgentDetail,
  type AgentRuntimeKind,
  type AgentToolCatalogItem,
  type AgentUpdatePayload,
  type PaginatedResult,
} from '../../api/admin';
import { apiUrl } from '../../api/client';
import { MarkdownPreview } from '../shared/MarkdownPreview';
import { useAuthStore } from '../../stores/authStore';
import { useThemeStore } from '../../stores/themeStore';
import { subscribeAgentPlaygroundRefresh, triggerAgentPlaygroundRefresh } from '../../utils/adminRefresh';
import { uuidv4 } from '../../utils/uuid';

export type AgentManagerScope = 'admin' | 'user';

type EditorMode = 'list' | 'create' | 'edit';
type AgentFormPayload = AgentCreatePayload | AgentUpdatePayload;
type PromptViewMode = 'preview' | 'edit';

interface AgentApi {
  list: (opts: {
    page?: number;
    page_size?: number;
    is_active?: boolean;
    q?: string;
  }) => Promise<PaginatedResult<AgentDetail>>;
  get: (agentId: string) => Promise<AgentDetail>;
  create: (payload: AgentCreatePayload) => Promise<AgentDetail>;
  update: (agentId: string, payload: AgentUpdatePayload) => Promise<AgentDetail>;
  delete: (agentId: string) => Promise<void>;
  listTools: () => Promise<AgentToolCatalogItem[]>;
}

const AGENT_API: Record<AgentManagerScope, AgentApi> = {
  admin: {
    list: listAgentDefinitions,
    get: getAdminAgent,
    create: createAdminAgent,
    update: updateAdminAgent,
    delete: deleteAdminAgent,
    listTools: listAgentToolCatalog,
  },
  user: {
    list: (opts) => listUserAgents({ ...opts, include_defaults: true }),
    get: getUserAgent,
    create: createUserAgent,
    update: updateUserAgent,
    delete: deleteUserAgent,
    listTools: listUserAgentToolCatalog,
  },
};

const RUNTIME_KIND_OPTIONS: Array<{ value: AgentRuntimeKind; label: string }> = [
  { value: 'direct', label: 'Direct' },
  { value: 'memory_extraction', label: 'Memory Extraction' },
  { value: 'structured_followup', label: 'Structured Follow-up' },
  { value: 'structured_title', label: 'Structured Title' },
  { value: 'supervisor', label: 'Supervisor' },
];

const REQUEST_MODEL_OPTIONS = [
  { value: 'conversation', label: 'Conversation' },
  { value: 'memory_extraction_job', label: 'Memory Extraction Job' },
];

function buildInvokePayloadExample(agent: AgentDetail): Record<string, unknown> {
  if (agent.request_model_key === 'browser_message') {
    return {
      messages: [
        {
          role: 'user',
          content: 'Open the site and upload the latest product sheet.',
        },
      ],
      start_url: 'https://example.com/login',
      stream: false,
    };
  }

  if (agent.request_model_key === 'memory_extraction_job') {
    return {
      source_request_id: 'req_123',
      conversation_id: 'conv_123',
      trigger_type: 'conversation_end',
      trigger_ref: 'manual-test',
      trigger_agent_id: 'supervisor',
    };
  }

  return {
    messages: [
      {
        role: 'user',
        content: `Run ${agent.name} for this test request.`,
      },
    ],
    stream: false,
  };
}

function buildInvokeCurlExample(agent: AgentDetail): string {
  const payload = JSON.stringify(buildInvokePayloadExample(agent), null, 2);
  const invokeUrl = apiUrl(`/agents/${agent.agent_id}/invoke`);

  return [
    'AUTH_TOKEN="your-business-api-token"',
    '',
    `curl -X POST "${invokeUrl}" \\`,
    '  -H "Authorization: Bearer $AUTH_TOKEN" \\',
    '  -H "Content-Type: application/json" \\',
    `  -d '${payload}'`,
  ].join('\n');
}

function AgentInvokeDocs({ agent }: { agent: AgentDetail }) {
  const curlExample = useMemo(() => buildInvokeCurlExample(agent), [agent]);
  const [isCurlOpen, setIsCurlOpen] = useState(false);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    setIsCurlOpen(false);
    setCopied(false);
  }, [agent.agent_id]);

  const handleCopyCurl = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(curlExample);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch (error) {
      console.error('Failed to copy curl example', error);
    }
  }, [curlExample]);

  return (
    <>
      <button
        type="button"
        onClick={() => setIsCurlOpen(true)}
        className="rounded-[10px] border border-[var(--alias-border-subtle)] px-3 py-2 text-[12px] font-medium text-[var(--alias-text---icons-primary)] hover:bg-[var(--alias-surface-subtle)]"
      >
        Curl
      </button>

      {isCurlOpen ? (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-6">
          <div className="max-h-[80vh] w-full max-w-4xl overflow-hidden rounded-[16px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] shadow-xl">
            <div className="flex items-start justify-between gap-3 border-b border-[var(--alias-border-subtle)] px-4 py-3">
              <div className="rounded-full bg-[var(--alias-surface-subtle)] px-2 py-0.5 font-mono text-[11px] text-[var(--alias-text---icons-tertiary)]">
                {agent.request_model_key}
              </div>
              <button
                type="button"
                onClick={() => setIsCurlOpen(false)}
                className="rounded-[10px] p-2 text-[var(--alias-text---icons-tertiary)] hover:bg-[var(--alias-surface-subtle)]"
                aria-label="Close curl dialog"
              >
                <X className="size-4" />
              </button>
            </div>
            <div className="flex items-center justify-end gap-2 border-b border-[var(--alias-border-subtle)] px-4 py-3">
              <button
                type="button"
                onClick={() => void handleCopyCurl()}
                className="inline-flex items-center gap-2 rounded-[10px] border border-[var(--alias-border-subtle)] px-3 py-2 text-[12px] font-medium text-[var(--alias-text---icons-secondary)] hover:bg-[var(--alias-surface-subtle)]"
              >
                {copied ? <Check className="size-3.5" /> : <Copy className="size-3.5" />}
                {copied ? 'Copied' : 'Copy'}
              </button>
            </div>
            <div className="overflow-auto p-4">
              <pre className="overflow-x-auto rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] p-3 text-[12px] leading-5 text-[var(--alias-text---icons-primary)]">
                <code>{curlExample}</code>
              </pre>
            </div>
          </div>
        </div>
      ) : null}
    </>
  );
}

function buildAgentPlaygroundIframeSrc(args: {
  conversationId: string;
  agentId: string;
  workspaceId: string;
  userId: string;
  email: string;
  userName?: string | null;
  avatarUrl?: string | null;
  apiBase?: string | null;
  theme?: string | null;
}): string {
  const params = new URLSearchParams({
    workspaceId: args.workspaceId,
    userId: args.userId,
    email: args.email,
    lockedAgentId: args.agentId,
  });

  if (args.userName) params.set('userName', args.userName);
  if (args.avatarUrl) params.set('avatarUrl', args.avatarUrl);
  if (args.apiBase) params.set('apiBase', args.apiBase);
  if (args.theme) params.set('theme', args.theme);
  if (typeof window !== 'undefined') {
    params.set('parentOrigin', window.location.origin);
  }

  return `${window.location.pathname}?${params.toString()}#/chat/${args.conversationId}`;
}

function buildLangfuseTraceUrl(threadId?: string | null): string {
  if (!threadId) return '#';
  return `https://cloud.langfuse.com/project/cmictgoql0048ad08f2094hh3/traces?filter=metadata%3BstringObject%3Bthread_id%3B%3D%3B${encodeURIComponent(threadId)}`;
}

function AgentPlayground({ agent }: { agent: AgentDetail }) {
  const workspaceId = useAuthStore((state) => state.workspaceId);
  const userId = useAuthStore((state) => state.userId);
  const email = useAuthStore((state) => state.email);
  const userName = useAuthStore((state) => state.userName);
  const avatarUrl = useAuthStore((state) => state.avatarUrl);
  const apiBase = useAuthStore((state) => state.apiBase);
  const theme = useThemeStore((state) => state.theme);

  const [conversationId, setConversationId] = useState(() => uuidv4());
  const [frameVersion, setFrameVersion] = useState(0);

  useEffect(() => {
    setConversationId(uuidv4());
    setFrameVersion(0);
  }, [agent.agent_id]);

  const canUsePlayground =
    Boolean(workspaceId && userId && email) && agent.runtime_kind !== 'browser';

  const iframeSrc = useMemo(() => {
    if (!workspaceId || !userId || !email) return null;
    return buildAgentPlaygroundIframeSrc({
      conversationId,
      agentId: agent.agent_id,
      workspaceId,
      userId,
      email,
      userName,
      avatarUrl,
      apiBase,
      theme,
    });
  }, [agent.agent_id, apiBase, avatarUrl, conversationId, email, theme, userId, userName, workspaceId]);

  const standalonePlaygroundUrl = useMemo(() => {
    if (!iframeSrc || typeof window === 'undefined') return null;
    return new URL(iframeSrc, window.location.origin).toString();
  }, [iframeSrc]);

  const handleReset = useCallback(() => {
    setConversationId(uuidv4());
    setFrameVersion((current) => current + 1);
  }, []);

  const handleReload = useCallback(() => {
    setFrameVersion((current) => current + 1);
  }, []);

  useEffect(() => subscribeAgentPlaygroundRefresh(handleReload), [handleReload]);

  if (agent.runtime_kind === 'browser') {
    return (
      <section className="rounded-[12px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] p-4">
        <div className="flex items-center gap-2">
          <MessageSquare className="size-4 text-[var(--alias-text---icons-tertiary)]" />
          <h3 className="text-[13px] font-medium text-[var(--alias-text---icons-primary)]">Agent Playground</h3>
        </div>
        <p className="mt-2 text-[12px] text-[var(--alias-text---icons-secondary)]">
          Browser agents are excluded from this playground because they require extra browser-specific inputs and session handling.
        </p>
      </section>
    );
  }

  return (
    <section className="w-full max-w-[1048px] rounded-[12px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] p-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <MessageSquare className="size-4 text-[var(--alias-text---icons-tertiary)]" />
            <h3 className="text-[13px] font-medium text-[var(--alias-text---icons-primary)]">Agent Playground</h3>
          </div>
        </div>
        <div className="flex max-w-full flex-wrap items-center gap-2">
          <span className="max-w-full break-all rounded-full bg-[var(--alias-surface-subtle)] px-2 py-0.5 font-mono text-[11px] text-[var(--alias-text---icons-tertiary)]">
            {conversationId}
          </span>
          <button
            type="button"
            onClick={handleReset}
            title="New Chat"
            aria-label="New Chat"
            className="rounded-[10px] border border-[var(--alias-border-subtle)] p-2 text-[var(--alias-text---icons-secondary)] hover:bg-[var(--alias-surface-subtle)]"
          >
            <Plus className="size-4" />
          </button>
          <a
            href={buildLangfuseTraceUrl(conversationId)}
            target="_blank"
            rel="noreferrer"
            title="View Trace"
            aria-label="View Trace"
            className="rounded-[10px] border border-[var(--alias-border-subtle)] p-2 text-[var(--alias-text---icons-secondary)] hover:bg-[var(--alias-surface-subtle)]"
          >
            <Eye className="size-4" />
          </a>
          <button
            type="button"
            onClick={handleReload}
            title="Reload Iframe"
            aria-label="Reload Iframe"
            className="rounded-[10px] border border-[var(--alias-border-subtle)] p-2 text-[var(--alias-text---icons-secondary)] hover:bg-[var(--alias-surface-subtle)]"
          >
            <RefreshCcw className="size-4" />
          </button>
          {standalonePlaygroundUrl ? (
            <a
              href={standalonePlaygroundUrl}
              target="_blank"
              rel="noreferrer"
              title="Open Standalone"
              aria-label="Open Standalone"
              className="rounded-[10px] border border-[var(--alias-border-subtle)] p-2 text-[var(--alias-text---icons-secondary)] hover:bg-[var(--alias-surface-subtle)]"
            >
              <ExternalLink className="size-4" />
            </a>
          ) : null}
        </div>
      </div>

      {!canUsePlayground ? (
        <div className="mt-3 rounded-[10px] border border-[var(--alias-border-warning)] bg-[var(--alias-surface-warning)] px-3 py-2 text-[12px] text-[var(--alias-text---icons-warningcont)]">
          Workspace, user, or email context is missing, so the embedded playground cannot boot from this session.
        </div>
      ) : null}

      {iframeSrc ? (
        <iframe
          key={`${agent.agent_id}:${conversationId}:${frameVersion}`}
          src={iframeSrc}
          title={`${agent.name} playground`}
          className="mt-3 h-[620px] w-full rounded-[12px] border border-[var(--alias-border-subtle)] bg-white"
        />
      ) : null}
    </section>
  );
}

function ToolSelector({
  title,
  tools,
  selectedToolIds,
  onToggle,
  readOnly = false,
}: {
  title: string;
  tools: AgentToolCatalogItem[];
  selectedToolIds: string[];
  onToggle: (toolId: string, checked: boolean) => void;
  readOnly?: boolean;
}) {
  return (
    <section className="flex w-full min-w-0 flex-col space-y-3 overflow-hidden rounded-[12px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] p-4 xl:h-[420px]">
      <div>
        <h3 className="text-[13px] font-medium text-[var(--alias-text---icons-primary)]">{title}</h3>
        <p className="mt-1 text-[12px] text-[var(--alias-text---icons-tertiary)]">
          Select the fixed code-backed tools this agent can use.
        </p>
      </div>
      <div className="themed-scrollbar min-h-0 flex-1 space-y-2 overflow-y-auto pr-1">
        {tools.length === 0 ? (
          <p className="text-[12px] text-[var(--alias-text---icons-tertiary)]">No tools available.</p>
        ) : (
          tools.map((tool) => {
            const checked = selectedToolIds.includes(tool.tool_id);
            return (
              <label
                key={tool.tool_id}
                className="flex min-w-0 items-start gap-3 overflow-hidden rounded-[10px] border border-[var(--alias-border-subtle)] px-3 py-2"
              >
                <input
                  type="checkbox"
                  checked={checked}
                  disabled={readOnly}
                  onChange={(event) => onToggle(tool.tool_id, event.target.checked)}
                  className="mt-0.5 shrink-0 rounded border-[var(--alias-border-subtle)]"
                />
                <div className="min-w-0 flex-1">
                  <div className="truncate text-[13px] font-medium text-[var(--alias-text---icons-primary)]">{tool.name}</div>
                  <div className="break-all font-mono text-[11px] text-[var(--alias-text---icons-tertiary)]">{tool.tool_id}</div>
                  {tool.description ? (
                    <p className="mt-1 break-words text-[12px] text-[var(--alias-text---icons-secondary)]">{tool.description}</p>
                  ) : null}
                </div>
              </label>
            );
          })
        )}
      </div>
    </section>
  );
}

function AgentForm({
  initial,
  toolCatalog,
  onSave,
  onCancel,
  saving,
  scope,
  readOnly = false,
}: {
  initial?: AgentDetail | null;
  toolCatalog: AgentToolCatalogItem[];
  onSave: (payload: AgentFormPayload) => void;
  onCancel: () => void;
  saving: boolean;
  scope: AgentManagerScope;
  readOnly?: boolean;
}) {
  const [name, setName] = useState(initial?.name ?? '');
  const [description, setDescription] = useState(initial?.description ?? '');
  const [prompt, setPrompt] = useState(initial?.prompt ?? '');
  const [promptViewMode, setPromptViewMode] = useState<PromptViewMode>('preview');
  const promptTextareaRef = useRef<HTMLTextAreaElement | null>(null);
  const [runtimeKind, setRuntimeKind] = useState<AgentRuntimeKind>(initial?.runtime_kind ?? 'direct');
  const [requestModelKey, setRequestModelKey] = useState(initial?.request_model_key ?? 'conversation');
  const [messageName, setMessageName] = useState(initial?.message_name ?? '');
  const [showInSupervisor, setShowInSupervisor] = useState(initial?.show_in_supervisor ?? true);
  const [allowBackgroundRun, setAllowBackgroundRun] = useState(initial?.allow_background_run ?? false);
  const [isPublic, setIsPublic] = useState(initial?.is_public ?? false);
  const [structuredResponseKey, setStructuredResponseKey] = useState(initial?.structured_response_key ?? '');
  const [structuredResponseSourceKey, setStructuredResponseSourceKey] = useState(
    initial?.structured_response_source_key ?? '',
  );
  const [selectedToolIds, setSelectedToolIds] = useState<string[]>(initial?.tool_ids ?? []);

  const inputClass =
    'h-10 min-w-0 w-full rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] px-3 text-[13px] text-[var(--alias-text---icons-primary)] placeholder:text-[var(--alias-text---icons-tertiary)] focus:outline-none focus:ring-1 focus:ring-[var(--alias-border-focus)] disabled:opacity-60';

  const localTools = useMemo(() => toolCatalog.filter((tool) => tool.tool_type === 'local'), [toolCatalog]);
  const mcpTools = useMemo(() => toolCatalog.filter((tool) => tool.tool_type === 'mcp'), [toolCatalog]);

  const toggleTool = (toolId: string, checked: boolean) => {
    setSelectedToolIds((current) =>
      checked ? Array.from(new Set([...current, toolId])) : current.filter((value) => value !== toolId),
    );
  };

  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    if (readOnly) return;
    const payload: AgentFormPayload = {
      name,
      description,
      prompt,
      runtime_kind: runtimeKind,
      request_model_key: requestModelKey,
      message_name: messageName || undefined,
      structured_response_key: structuredResponseKey || undefined,
      structured_response_source_key: structuredResponseSourceKey || undefined,
      allow_background_run: allowBackgroundRun,
      show_in_supervisor: showInSupervisor,
      tool_ids: selectedToolIds,
    };
    if (scope === 'admin') {
      (payload as AgentCreatePayload).is_public = isPublic;
    }
    onSave(payload);
  };

  useLayoutEffect(() => {
    if (promptViewMode !== 'edit') return;
    const textarea = promptTextareaRef.current;
    if (!textarea) return;

    textarea.style.height = 'auto';
    textarea.style.height = `${textarea.scrollHeight}px`;
  }, [prompt, promptViewMode]);

  return (
    <form
      onSubmit={handleSubmit}
      className="flex min-h-full min-w-0 flex-col gap-4"
    >
      {readOnly ? (
        <div className="flex items-center gap-2 rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] px-3 py-2 text-[12px] text-[var(--alias-text---icons-secondary)]">
          <Lock className="size-3.5" />
          This is a default agent managed by your admin. You can preview its configuration but cannot edit it.
        </div>
      ) : null}
      <div className="grid min-w-0 gap-4 xl:grid-cols-2 2xl:grid-cols-[minmax(0,340px)_minmax(0,340px)_minmax(0,340px)] xl:items-stretch xl:justify-start">
        <section className="flex w-full min-w-0 flex-col overflow-hidden rounded-[12px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] p-4 xl:h-[420px]">
          <div className="shrink-0">
            <h3 className="text-[13px] font-medium text-[var(--alias-text---icons-primary)]">Name & Details</h3>
            <p className="mt-1 text-[12px] text-[var(--alias-text---icons-tertiary)]">
              Core runtime, visibility, and response settings for this agent.
            </p>
          </div>
          <div className="themed-scrollbar mt-3 min-h-0 flex-1 space-y-4 overflow-y-auto pr-1">
            <div className="min-w-0">
              <label className="mb-1 block text-[12px] font-medium text-[var(--alias-text---icons-secondary)]">Name</label>
              <input className={inputClass} value={name} disabled={readOnly} onChange={(event) => setName(event.target.value)} required />
            </div>
            <div className="min-w-0">
              <label className="mb-1 block text-[12px] font-medium text-[var(--alias-text---icons-secondary)]">Description</label>
              <input className={inputClass} value={description} disabled={readOnly} onChange={(event) => setDescription(event.target.value)} />
            </div>
            <div className="min-w-0">
              <label className="mb-1 block text-[12px] font-medium text-[var(--alias-text---icons-secondary)]">Runtime Kind</label>
              <select className={inputClass} value={runtimeKind} disabled={readOnly} onChange={(event) => setRuntimeKind(event.target.value as AgentRuntimeKind)}>
                {RUNTIME_KIND_OPTIONS.map((option) => (
                  <option key={option.value} value={option.value}>{option.label}</option>
                ))}
              </select>
            </div>
            <div className="min-w-0">
              <label className="mb-1 block text-[12px] font-medium text-[var(--alias-text---icons-secondary)]">Request Model</label>
              <select className={inputClass} value={requestModelKey} disabled={readOnly} onChange={(event) => setRequestModelKey(event.target.value)}>
                {REQUEST_MODEL_OPTIONS.map((option) => (
                  <option key={option.value} value={option.value}>{option.label}</option>
                ))}
              </select>
            </div>
            <div className="min-w-0">
              <label className="mb-1 block text-[12px] font-medium text-[var(--alias-text---icons-secondary)]">Message Name</label>
              <input className={inputClass} value={messageName} disabled={readOnly} onChange={(event) => setMessageName(event.target.value)} placeholder="Defaults to generated agent id" />
            </div>
            <div className="min-w-0">
              <label className="mb-1 block text-[12px] font-medium text-[var(--alias-text---icons-secondary)]">Structured Response Key</label>
              <input className={inputClass} value={structuredResponseKey} disabled={readOnly} onChange={(event) => setStructuredResponseKey(event.target.value)} />
            </div>
            <div className="min-w-0">
              <label className="mb-1 block text-[12px] font-medium text-[var(--alias-text---icons-secondary)]">Structured Response Source Key</label>
              <input className={inputClass} value={structuredResponseSourceKey} disabled={readOnly} onChange={(event) => setStructuredResponseSourceKey(event.target.value)} />
            </div>
            <div className="grid gap-2">
              <label className="flex min-w-0 items-center gap-2 text-[13px] text-[var(--alias-text---icons-secondary)]">
                <input type="checkbox" checked={showInSupervisor} disabled={readOnly} onChange={(event) => setShowInSupervisor(event.target.checked)} className="shrink-0 rounded border-[var(--alias-border-subtle)]" />
                <span className="break-words">Show in supervisor delegation list</span>
              </label>
              <label className="flex min-w-0 items-center gap-2 text-[13px] text-[var(--alias-text---icons-secondary)]">
                <input type="checkbox" checked={allowBackgroundRun} disabled={readOnly} onChange={(event) => setAllowBackgroundRun(event.target.checked)} className="shrink-0 rounded border-[var(--alias-border-subtle)]" />
                <span className="break-words">Allow background runs</span>
              </label>
              {scope === 'admin' ? (
                <label className="flex min-w-0 items-center gap-2 text-[13px] text-[var(--alias-text---icons-secondary)]">
                  <input type="checkbox" checked={isPublic} disabled={readOnly} onChange={(event) => setIsPublic(event.target.checked)} className="shrink-0 rounded border-[var(--alias-border-subtle)]" />
                  <span className="break-words">Public</span>
                </label>
              ) : null}
            </div>
          </div>
        </section>

        <ToolSelector title="Local Tools" tools={localTools} selectedToolIds={selectedToolIds} onToggle={toggleTool} readOnly={readOnly} />
        <ToolSelector title="MCP Sources" tools={mcpTools} selectedToolIds={selectedToolIds} onToggle={toggleTool} readOnly={readOnly} />
      </div>

      <section className="flex w-full max-w-[1048px] min-w-0 flex-col overflow-hidden rounded-[12px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] p-4">
        <div className="mb-3 flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 flex-1">
            <label className="mb-1 block text-[12px] font-medium text-[var(--alias-text---icons-secondary)]">Prompt</label>
            <p className="text-[12px] text-[var(--alias-text---icons-tertiary)]">
              The system prompt that drives this agent's behaviour.
            </p>
          </div>
          <div className="flex max-w-full flex-wrap items-center gap-3">
            <div className="inline-flex rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] p-1">
              <button
                type="button"
                onClick={() => setPromptViewMode('preview')}
                className={`rounded-[8px] px-3 py-1.5 text-[12px] transition-colors ${
                  promptViewMode === 'preview'
                    ? 'bg-[var(--alias-fill-info-soft)] text-[var(--alias-border-focus)]'
                    : 'text-[var(--alias-text---icons-secondary)] hover:bg-[var(--alias-surface-subtle)]'
                }`}
              >
                Preview
              </button>
              <button
                type="button"
                onClick={() => setPromptViewMode('edit')}
                disabled={readOnly}
                className={`rounded-[8px] px-3 py-1.5 text-[12px] transition-colors disabled:opacity-50 ${
                  promptViewMode === 'edit'
                    ? 'bg-[var(--alias-fill-info-soft)] text-[var(--alias-border-focus)]'
                    : 'text-[var(--alias-text---icons-secondary)] hover:bg-[var(--alias-surface-subtle)]'
                }`}
              >
                Edit
              </button>
            </div>
            <span className="max-w-full break-all text-[11px] font-mono text-[var(--alias-text---icons-tertiary)]">{prompt.length} chars</span>
          </div>
        </div>
        {promptViewMode === 'preview' || readOnly ? (
          <div className="rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] px-4 py-4 text-[13px] leading-6 text-[var(--alias-text---icons-primary)]">
            <MarkdownPreview
              content={prompt}
              emptyState="Prompt preview will appear here."
              emptyClassName="flex min-h-[320px] items-center justify-center text-center text-[13px] text-[var(--alias-text---icons-tertiary)]"
            />
          </div>
        ) : (
          <textarea
            ref={promptTextareaRef}
            value={prompt}
            onChange={(event) => setPrompt(event.target.value)}
            placeholder="System prompt"
            spellCheck={false}
            required
            className="min-h-[320px] w-full rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] px-3 py-3 font-mono text-[13px] leading-6 text-[var(--alias-text---icons-primary)] placeholder:text-[var(--alias-text---icons-tertiary)] focus:outline-none focus:ring-1 focus:ring-[var(--alias-border-focus)]"
          />
        )}
      </section>

      {!readOnly ? (
        <div className="flex items-center gap-2">
          <button
            type="submit"
            disabled={saving || !name.trim() || !prompt.trim()}
            className="rounded-[10px] bg-[var(--alias-fill-info-solid)] px-4 py-2 text-[13px] font-medium text-[var(--alias-text---icons-onfill)] transition-opacity hover:bg-[var(--alias-fill-info-solidhover)] disabled:opacity-50"
          >
            {saving ? 'Saving...' : initial ? 'Update Agent' : 'Create Agent'}
          </button>
          <button
            type="button"
            onClick={onCancel}
            className="rounded-[10px] border border-[var(--alias-border-subtle)] px-4 py-2 text-[13px] text-[var(--alias-text---icons-secondary)] transition-colors hover:bg-[var(--alias-surface-subtle)]"
          >
            Cancel
          </button>
        </div>
      ) : (
        <div>
          <button
            type="button"
            onClick={onCancel}
            className="rounded-[10px] border border-[var(--alias-border-subtle)] px-4 py-2 text-[13px] text-[var(--alias-text---icons-secondary)] transition-colors hover:bg-[var(--alias-surface-subtle)]"
          >
            Close
          </button>
        </div>
      )}
    </form>
  );
}

function AgentListItem({
  agent,
  isSelected,
  confirmDelete,
  setConfirmDelete,
  onEdit,
  onDelete,
  isDefault,
  canDelete,
}: {
  agent: AgentDetail;
  isSelected: boolean;
  confirmDelete: string | null;
  setConfirmDelete: (agentId: string | null) => void;
  onEdit: (agentId: string) => void;
  onDelete: (agentId: string) => void;
  isDefault: boolean;
  canDelete: boolean;
}) {
  return (
    <div
      role="button"
      tabIndex={0}
      onClick={() => onEdit(agent.agent_id)}
      onKeyDown={(event) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          onEdit(agent.agent_id);
        }
      }}
      className={`cursor-pointer rounded-[10px] border px-2.5 py-2 transition-colors ${
        isSelected
          ? 'border-[var(--alias-border-focus)] bg-[var(--alias-fill-info-soft)]'
          : 'border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] hover:bg-[var(--alias-surface-subtle)]'
      }`}
    >
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            <span className="truncate text-[12px] font-medium text-[var(--alias-text---icons-primary)]">{agent.name}</span>
            {isDefault ? (
              <span className="rounded-full bg-[var(--alias-surface-subtle)] px-1.5 py-0.5 text-[10px] text-[var(--alias-text---icons-tertiary)]">
                Default
              </span>
            ) : null}
            {agent.show_in_supervisor ? (
              <span className="rounded-full bg-[var(--alias-fill-info-soft)] px-1.5 py-0.5 text-[10px] text-[var(--alias-border-focus)]">
                Delegatable
              </span>
            ) : null}
          </div>
          <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[10px] text-[var(--alias-text---icons-tertiary)]">
            <span className="font-mono truncate">{agent.agent_id}</span>
            <span>{agent.runtime_kind}</span>
            <span>{agent.tool_ids.length} tools</span>
          </div>
          {agent.description ? (
            <p className="mt-1 line-clamp-1 text-[11px] text-[var(--alias-text---icons-secondary)]">{agent.description}</p>
          ) : null}
        </div>
        <div className="flex items-center gap-1" onClick={(event) => event.stopPropagation()}>
          <span className="rounded-md p-1 text-[var(--alias-text---icons-secondary)]">
            {isDefault ? <Eye className="size-3.5" /> : <Pencil className="size-3.5" />}
          </span>
          {canDelete ? (
            confirmDelete === agent.agent_id ? (
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  onClick={() => onDelete(agent.agent_id)}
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
                onClick={() => setConfirmDelete(agent.agent_id)}
                className="rounded-md p-1 text-[var(--alias-text---icons-errorcont)] transition-colors hover:bg-[var(--alias-surface-error)]"
              >
                <Trash2 className="size-3.5" />
              </button>
            )
          ) : null}
        </div>
      </div>
    </div>
  );
}

export function AgentManager({ scope = 'admin' }: { scope?: AgentManagerScope } = {}) {
  const api = AGENT_API[scope];
  const isUserScope = scope === 'user';
  const currentUserId = useAuthStore((state) => state.userId);

  const [agents, setAgents] = useState<AgentDetail[]>([]);
  const [toolCatalog, setToolCatalog] = useState<AgentToolCatalogItem[]>([]);
  const [selectedAgent, setSelectedAgent] = useState<AgentDetail | null>(null);
  const [editorMode, setEditorMode] = useState<EditorMode>('list');
  const [searchQuery, setSearchQuery] = useState('');
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null);

  const isDefaultAgent = useCallback(
    (agent: AgentDetail): boolean => {
      if (!isUserScope) return false;
      return (
        Boolean(agent.is_public) &&
        Boolean(agent.created_by) &&
        agent.created_by !== currentUserId
      );
    },
    [isUserScope, currentUserId],
  );

  const fetchData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [agentResult, toolResult] = await Promise.all([
        api.list({ page: 1, page_size: 200 }),
        api.listTools(),
      ]);
      const items = agentResult.data.filter(agent => !isUserScope || (agent.is_active !== false && !['conversation_title_agent', 'title_agent', 'followup_agent'].includes(agent.agent_id))).sort((left, right) =>
        left.name.localeCompare(right.name, undefined, { sensitivity: 'base' }),
      );
      setAgents(items);
      setToolCatalog(toolResult);
      setSelectedAgent((current) => {
        if (!current) return current;
        return items.find((item) => item.agent_id === current.agent_id) ?? null;
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load agents');
    } finally {
      setLoading(false);
    }
  }, [api, isUserScope]);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  const filteredAgents = useMemo(() => {
    const query = searchQuery.trim().toLowerCase();
    if (!query) return agents;
    return agents.filter((agent) =>
      [agent.name, agent.agent_id, agent.description, agent.runtime_kind, agent.request_model_key]
        .join(' ')
        .toLowerCase()
        .includes(query),
    );
  }, [agents, searchQuery]);

  const handleEdit = useCallback(
    async (agentId: string) => {
      setLoading(true);
      setError(null);
      try {
        const detail = await api.get(agentId);
        setSelectedAgent(detail);
        setEditorMode('edit');
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Failed to load agent');
      } finally {
        setLoading(false);
      }
    },
    [api],
  );

  const handleSave = useCallback(
    async (payload: AgentFormPayload) => {
      setSaving(true);
      setError(null);
      try {
        if (editorMode === 'create') {
          const created = await api.create(payload as AgentCreatePayload);
          setSelectedAgent(created);
          setEditorMode('edit');
        } else if (selectedAgent) {
          const updated = await api.update(
            selectedAgent.agent_id,
            payload as AgentUpdatePayload,
          );
          setSelectedAgent(updated);
        }
        await fetchData();
        triggerAgentPlaygroundRefresh();
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Failed to save agent');
      } finally {
        setSaving(false);
      }
    },
    [api, editorMode, fetchData, selectedAgent],
  );

  const handleDelete = useCallback(
    async (agentId: string) => {
      setSaving(true);
      setError(null);
      try {
        await api.delete(agentId);
        setConfirmDelete(null);
        if (selectedAgent?.agent_id === agentId) {
          setSelectedAgent(null);
          setEditorMode('list');
        }
        await fetchData();
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Failed to deactivate agent');
      } finally {
        setSaving(false);
      }
    },
    [api, fetchData, selectedAgent],
  );

  const editorReadOnly = Boolean(selectedAgent && isDefaultAgent(selectedAgent));

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden">
      <div className="shrink-0 px-6 pt-4 pb-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex min-w-0 flex-wrap items-baseline gap-x-2 gap-y-1">
            <h1 className="text-[22px] font-semibold tracking-tight text-[var(--alias-text---icons-primary)]">Agents</h1>
            <span className="text-[12px] text-[var(--alias-text---icons-secondary)]">
              {isUserScope
                ? 'Your private agents, alongside the default agents provided by your admin.'
                : 'Seed agent definitions from files into the database, edit them here, and manage their fixed tool bindings.'}
            </span>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={fetchData}
              disabled={loading}
              className="inline-flex h-9 items-center gap-1.5 rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] px-3 text-[12px] text-[var(--alias-text---icons-secondary)] transition-colors hover:bg-[var(--alias-surface-subtle)] disabled:opacity-50"
            >
              <RefreshCcw className={`size-3.5 ${loading ? 'animate-spin' : ''}`} />
              Refresh
            </button>
            <button
              type="button"
              onClick={() => {
                setSelectedAgent(null);
                setEditorMode('create');
              }}
              className="inline-flex h-9 items-center gap-1.5 rounded-[10px] bg-[var(--alias-fill-info-solid)] px-3 text-[12px] font-medium text-[var(--alias-text---icons-onfill)] hover:bg-[var(--alias-fill-info-solidhover)]"
            >
              <Plus className="size-3.5" />
              New Agent
            </button>
          </div>
        </div>
      </div>

      {error ? (
        <div className="shrink-0 px-6 pb-4">
          <div className="rounded-[12px] border border-[var(--alias-border-error)] bg-[var(--alias-surface-error)] px-4 py-3 text-[13px] text-[var(--alias-text---icons-errorcont)]">{error}</div>
        </div>
      ) : null}

      <div className="min-h-0 min-w-0 flex-1 overflow-hidden px-6 pb-6">
        <div className="flex h-full min-h-0 min-w-0 flex-col gap-4 lg:flex-row">
          <div className={`flex min-h-0 flex-col overflow-hidden rounded-[14px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] lg:w-[380px] lg:shrink-0 ${editorMode !== 'list' ? 'hidden lg:flex' : 'flex'}`}>
            <div className="shrink-0 border-b border-[var(--alias-border-subtle)] p-2.5">
              <div className="flex items-center gap-2">
                <div className="relative min-w-0 flex-1">
                  <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-[var(--alias-text---icons-tertiary)]" />
                  <input
                    type="text"
                    value={searchQuery}
                    onChange={(event) => setSearchQuery(event.target.value)}
                    placeholder="Search agents"
                    className="h-9 w-full rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] pl-9 pr-3 text-[12px] text-[var(--alias-text---icons-primary)] placeholder:text-[var(--alias-text---icons-tertiary)] focus:outline-none focus:ring-1 focus:ring-[var(--alias-border-focus)]"
                  />
                </div>
                <div className="shrink-0 text-[11px] text-[var(--alias-text---icons-tertiary)]">
                  {filteredAgents.length} / {agents.length}
                </div>
              </div>
            </div>
            <div className="themed-scrollbar min-h-0 flex-1 overflow-y-auto p-1.5">
              {loading && agents.length === 0 ? (
                <div className="rounded-[12px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] px-4 py-6 text-[13px] text-[var(--alias-text---icons-secondary)]">
                  Loading agents...
                </div>
              ) : null}
              <div className="space-y-1.5">
                {filteredAgents.map((agent) => {
                  const agentIsDefault = isDefaultAgent(agent);
                  return (
                    <AgentListItem
                      key={agent.agent_id}
                      agent={agent}
                      isSelected={selectedAgent?.agent_id === agent.agent_id}
                      confirmDelete={confirmDelete}
                      setConfirmDelete={setConfirmDelete}
                      onEdit={handleEdit}
                      onDelete={handleDelete}
                      isDefault={agentIsDefault}
                      canDelete={!agentIsDefault}
                    />
                  );
                })}
              </div>
            </div>
          </div>

          <div className={`min-h-0 min-w-0 flex-1 ${editorMode === 'list' ? 'hidden lg:flex lg:flex-col' : 'flex flex-col'}`}>
            {editorMode === 'list' ? (
              <div className="flex h-full items-center justify-center rounded-[14px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] px-6 text-center">
                <div>
                  <h2 className="text-[18px] font-medium text-[var(--alias-text---icons-primary)]">Select an agent</h2>
                  <p className="mt-2 text-[13px] text-[var(--alias-text---icons-secondary)]">
                    Choose an agent from the list to {isUserScope ? 'view or customise' : 'edit'} its metadata, prompt, and allowed tools.
                  </p>
                </div>
              </div>
            ) : (
              <div className="flex h-full min-h-0 min-w-0 flex-col rounded-[14px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)]">
                <div className="shrink-0 border-b border-[var(--alias-border-subtle)] px-4 py-4 md:px-5">
                  <div className="flex min-w-0 items-start gap-3">
                    <button
                      type="button"
                      onClick={() => setEditorMode('list')}
                      className="rounded-[10px] border border-[var(--alias-border-subtle)] p-2 text-[var(--alias-text---icons-secondary)] transition-colors hover:bg-[var(--alias-surface-subtle)] lg:hidden"
                    >
                      <ArrowLeft className="size-4" />
                    </button>
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
                        <h2 className="break-words text-[16px] font-medium text-[var(--alias-text---icons-primary)]">
                          {editorMode === 'create'
                            ? 'Create New Agent'
                            : editorReadOnly
                              ? `View: ${selectedAgent?.name ?? 'Agent'}`
                              : `Edit: ${selectedAgent?.name ?? 'Agent'}`}
                        </h2>
                        <span className="text-[13px] text-[var(--alias-text---icons-secondary)]">
                          {editorMode === 'create'
                            ? 'Create a new agent definition and choose its fixed tool set.'
                            : editorReadOnly
                              ? 'Read-only view of a default agent. Admins manage this agent.'
                              : 'Update the prompt, runtime metadata, and tool bindings for this agent.'}
                        </span>
                      </div>
                    </div>
                    {editorMode === 'edit' && selectedAgent ? <AgentInvokeDocs agent={selectedAgent} /> : null}
                  </div>
                </div>
                <div className="themed-scrollbar min-h-0 min-w-0 flex-1 overflow-y-auto p-4 md:p-5">
                  {editorMode === 'edit' && selectedAgent ? <AgentPlayground agent={selectedAgent} /> : null}
                  <AgentForm
                    key={editorMode === 'edit' ? selectedAgent?.agent_id ?? 'edit-empty' : 'create-agent'}
                    initial={editorMode === 'edit' ? selectedAgent : null}
                    toolCatalog={toolCatalog}
                    onSave={handleSave}
                    onCancel={() => setEditorMode('list')}
                    saving={saving}
                    scope={scope}
                    readOnly={editorReadOnly}
                  />
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
