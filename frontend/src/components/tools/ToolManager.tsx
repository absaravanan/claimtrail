import { useCallback, useEffect, useMemo, useState } from 'react';
import { ArrowLeft, RefreshCcw, Search } from 'lucide-react';

import {
  listAgentDefinitions,
  listAgentToolCatalog,
  type AgentDetail,
  type AgentToolCatalogItem,
  listUserAgents,
  listUserAgentToolCatalog,
} from '../../api/admin';

type MobilePanel = 'list' | 'detail';
type ToolWithAssignments = AgentToolCatalogItem & { assignedAgents: AgentDetail[] };

const TOOL_TYPE_BADGE: Record<'local' | 'mcp', string> = {
  local: 'bg-[var(--alias-surface-success)] text-[var(--alias-text---icons-successcont)]',
  mcp: 'bg-[var(--alias-surface-info)] text-[var(--alias-text---icons-infocont)]',
};

function prettyJson(value: unknown): string {
  return JSON.stringify(value, null, 2);
}

function ToolListItem({
  tool,
  isSelected,
  onSelect,
}: {
  tool: ToolWithAssignments;
  isSelected: boolean;
  onSelect: (toolId: string) => void;
}) {
  return (
    <div
      role="button"
      tabIndex={0}
      onClick={() => onSelect(tool.tool_id)}
      onKeyDown={(event) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          onSelect(tool.tool_id);
        }
      }}
      className={`cursor-pointer rounded-[10px] border px-3 py-2.5 transition-colors ${
        isSelected
          ? 'border-[var(--alias-border-focus)] bg-[var(--alias-fill-info-soft)]'
          : 'border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] hover:bg-[var(--alias-surface-subtle)]'
      }`}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <span className="truncate text-[13px] font-medium text-[var(--alias-text---icons-primary)]">{tool.name}</span>
            <span className={`rounded-full px-2 py-0.5 text-[10px] font-medium uppercase tracking-wide ${TOOL_TYPE_BADGE[tool.tool_type]}`}>
              {tool.tool_type}
            </span>
          </div>
          <div className="mt-1 font-mono text-[11px] text-[var(--alias-text---icons-tertiary)]">{tool.tool_id}</div>
          {tool.description ? (
            <p className="mt-2 line-clamp-2 text-[12px] text-[var(--alias-text---icons-secondary)]">{tool.description}</p>
          ) : null}
          <div className="mt-2 flex flex-wrap gap-2 text-[11px] text-[var(--alias-text---icons-tertiary)]">
            <span>{tool.assignedAgents.length} agents</span>
            {tool.input_schema ? <span>input schema</span> : <span>no input schema</span>}
            {tool.output_schema || tool.output_type ? <span>output details</span> : null}
          </div>
        </div>
      </div>
    </div>
  );
}

function JsonSection({
  title,
  value,
  emptyLabel,
}: {
  title: string;
  value: unknown;
  emptyLabel: string;
}) {
  return (
    <section className="rounded-[12px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] p-4">
      <h3 className="text-[13px] font-medium text-[var(--alias-text---icons-primary)]">{title}</h3>
      {value !== undefined && value !== null ? (
        <pre className="mt-3 overflow-x-auto rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] p-3 text-[12px] leading-5 text-[var(--alias-text---icons-primary)]">
          <code>{prettyJson(value)}</code>
        </pre>
      ) : (
        <p className="mt-2 text-[12px] text-[var(--alias-text---icons-tertiary)]">{emptyLabel}</p>
      )}
    </section>
  );
}

