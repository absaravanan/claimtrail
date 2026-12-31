import { apiFetch, apiUrl, fetchWithBackendRecovery, withRbacHeaders } from './client';

function rbacApiFetch(path: string, init?: RequestInit): Promise<Response> {
  return apiFetch(path, {
    ...init,
    headers: withRbacHeaders(init?.headers),
  });
}

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export interface PaginatedResult<T> {
  data: T[];
  total_count: number;
  page: number;
  page_size: number;
}

export interface SkillItem {
  skill_id: string;
  name: string;
  slug: string;
  summary: string;
  scope_type: 'global' | 'workspace' | 'user';
  workspace_id?: string | null;
  user_id?: string | null;
  allowed_agent_ids: string[];
  default_agent_ids: string[];
  updated_at?: string | null;
  meta: Record<string, unknown>;
}

export interface SkillDetail extends SkillItem {
  content: string;
  is_active: boolean;
  is_public: boolean;
  created_by?: string | null;
  created_at?: string | null;
}

export interface SkillCreatePayload {
  name: string;
  slug?: string;
  summary?: string;
  content: string;
  scope_type?: 'global' | 'workspace' | 'user';
  workspace_id?: string;
  user_id?: string;
  is_public?: boolean;
  meta?: Record<string, unknown>;
}

export interface SkillUpdatePayload {
  name?: string;
  slug?: string;
  summary?: string;
  content?: string;
  scope_type?: 'global' | 'workspace' | 'user';
  workspace_id?: string;
  user_id?: string;
  is_public?: boolean;
  is_active?: boolean;
  meta?: Record<string, unknown>;
}

export interface AgentSkillInventory {
  agent_id: string;
  default_skill_ids: string[];
  skills: SkillItem[];
}

export interface QuickPromptItem {
  quick_prompt_id: string;
  title: string;
  text: string;
  icon?: string | null;
  scope_type: 'global' | 'user';
  user_id?: string | null;
  sort_order: number;
  is_active: boolean;
  show_in_empty_chat: boolean;
  created_at?: string | null;
  updated_at?: string | null;
  meta: Record<string, unknown>;
}

export interface QuickPromptCreatePayload {
  title: string;
  text: string;
  icon?: string | null;
  sort_order?: number;
  show_in_empty_chat?: boolean;
  meta?: Record<string, unknown>;
}

export interface QuickPromptUpdatePayload {
  title?: string;
  text?: string;
  icon?: string | null;
  sort_order?: number;
  is_active?: boolean;
  show_in_empty_chat?: boolean;
  meta?: Record<string, unknown>;
}

export interface EvalCompatibleAgent {
  agent_id: string;
  display_name: string;
  description: string;
  runtime_kind: AgentRuntimeKind;
  request_model_key: string;
}

export type EvalRunStatus = 'pending' | 'processing' | 'completed' | 'failed';
export type EvalPromptRunStatus = 'pending' | 'processing' | 'completed' | 'failed';

export interface EvalPromptItem {
  prompt_id: string;
  position: number;
  name?: string | null;
  prompt_text: string;
  expected_output?: Record<string, unknown> | null;
  meta: Record<string, unknown>;
}

export interface EvalPromptInput {
  name?: string;
  prompt_text: string;
  expected_output?: Record<string, unknown> | null;
  meta?: Record<string, unknown>;
}

export interface EvalItem {
  eval_id: string;
  name: string;
  description: string;
  agent_id: string;
  workspace_id?: string | null;
  created_by?: string | null;
  is_active: boolean;
  prompt_count: number;
  updated_at?: string | null;
  meta: Record<string, unknown>;
}

export interface EvalDetail extends EvalItem {
  prompts: EvalPromptItem[];
  created_at?: string | null;
}

export interface EvalCreatePayload {
  name: string;
  description?: string;
  agent_id: string;
  workspace_id?: string;
  prompts: EvalPromptInput[];
  meta?: Record<string, unknown>;
}

export interface EvalUpdatePayload {
  name?: string;
  description?: string;
  agent_id?: string;
  workspace_id?: string;
  prompts?: EvalPromptInput[];
  is_active?: boolean;
  meta?: Record<string, unknown>;
}

export interface EvalRunItem {
  run_id: string;
  eval_id: string;
  workspace_id?: string | null;
  started_by?: string | null;
  agent_id: string;
  status: EvalRunStatus;
  worker_count: number;
  total_prompts: number;
  pending_prompt_count: number;
  completed_prompt_count: number;
  failed_prompt_count: number;
  started_at?: string | null;
  completed_at?: string | null;
  error_message?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  meta: Record<string, unknown>;
}

export interface EvalPromptRunItem {
  prompt_run_id: string;
  run_id: string;
  prompt_id: string;
  conversation_id?: string | null;
  request_id?: string | null;
  position: number;
  prompt_name?: string | null;
  prompt_text: string;
  expected_output?: Record<string, unknown> | null;
  status: EvalPromptRunStatus;
  final_output?: string | null;
  error_message?: string | null;
  started_at?: string | null;
  completed_at?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  meta: Record<string, unknown>;
}

export interface MemoryItem {
  id: string;
  memory_id: string;
  content: string;
  context: string;
  title: string | null;
  summary: string | null;
  scope_type: string | null;
  memory_type: string | null;
  status: string | null;
  confidence: number | null;
  created_at?: string | null;
  updated_at?: string | null;
  score?: number | null;
}

export interface DocumentItem {
  data_id: number;
  workspace_id?: string | null;
  file_id?: number | null;
  file_type?: string | null;
  source_file_name?: string | null;
  title?: string | null;
  description?: string | null;
  tags: string[];
  data_size?: number | null;
  is_active: boolean;
  created_at?: string | null;
  updated_at?: string | null;
  meta: Record<string, unknown>;
}

export interface FileItem {
  file_id: number;
  workspace_id: string;
  source: string;
  source_reference: string;
  file_type: string;
  file_extension: string;
  location: string;
  location_reference: string;
  created_at: string;
  file_size: number;
  is_active: boolean;
  updated_at: string;
  meta: Record<string, unknown>;
  download_url: string;
}

export interface AdminAgentTool {
  name: string;
  description: string;
}

export interface AdminAgentMcpGroup {
  server_name: string;
  tools: AdminAgentTool[];
}

export interface AdminAgentMetadata {
  agent_id: string;
  display_name: string;
  description: string;
  request_model: string;
  show_in_supervisor: boolean;
  allow_background_run: boolean;
  delegation_tool: AdminAgentTool | null;
  local_tools: AdminAgentTool[];
  mcp_tool_groups: AdminAgentMcpGroup[];
}

export interface AdminAgentInventory {
  agents: AdminAgentMetadata[];
  total_count: number;
  supervisor_visible_count: number;
}

export type AgentRuntimeKind =
  | 'supervisor'
  | 'direct'
  | 'browser'
  | 'memory_extraction'
  | 'structured_followup'
  | 'structured_title';

export type AgentToolType = 'local' | 'mcp';

export interface AgentToolCatalogItem {
  tool_id: string;
  name: string;
  description: string;
  tool_type: AgentToolType;
  source_key?: string | null;
  is_active: boolean;
  meta: Record<string, unknown>;
  input_schema?: unknown;
  output_schema?: unknown;
  output_type?: string | null;
  schema_source?: string | null;
}

export interface AgentItem {
  agent_id: string;
  name: string;
  slug: string;
  description: string;
  runtime_kind: AgentRuntimeKind;
  request_model_key: string;
  message_name: string;
  structured_response_key?: string | null;
  structured_response_source_key?: string | null;
  structured_response_default?: unknown;
  allow_background_run: boolean;
  show_in_supervisor: boolean;
  is_active: boolean;
  is_public: boolean;
  tool_ids: string[];
  updated_at?: string | null;
  meta: Record<string, unknown>;
}

export interface AgentDetail extends AgentItem {
  prompt: string;
  created_by?: string | null;
  created_at?: string | null;
}

export interface AgentCreatePayload {
  name: string;
  slug?: string;
  description?: string;
  prompt: string;
  runtime_kind?: AgentRuntimeKind;
  request_model_key?: string;
  message_name?: string;
  structured_response_key?: string;
  structured_response_source_key?: string;
  structured_response_default?: unknown;
  allow_background_run?: boolean;
  show_in_supervisor?: boolean;
  is_public?: boolean;
  tool_ids?: string[];
  meta?: Record<string, unknown>;
}

export interface AgentUpdatePayload {
  name?: string;
  slug?: string;
  description?: string;
  prompt?: string;
  runtime_kind?: AgentRuntimeKind;
  request_model_key?: string;
  message_name?: string;
  structured_response_key?: string | null;
  structured_response_source_key?: string | null;
  structured_response_default?: unknown;
  allow_background_run?: boolean;
  show_in_supervisor?: boolean;
  is_public?: boolean;
  is_active?: boolean;
  tool_ids?: string[];
  meta?: Record<string, unknown>;
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

async function jsonOrThrow<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const text = await res.text().catch(() => '');
    throw new Error(text || `HTTP ${res.status}`);
  }
  return res.json();
}