function ToolDetail({ tool }: { tool: ToolWithAssignments }) {
  const extraMeta = useMemo(
    () =>
      Object.fromEntries(
        Object.entries(tool.meta ?? {}).filter(
          ([key]) => !['input_schema', 'output_schema', 'output_type', 'schema_source'].includes(key),
        ),
      ),
    [tool.meta],
  );

  return (
    <div className="space-y-4">
      <section className="rounded-[12px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] p-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-[18px] font-medium text-[var(--alias-text---icons-primary)]">{tool.name}</h2>
              <span className={`rounded-full px-2 py-0.5 text-[10px] font-medium uppercase tracking-wide ${TOOL_TYPE_BADGE[tool.tool_type]}`}>
                {tool.tool_type}
              </span>
            </div>
            <div className="mt-1 font-mono text-[12px] text-[var(--alias-text---icons-tertiary)]">{tool.tool_id}</div>
            <p className="mt-3 max-w-3xl text-[13px] leading-6 text-[var(--alias-text---icons-secondary)]">
              {tool.description || 'No description is available for this tool yet.'}
            </p>
          </div>
          <div className="grid min-w-[220px] gap-3 sm:grid-cols-2">
            <div className="rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] px-3 py-2">
              <div className="text-[11px] uppercase tracking-wide text-[var(--alias-text---icons-tertiary)]">Type</div>
              <div className="mt-1 text-[13px] font-medium text-[var(--alias-text---icons-primary)]">{tool.tool_type}</div>
            </div>
            <div className="rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] px-3 py-2">
              <div className="text-[11px] uppercase tracking-wide text-[var(--alias-text---icons-tertiary)]">Assigned Agents</div>
              <div className="mt-1 text-[13px] font-medium text-[var(--alias-text---icons-primary)]">{tool.assignedAgents.length}</div>
            </div>
            <div className="rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] px-3 py-2">
              <div className="text-[11px] uppercase tracking-wide text-[var(--alias-text---icons-tertiary)]">Source</div>
              <div className="mt-1 text-[13px] font-medium text-[var(--alias-text---icons-primary)]">{tool.source_key || 'Local runtime'}</div>
            </div>
            <div className="rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] px-3 py-2">
              <div className="text-[11px] uppercase tracking-wide text-[var(--alias-text---icons-tertiary)]">Schema Source</div>
              <div className="mt-1 text-[13px] font-medium text-[var(--alias-text---icons-primary)]">{tool.schema_source || 'Unavailable'}</div>
            </div>
          </div>
        </div>
      </section>

      <section className="rounded-[12px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] p-4">
        <h3 className="text-[13px] font-medium text-[var(--alias-text---icons-primary)]">Assigned Agents</h3>
        {tool.assignedAgents.length === 0 ? (
          <p className="mt-2 text-[12px] text-[var(--alias-text---icons-tertiary)]">No agents currently include this tool.</p>
        ) : (
          <div className="mt-3 space-y-2">
            {tool.assignedAgents.map((agent) => (
              <div
                key={agent.agent_id}
                className="rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] px-3 py-2"
              >
                <div className="text-[13px] font-medium text-[var(--alias-text---icons-primary)]">{agent.name}</div>
                <div className="mt-1 font-mono text-[11px] text-[var(--alias-text---icons-tertiary)]">{agent.agent_id}</div>
                {agent.description ? (
                  <p className="mt-1 text-[12px] text-[var(--alias-text---icons-secondary)]">{agent.description}</p>
                ) : null}
              </div>
            ))}
          </div>
        )}
      </section>

      <JsonSection
        title="Input Schema"
        value={tool.input_schema}
        emptyLabel="Input schema is not available for this tool."
      />

      <section className="rounded-[12px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] p-4">
        <h3 className="text-[13px] font-medium text-[var(--alias-text---icons-primary)]">Output Schema</h3>
        {tool.output_schema ? (
          <pre className="mt-3 overflow-x-auto rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] p-3 text-[12px] leading-5 text-[var(--alias-text---icons-primary)]">
            <code>{prettyJson(tool.output_schema)}</code>
          </pre>
        ) : tool.output_type ? (
          <div className="mt-3 rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] px-3 py-2">
            <div className="text-[11px] uppercase tracking-wide text-[var(--alias-text---icons-tertiary)]">Return Type</div>
            <div className="mt-1 font-mono text-[12px] text-[var(--alias-text---icons-primary)]">{tool.output_type}</div>
          </div>
        ) : (
          <p className="mt-2 text-[12px] text-[var(--alias-text---icons-tertiary)]">
            Output schema is not available for this tool.
          </p>
        )}
      </section>

      {Object.keys(extraMeta).length > 0 ? (
        <JsonSection
          title="Additional Metadata"
          value={extraMeta}
          emptyLabel="No extra metadata is available for this tool."
        />
      ) : null}
    </div>
  );
}