function qs(params: Record<string, string | number | boolean | undefined | null>): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === '') continue;
    if (typeof v === 'number' && !Number.isFinite(v)) continue;
    sp.set(k, String(v));
  }
  const s = sp.toString();
  return s ? `?${s}` : '';
}

function toPaginatedResult<T>(json: {
  data: T[];
  meta?: { total_count?: number; page?: number; page_size?: number };
  total_count?: number;
  page?: number;
  page_size?: number;
}): PaginatedResult<T> {
  return {
    data: json.data,
    total_count: json.meta?.total_count ?? json.total_count ?? json.data.length,
    page: json.meta?.page ?? json.page ?? 1,
    page_size: json.meta?.page_size ?? json.page_size ?? json.data.length,
  };
}

// ---------------------------------------------------------------------------
// Agents
// ---------------------------------------------------------------------------

export async function listAdminAgents(): Promise<AdminAgentInventory> {
  const res = await rbacApiFetch('/admin/agents/metadata');
  const json = await jsonOrThrow<{ data: AdminAgentInventory }>(res);
  return json.data;
}

export async function listAgentDefinitions(opts: {
  page?: number;
  page_size?: number;
  is_active?: boolean;
  q?: string;
}): Promise<PaginatedResult<AgentDetail>> {
  const res = await rbacApiFetch(`/admin/agents${qs(opts)}`);
  const json = await jsonOrThrow<{
    data: AgentDetail[];
    meta?: { total_count?: number; page?: number; page_size?: number };
    total_count?: number;
    page?: number;
    page_size?: number;
  }>(res);
  return {
    data: json.data,
    total_count: json.meta?.total_count ?? json.total_count ?? json.data.length,
    page: json.meta?.page ?? json.page ?? 1,
    page_size: json.meta?.page_size ?? json.page_size ?? json.data.length,
  };
}

export async function getAdminAgent(agentId: string): Promise<AgentDetail> {
  const res = await rbacApiFetch(`/admin/agents/${agentId}`);
  const json = await jsonOrThrow<{ data: AgentDetail }>(res);
  return json.data;
}

export async function createAdminAgent(payload: AgentCreatePayload): Promise<AgentDetail> {
  const res = await rbacApiFetch('/admin/agents', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
  const json = await jsonOrThrow<{ data: AgentDetail }>(res);
  return json.data;
}

export async function updateAdminAgent(agentId: string, payload: AgentUpdatePayload): Promise<AgentDetail> {
  const res = await rbacApiFetch(`/admin/agents/${agentId}`, {
    method: 'PUT',
    body: JSON.stringify(payload),
  });
  const json = await jsonOrThrow<{ data: AgentDetail }>(res);
  return json.data;
}

export async function deleteAdminAgent(agentId: string): Promise<void> {
  const res = await rbacApiFetch(`/admin/agents/${agentId}`, { method: 'DELETE' });
  await jsonOrThrow(res);
}

export async function listAgentToolCatalog(): Promise<AgentToolCatalogItem[]> {
  const res = await rbacApiFetch('/admin/agent-tools');
  const json = await jsonOrThrow<{ data: AgentToolCatalogItem[] }>(res);
  return json.data;
}

// ---------------------------------------------------------------------------
// User-scoped Agents
//
// These helpers hit the same backend routes as the admin variants above
// (`/admin/agents*`) but use `apiFetch` (no RBAC headers) so they also
// work for regular business-API users. The backend authorises per-user
// ownership and hides non-public agents the user does not own.
// ---------------------------------------------------------------------------

export async function listUserAgents(opts: {
  page?: number;
  page_size?: number;
  is_active?: boolean;
  q?: string;
  include_defaults?: boolean;
} = {}): Promise<PaginatedResult<AgentDetail>> {
  const res = await apiFetch(`/admin/agents${qs(opts)}`);
  const json = await jsonOrThrow<{
    data: AgentDetail[];
    meta?: { total_count?: number; page?: number; page_size?: number };
    total_count?: number;
    page?: number;
    page_size?: number;
  }>(res);
  return toPaginatedResult(json);
}

export async function getUserAgent(agentId: string): Promise<AgentDetail> {
  const res = await apiFetch(`/admin/agents/${agentId}`);
  const json = await jsonOrThrow<{ data: AgentDetail }>(res);
  return json.data;
}

export async function createUserAgent(payload: AgentCreatePayload): Promise<AgentDetail> {
  const res = await apiFetch('/admin/agents', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
  const json = await jsonOrThrow<{ data: AgentDetail }>(res);
  return json.data;
}

export async function updateUserAgent(
  agentId: string,
  payload: AgentUpdatePayload,
): Promise<AgentDetail> {
  const res = await apiFetch(`/admin/agents/${agentId}`, {
    method: 'PUT',
    body: JSON.stringify(payload),
  });
  const json = await jsonOrThrow<{ data: AgentDetail }>(res);
  return json.data;
}

export async function deleteUserAgent(agentId: string): Promise<void> {
  const res = await apiFetch(`/admin/agents/${agentId}`, { method: 'DELETE' });
  await jsonOrThrow(res);
}

export async function listUserAgentToolCatalog(): Promise<AgentToolCatalogItem[]> {
  const res = await apiFetch('/admin/agent-tools');
  const json = await jsonOrThrow<{ data: AgentToolCatalogItem[] }>(res);
  return json.data;
}

// ---------------------------------------------------------------------------
// Skills
// ---------------------------------------------------------------------------

export async function listAdminQuickPrompts(opts: {
  page?: number;
  page_size?: number;
  is_active?: boolean;
} = {}): Promise<PaginatedResult<QuickPromptItem>> {
  const res = await rbacApiFetch(`/admin/quick-prompts${qs(opts)}`);
  const json = await jsonOrThrow<{
    data: QuickPromptItem[];
    meta?: { total_count?: number; page?: number; page_size?: number };
    total_count?: number;
    page?: number;
    page_size?: number;
  }>(res);
  return toPaginatedResult(json);
}

export async function createAdminQuickPrompt(payload: QuickPromptCreatePayload): Promise<QuickPromptItem> {
  const res = await rbacApiFetch('/admin/quick-prompts', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
  const json = await jsonOrThrow<{ data: QuickPromptItem }>(res);
  return json.data;
}

export async function updateAdminQuickPrompt(
  quickPromptId: string,
  payload: QuickPromptUpdatePayload,
): Promise<QuickPromptItem> {
  const res = await rbacApiFetch(`/admin/quick-prompts/${quickPromptId}`, {
    method: 'PUT',
    body: JSON.stringify(payload),
  });
  const json = await jsonOrThrow<{ data: QuickPromptItem }>(res);
  return json.data;
}

export async function deleteAdminQuickPrompt(quickPromptId: string): Promise<void> {
  const res = await rbacApiFetch(`/admin/quick-prompts/${quickPromptId}`, { method: 'DELETE' });
  await jsonOrThrow(res);
}

export async function listSkills(opts: {
  page?: number;
  page_size?: number;
  scope_type?: string;
  workspace_id?: string;
  is_active?: boolean;
}): Promise<PaginatedResult<SkillItem>> {
  const res = await rbacApiFetch(`/admin/skills${qs(opts)}`);
  const json = await jsonOrThrow<{ data: SkillItem[]; total_count: number; page: number; page_size: number }>(res);
  return json;
}

export async function getSkill(skillId: string): Promise<SkillDetail> {
  const res = await apiFetch(`/skills/${skillId}`);
  const json = await jsonOrThrow<{ data: SkillDetail }>(res);
  return json.data;
}

export async function createSkill(payload: SkillCreatePayload): Promise<SkillDetail> {
  const res = await apiFetch('/skills', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
  const json = await jsonOrThrow<{ data: SkillDetail }>(res);
  return json.data;
}

export async function updateSkill(skillId: string, payload: SkillUpdatePayload): Promise<SkillDetail> {
  const res = await apiFetch(`/skills/${skillId}`, {
    method: 'PUT',
    body: JSON.stringify(payload),
  });
  const json = await jsonOrThrow<{ data: SkillDetail }>(res);
  return json.data;
}

export async function deleteSkill(skillId: string): Promise<void> {
  const res = await apiFetch(`/skills/${skillId}`, { method: 'DELETE' });
  await jsonOrThrow(res);
}

// User-visible skill list. Hits the non-admin `/skills` endpoint which
// returns the user's own skills plus (optionally) public admin-managed
// defaults. Create/get/update/delete are already user-aware via the
// existing `createSkill` / `getSkill` / `updateSkill` / `deleteSkill`
// helpers above, which call `/skills` and `/skills/{id}` with ownership
// enforced on the backend.
export async function listUserSkills(opts: {
  page?: number;
  page_size?: number;
  scope_type?: string;
  is_active?: boolean;
  include_defaults?: boolean;
  q?: string;
} = {}): Promise<PaginatedResult<SkillItem>> {
  const res = await apiFetch(`/skills${qs(opts)}`);
  const json = await jsonOrThrow<{
    data: SkillItem[];
    meta?: { total_count?: number; page?: number; page_size?: number };
    total_count?: number;
    page?: number;
    page_size?: number;
  }>(res);
  return toPaginatedResult(json);
}

export async function listAgentSkills(
  agentId: string,
  opts: { workspace_id?: string; user_id?: string } = {},
): Promise<AgentSkillInventory> {
  const res = await apiFetch(`/agents/${agentId}/skills${qs(opts)}`);
  const json = await jsonOrThrow<{ data: AgentSkillInventory }>(res);
  return json.data;
}

export async function assignDefaultSkillToAgent(
  agentId: string,
  skillId: string,
  meta: Record<string, unknown> = {},
): Promise<void> {
  const res = await apiFetch(`/agents/${agentId}/skills/${skillId}`, {
    method: 'PUT',
    body: JSON.stringify({ meta }),
  });
  await jsonOrThrow(res);
}

export async function allowSkillForAgent(
  agentId: string,
  skillId: string,
  meta: Record<string, unknown> = {},
): Promise<void> {
  const res = await apiFetch(`/agents/${agentId}/skills/${skillId}/allow`, {
    method: 'PUT',
    body: JSON.stringify({ meta }),
  });
  await jsonOrThrow(res);
}

export async function removeSkillAssignmentsForAgent(
  agentId: string,
  skillId: string,
): Promise<void> {
  const res = await apiFetch(`/agents/${agentId}/skills/${skillId}`, {
    method: 'DELETE',
  });
  await jsonOrThrow(res);
}

// ---------------------------------------------------------------------------
// Background-capable agents (evals, schedules)
// ---------------------------------------------------------------------------

export async function listEvalCompatibleAgents(): Promise<EvalCompatibleAgent[]> {
  const res = await apiFetch('/evals/agents');
  const json = await jsonOrThrow<{ data: EvalCompatibleAgent[] }>(res);
  return json.data;
}

// ---------------------------------------------------------------------------
// Evals
// ---------------------------------------------------------------------------

export async function listAdminEvals(opts: {
  page?: number;
  page_size?: number;
  workspace_id?: string;
  is_active?: boolean;
  q?: string;
} = {}): Promise<PaginatedResult<EvalItem>> {
  const res = await rbacApiFetch(`/admin/evals${qs(opts)}`);
  const json = await jsonOrThrow<{
    data: EvalItem[];
    meta?: { total_count?: number; page?: number; page_size?: number };
    total_count?: number;
    page?: number;
    page_size?: number;
  }>(res);
  return toPaginatedResult(json);
}

export async function getEval(evalId: string): Promise<EvalDetail> {
  const res = await rbacApiFetch(`/admin/evals/${evalId}`);
  const json = await jsonOrThrow<{ data: EvalDetail }>(res);
  return json.data;
}

export async function createEval(payload: EvalCreatePayload): Promise<EvalDetail> {
  const res = await rbacApiFetch('/admin/evals', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
  const json = await jsonOrThrow<{ data: EvalDetail }>(res);
  return json.data;
}

export async function updateEval(evalId: string, payload: EvalUpdatePayload): Promise<EvalDetail> {
  const res = await rbacApiFetch(`/admin/evals/${evalId}`, {
    method: 'PUT',
    body: JSON.stringify(payload),
  });
  const json = await jsonOrThrow<{ data: EvalDetail }>(res);
  return json.data;
}

export async function deleteEval(evalId: string): Promise<void> {
  const res = await rbacApiFetch(`/admin/evals/${evalId}`, {
    method: 'DELETE',
  });
  await jsonOrThrow(res);
}

export async function listEvalRuns(
  evalId: string,
  opts: {
    page?: number;
    page_size?: number;
    status?: EvalRunStatus;
  } = {},
): Promise<PaginatedResult<EvalRunItem>> {
  const res = await rbacApiFetch(`/admin/evals/${evalId}/runs${qs(opts)}`);
  const json = await jsonOrThrow<{
    data: EvalRunItem[];
    meta?: { total_count?: number; page?: number; page_size?: number };
    total_count?: number;
    page?: number;
    page_size?: number;
  }>(res);
  return toPaginatedResult(json);
}

export async function runEval(evalId: string, workerCount: number): Promise<EvalRunItem> {
  const res = await rbacApiFetch(`/admin/evals/${evalId}/runs`, {
    method: 'POST',
    body: JSON.stringify({ worker_count: workerCount }),
  });
  const json = await jsonOrThrow<{ data: EvalRunItem }>(res);
  return json.data;
}

export async function getEvalRun(runId: string): Promise<EvalRunItem> {
  const res = await rbacApiFetch(`/admin/eval-runs/${runId}`);
  const json = await jsonOrThrow<{ data: EvalRunItem }>(res);
  return json.data;
}

export async function listEvalPromptRuns(
  runId: string,
  opts: {
    page?: number;
    page_size?: number;
    status?: EvalPromptRunStatus;
  } = {},
): Promise<PaginatedResult<EvalPromptRunItem>> {
  const res = await rbacApiFetch(`/admin/eval-runs/${runId}/prompt-runs${qs(opts)}`);
  const json = await jsonOrThrow<{
    data: EvalPromptRunItem[];
    meta?: { total_count?: number; page?: number; page_size?: number };
    total_count?: number;
    page?: number;
    page_size?: number;
  }>(res);
  return toPaginatedResult(json);
}

// ---------------------------------------------------------------------------
// User-scoped Evals
//
// These endpoints mirror the admin eval endpoints but are scoped strictly to
// the current user (created_by == current_user.user_id on the backend) so
// each user has a private set of evals that never leaks to other users.
// ---------------------------------------------------------------------------

export async function listUserEvals(opts: {
  page?: number;
  page_size?: number;
  is_active?: boolean;
  q?: string;
} = {}): Promise<PaginatedResult<EvalItem>> {
  const res = await apiFetch(`/evals${qs(opts)}`);
  const json = await jsonOrThrow<{
    data: EvalItem[];
    meta?: { total_count?: number; page?: number; page_size?: number };
    total_count?: number;
    page?: number;
    page_size?: number;
  }>(res);
  return toPaginatedResult(json);
}

export async function getUserEval(evalId: string): Promise<EvalDetail> {
  const res = await apiFetch(`/evals/${evalId}`);
  const json = await jsonOrThrow<{ data: EvalDetail }>(res);
  return json.data;
}

export async function createUserEval(payload: EvalCreatePayload): Promise<EvalDetail> {
  const res = await apiFetch('/evals', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
  const json = await jsonOrThrow<{ data: EvalDetail }>(res);
  return json.data;
}

export async function updateUserEval(
  evalId: string,
  payload: EvalUpdatePayload,
): Promise<EvalDetail> {
  const res = await apiFetch(`/evals/${evalId}`, {
    method: 'PUT',
    body: JSON.stringify(payload),
  });
  const json = await jsonOrThrow<{ data: EvalDetail }>(res);
  return json.data;
}

export async function deleteUserEval(evalId: string): Promise<void> {
  const res = await apiFetch(`/evals/${evalId}`, {
    method: 'DELETE',
  });
  await jsonOrThrow(res);
}

export async function listUserEvalRuns(
  evalId: string,
  opts: {
    page?: number;
    page_size?: number;
    status?: EvalRunStatus;
  } = {},
): Promise<PaginatedResult<EvalRunItem>> {
  const res = await apiFetch(`/evals/${evalId}/runs${qs(opts)}`);
  const json = await jsonOrThrow<{
    data: EvalRunItem[];
    meta?: { total_count?: number; page?: number; page_size?: number };
    total_count?: number;
    page?: number;
    page_size?: number;
  }>(res);
  return toPaginatedResult(json);
}

export async function runUserEval(
  evalId: string,
  workerCount: number,
): Promise<EvalRunItem> {
  const res = await apiFetch(`/evals/${evalId}/runs`, {
    method: 'POST',
    body: JSON.stringify({ worker_count: workerCount }),
  });
  const json = await jsonOrThrow<{ data: EvalRunItem }>(res);
  return json.data;
}

export async function getUserEvalRun(runId: string): Promise<EvalRunItem> {
  const res = await apiFetch(`/eval-runs/${runId}`);
  const json = await jsonOrThrow<{ data: EvalRunItem }>(res);
  return json.data;
}

export async function listUserEvalPromptRuns(
  runId: string,
  opts: {
    page?: number;
    page_size?: number;
    status?: EvalPromptRunStatus;
  } = {},
): Promise<PaginatedResult<EvalPromptRunItem>> {
  const res = await apiFetch(`/eval-runs/${runId}/prompt-runs${qs(opts)}`);
  const json = await jsonOrThrow<{
    data: EvalPromptRunItem[];
    meta?: { total_count?: number; page?: number; page_size?: number };
    total_count?: number;
    page?: number;
    page_size?: number;
  }>(res);
  return toPaginatedResult(json);
}

// ---------------------------------------------------------------------------
// Memory
// ---------------------------------------------------------------------------

export async function listMemories(
  opts: { page?: number; page_size?: number; scope_type?: string; workspace_id?: string } = {},
): Promise<PaginatedResult<MemoryItem>> {
  // Admin-console listing: admins browse every memory and may filter by
  // workspace_id / scope_type. Non-admins are auto-scoped to their own
  // user-scoped memories on the backend.
  const res = await apiFetch(`/admin/memories${qs(opts)}`);
  const json = await jsonOrThrow<{ data: MemoryItem[]; total_count: number; page: number; page_size: number }>(res);
  return json;
}

export async function listUserMemories(
  workspaceId: string,
  opts: { page?: number; page_size?: number; scope_type?: 'user' | 'workspace' } = {},
): Promise<PaginatedResult<MemoryItem>> {
  // Caller-scoped listing used by the in-chat memory sidepane. Always
  // returns the current user's own memories regardless of admin status,
  // so admins viewing the sidepane don't accidentally see (or get
  // confused by an empty filter against) the global pool.
  const res = await apiFetch(`/tools/memories/${workspaceId}${qs(opts)}`);
  const json = await jsonOrThrow<{ data: MemoryItem[]; total_count: number; page: number; page_size: number }>(res);
  return json;
}

export async function createMemory(
  workspaceId: string,
  payload: { content: string; context?: string },
): Promise<string> {
  const res = await apiFetch(`/tools/memories/${workspaceId}`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
  const json = await jsonOrThrow<{ data: string }>(res);
  return json.data;
}

export async function updateMemory(
  workspaceId: string,
  memoryId: string,
  payload: { content: string; context?: string },
): Promise<string> {
  const res = await apiFetch(`/tools/memories/${workspaceId}?memory_id=${memoryId}`, {
    method: 'PUT',
    body: JSON.stringify(payload),
  });
  const json = await jsonOrThrow<{ data: string }>(res);
  return json.data;
}

export async function deleteMemory(workspaceId: string, memoryId: string): Promise<void> {
  const res = await apiFetch(`/tools/memories/${workspaceId}/${memoryId}`, { method: 'DELETE' });
  await jsonOrThrow(res);
}

export async function deleteAllMemories(workspaceId: string): Promise<void> {
  const res = await apiFetch(`/tools/memories/${workspaceId}`, { method: 'DELETE' });
  await jsonOrThrow(res);
}

// ---------------------------------------------------------------------------
// Documents
// ---------------------------------------------------------------------------

export async function listDocuments(opts: {
  page?: number;
  page_size?: number;
  workspace_id?: string;
}): Promise<PaginatedResult<DocumentItem>> {
  const res = await apiFetch(`/documents/${qs(opts)}`);
  const json = await jsonOrThrow<{ data: DocumentItem[]; total_count: number; page: number; page_size: number }>(res);
  return json;
}

export async function getDocument(documentId: number): Promise<DocumentItem> {
  const res = await apiFetch(`/documents/${documentId}`);
  const json = await jsonOrThrow<{ data: DocumentItem }>(res);
  return json.data;
}

export async function uploadAndProcessDocument(
  workspaceId: string,
  file: File,
): Promise<DocumentItem> {
  const uploaded = await uploadFile(workspaceId, file);
  const res = await apiFetch(`/documents/?workspace_id=${workspaceId}&file_id=${uploaded.file_id}`, {
    method: 'POST',
  });
  const json = await jsonOrThrow<{ data: DocumentItem }>(res);
  return json.data;
}

export async function deleteDocument(documentId: number): Promise<void> {
  const res = await apiFetch(`/documents/${documentId}`, { method: 'DELETE' });
  await jsonOrThrow(res);
}

// ---------------------------------------------------------------------------
// File Store
// ---------------------------------------------------------------------------

export async function listFiles(
  opts: { page?: number; page_size?: number; workspace_id?: string } = {},
): Promise<PaginatedResult<FileItem>> {
  const res = await apiFetch(`/file-stores${qs(opts)}`);
  const json = await jsonOrThrow<{ data: FileItem[]; total_count: number; page: number; page_size: number }>(res);
  return json;
}

export async function getFile(fileId: number): Promise<FileItem> {
  const res = await apiFetch(`/file-stores/${fileId}`);
  const json = await jsonOrThrow<{ data: FileItem }>(res);
  return json.data;
}

export async function uploadFile(workspaceId: string, file: File): Promise<FileItem> {
  const formData = new FormData();
  formData.append('file', file);

  const url = apiUrl(`/file-stores/upload/?workspace_id=${workspaceId}`);
  const res = await fetchWithBackendRecovery(url, {
    method: 'POST',
    body: formData,
    credentials: 'include',
  });
  const json = await jsonOrThrow<{ data: FileItem }>(res);
  return json.data;
}

export async function deleteFile(fileId: number): Promise<void> {
  const res = await apiFetch(`/file-stores/${fileId}`, { method: 'DELETE' });
  await jsonOrThrow(res);
}

// ---------------------------------------------------------------------------
// RBAC matrix & admin users
// ---------------------------------------------------------------------------

export async function fetchMeRbac(options: {
  includeWorkspaceHeader?: boolean;
} = {}): Promise<{
  permissions: string[];
  role: string | null;
  workspace_id: string;
}> {
  const { includeWorkspaceHeader = true } = options;
  const res = await apiFetch('/me/rbac', {
    headers: includeWorkspaceHeader ? withRbacHeaders() : undefined,
  });
  const json = await jsonOrThrow<{
    data: { permissions: string[]; role: string | null; workspace_id: string };
  }>(res);
  return json.data;
}

export async function getAdminUser(userId: string): Promise<AdminUserDetail> {
  const res = await rbacApiFetch(`/admin/users/${userId}`);
  const json = await jsonOrThrow<{ data: AdminUserDetail }>(res);
  return json.data;
}

export interface AdminUserMembership {
  workspace_id: string;
  workspace_name?: string | null;
  role: string;
  is_default: boolean;
}

export interface AdminUserListRow {
  user_id: string;
  email: string;
  name?: string | null;
  is_active: boolean;
  memberships: AdminUserMembership[];
  token_usage: {
    token_limit: number;
    input_tokens_used: number;
    output_tokens_used: number;
    total_tokens_used: number;
    remaining_tokens: number;
  };
}

export interface AdminUserDetail extends AdminUserListRow {
  email_verified: boolean;
}

export interface AdminWorkspacePickerRow {
  workspace_id: string;
  workspace_name: string;
  is_active: boolean;
}

export async function listAdminUsers(opts: {
  page?: number;
  page_size?: number;
  q?: string;
  workspace_id?: string;
  role?: string;
}): Promise<PaginatedResult<AdminUserListRow>> {
  const res = await rbacApiFetch(`/admin/users${qs(opts)}`);
  const json = await jsonOrThrow<{
    data: AdminUserListRow[];
    meta?: { total_count?: number; page?: number; page_size?: number };
    total_count?: number;
    page?: number;
    page_size?: number;
  }>(res);
  return {
    data: json.data,
    total_count: json.meta?.total_count ?? json.total_count ?? json.data.length,
    page: json.meta?.page ?? json.page ?? 1,
    page_size: json.meta?.page_size ?? json.page_size ?? json.data.length,
  };
}

export async function listAdminWorkspacesPicker(opts: {
  page?: number;
  page_size?: number;
  q?: string;
}): Promise<PaginatedResult<AdminWorkspacePickerRow>> {
  const res = await rbacApiFetch(`/admin/workspaces${qs(opts)}`);
  const json = await jsonOrThrow<{
    data: AdminWorkspacePickerRow[];
    meta?: { total_count?: number; page?: number; page_size?: number };
    total_count?: number;
    page?: number;
    page_size?: number;
  }>(res);
  return {
    data: json.data,
    total_count: json.meta?.total_count ?? json.total_count ?? json.data.length,
    page: json.meta?.page ?? json.page ?? 1,
    page_size: json.meta?.page_size ?? json.page_size ?? json.data.length,
  };
}

export async function patchAdminUser(
  userId: string,
  body: { name?: string; is_active?: boolean },
): Promise<AdminUserDetail> {
  const res = await rbacApiFetch(`/admin/users/${userId}`, {
    method: 'PATCH',
    body: JSON.stringify(body),
  });
  const json = await jsonOrThrow<{ data: AdminUserDetail }>(res);
  return json.data;
}

export async function addUserWorkspace(
  userId: string,
  body: { workspace_id: string; role: string; is_default?: boolean },
): Promise<AdminUserDetail> {
  const res = await rbacApiFetch(`/admin/users/${userId}/workspaces`, {
    method: 'POST',
    body: JSON.stringify(body),
  });
  const json = await jsonOrThrow<{ data: AdminUserDetail }>(res);
  return json.data;
}

export async function patchUserWorkspace(
  userId: string,
  workspaceId: string,
  body: { role?: string; is_default?: boolean },
): Promise<AdminUserDetail> {
  const res = await rbacApiFetch(`/admin/users/${userId}/workspaces/${workspaceId}`, {
    method: 'PATCH',
    body: JSON.stringify(body),
  });
  const json = await jsonOrThrow<{ data: AdminUserDetail }>(res);
  return json.data;
}

export async function removeUserWorkspace(userId: string, workspaceId: string): Promise<AdminUserDetail> {
  const res = await rbacApiFetch(`/admin/users/${userId}/workspaces/${workspaceId}`, {
    method: 'DELETE',
  });
  const json = await jsonOrThrow<{ data: AdminUserDetail }>(res);
  return json.data;
}