export function ToolManager({ scope = 'admin' }: { scope?: 'admin' | 'user' }) {
  const [tools, setTools] = useState<ToolWithAssignments[]>([]);
  const [selectedToolId, setSelectedToolId] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [mobilePanel, setMobilePanel] = useState<MobilePanel>('list');

  const fetchData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [agentResult, toolResult] = await Promise.all([
        scope === 'user'
          ? listUserAgents({ page: 1, page_size: 500, include_defaults: true })
          : listAgentDefinitions({ page: 1, page_size: 500 }),
        scope === 'user' ? listUserAgentToolCatalog() : listAgentToolCatalog(),
      ]);

      const agentByToolId = new Map<string, AgentDetail[]>();
      for (const agent of agentResult.data) {
        for (const toolId of agent.tool_ids) {
          const current = agentByToolId.get(toolId) ?? [];
          current.push(agent);
          agentByToolId.set(toolId, current);
        }
      }

      const hydrated = [...toolResult]
        .sort((left, right) => left.name.localeCompare(right.name, undefined, { sensitivity: 'base' }))
        .map((tool) => ({
          ...tool,
          assignedAgents: [...(agentByToolId.get(tool.tool_id) ?? [])].sort((left, right) =>
            left.name.localeCompare(right.name, undefined, { sensitivity: 'base' }),
          ),
        }));

      setTools(hydrated);
      setSelectedToolId((current) => {
        if (current && hydrated.some((tool) => tool.tool_id === current)) return current;
        return hydrated[0]?.tool_id ?? null;
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load tools');
    } finally {
      setLoading(false);
    }
  }, [scope]);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  const filteredTools = useMemo(() => {
    const query = searchQuery.trim().toLowerCase();
    if (!query) return tools;
    return tools.filter((tool) =>
      [tool.name, tool.tool_id, tool.description, tool.tool_type, tool.source_key ?? '']
        .join(' ')
        .toLowerCase()
        .includes(query),
    );
  }, [searchQuery, tools]);

  const selectedTool = useMemo(
    () => tools.find((tool) => tool.tool_id === selectedToolId) ?? null,
    [selectedToolId, tools],
  );

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden">
      <div className="shrink-0 px-6 pt-6 pb-3">
        <div className="flex flex-col gap-4 md:flex-row md:items-end md:justify-between">
          <div>
            <h1 className="text-[28px] font-semibold tracking-tight text-[var(--alias-text---icons-primary)]">Tools</h1>
            <p className="mt-2 text-[14px] text-[var(--alias-text---icons-secondary)]">
              Review the fixed tool catalog used by agents, what each entry does, and any schemas the runtime can infer.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={fetchData}
              disabled={loading}
              className="inline-flex items-center gap-2 rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] px-3 py-2 text-[13px] text-[var(--alias-text---icons-secondary)] transition-colors hover:bg-[var(--alias-surface-subtle)] disabled:opacity-50"
            >
              <RefreshCcw className={`size-4 ${loading ? 'animate-spin' : ''}`} />
              Refresh
            </button>
          </div>
        </div>
      </div>

      {error ? (
        <div className="shrink-0 px-6 pb-4">
          <div className="rounded-[12px] border border-[var(--alias-border-error)] bg-[var(--alias-surface-error)] px-4 py-3 text-[13px] text-[var(--alias-text---icons-errorcont)]">{error}</div>
        </div>
      ) : null}

      <div className="min-h-0 flex-1 overflow-hidden px-6 pb-6">
        <div className="flex h-full min-h-0 flex-col gap-4 lg:flex-row">
          <div
            className={`flex min-h-0 flex-col overflow-hidden rounded-[14px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] lg:w-[380px] lg:shrink-0 ${
              mobilePanel === 'detail' ? 'hidden lg:flex' : 'flex'
            }`}
          >
            <div className="shrink-0 border-b border-[var(--alias-border-subtle)] p-4">
              <div className="relative">
                <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-[var(--alias-text---icons-tertiary)]" />
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(event) => setSearchQuery(event.target.value)}
                  placeholder="Search tools"
                  className="h-10 w-full rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] pl-9 pr-3 text-[13px] text-[var(--alias-text---icons-primary)] placeholder:text-[var(--alias-text---icons-tertiary)] focus:outline-none focus:ring-1 focus:ring-[var(--alias-border-focus)]"
                />
              </div>
              <div className="mt-3 text-[12px] text-[var(--alias-text---icons-tertiary)]">
                Showing {filteredTools.length} of {tools.length} tools
              </div>
            </div>

            <div className="themed-scrollbar min-h-0 flex-1 overflow-y-auto p-2">
              {loading && tools.length === 0 ? (
                <div className="rounded-[12px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] px-4 py-6 text-[13px] text-[var(--alias-text---icons-secondary)]">
                  Loading tools...
                </div>
              ) : null}

              <div className="space-y-2">
                {filteredTools.map((tool) => (
                  <ToolListItem
                    key={tool.tool_id}
                    tool={tool}
                    isSelected={selectedTool?.tool_id === tool.tool_id}
                    onSelect={(toolId) => {
                      setSelectedToolId(toolId);
                      setMobilePanel('detail');
                    }}
                  />
                ))}
              </div>
            </div>
          </div>

          <div
            className={`min-h-0 flex-1 ${
              mobilePanel === 'list' && selectedTool ? 'hidden lg:flex lg:flex-col' : 'flex flex-col'
            }`}
          >
            {selectedTool ? (
              <div className="flex h-full min-h-0 flex-col rounded-[14px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)]">
                <div className="shrink-0 border-b border-[var(--alias-border-subtle)] px-4 py-4 md:px-5">
                  <div className="flex items-start gap-3">
                    <button
                      type="button"
                      onClick={() => setMobilePanel('list')}
                      className="rounded-[10px] border border-[var(--alias-border-subtle)] p-2 text-[var(--alias-text---icons-secondary)] transition-colors hover:bg-[var(--alias-surface-subtle)] lg:hidden"
                    >
                      <ArrowLeft className="size-4" />
                    </button>
                    <div>
                      <h2 className="text-[16px] font-medium text-[var(--alias-text---icons-primary)]">Tool Detail</h2>
                      <p className="mt-1 text-[13px] text-[var(--alias-text---icons-secondary)]">
                        Inspect the description, agent usage, and available schema metadata for this tool.
                      </p>
                    </div>
                  </div>
                </div>
                <div className="themed-scrollbar min-h-0 flex-1 overflow-y-auto p-4 md:p-5">
                  <ToolDetail tool={selectedTool} />
                </div>
              </div>
            ) : (
              <div className="flex h-full items-center justify-center rounded-[14px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] px-6 text-center">
                <div>
                  <h2 className="text-[18px] font-medium text-[var(--alias-text---icons-primary)]">Select a tool</h2>
                  <p className="mt-2 text-[13px] text-[var(--alias-text---icons-secondary)]">
                    Choose a tool from the list to review its description and schemas.
                  </p>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
