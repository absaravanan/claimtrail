import { apiFetch, withRbacHeaders } from './client';

export interface ResearchMapping {
  claim_id: string;
  limitation_id: string;
  source_id: string;
  excerpt: string;
  support: string;
  explanation: string;
  semantic_review?: string;
}
export interface ResearchCandidate {
  candidate_id: string;
  company: string;
  product: string;
  rationale: string;
  gaps: string[];
  mappings: ResearchMapping[];
  reference_reason?: string;
  relationship?: string;
  role?: string;
}
export interface ResearchSource {
  url: string;
  title?: string;
  provider?: string;
  captured_at?: number | string;
  sha256?: string;
}
export interface ResearchResult {
  patent: string;
  status: string;
  summary: string;
  run_id: string;
  revision?: string;
  candidates: ResearchCandidate[];
  comparison_references?: ResearchCandidate[];
  claims?: { claims: Array<{ claim_id: string; text: string; source_id: string; limitations: Array<{ limitation_id: string; text: string }> }> };
  sources: Record<string, ResearchSource>;
  validation_issues?: string[];
}
export interface PatentEvaluation {
  status: 'queued' | 'running' | 'completed' | 'failed' | 'not_applicable';
  evaluation_id?: string;
  judge_id?: string;
  report_url?: string;
  judge_report_url?: string;
  error?: string;
  reason?: string;
  metrics?: {
    identity_recall?: Record<string, number | { macro_recall?: number } | null>;
    identity_recall_at_k?: Record<string, number | null>;
    supported_mapping_rate?: number | null;
    mapping_count?: number;
    notes?: string;
  };
}

export interface PatentRun {
  run_id: string;
  request_id?: string;
  conversation_id?: string;
  patent?: string;
  status: string;
  result?: ResearchResult | null;
  evaluation?: PatentEvaluation | null;
  error?: string | null;
  revision?: string;
  started_at?: string | number;
  created_at?: string | number;
  product_count?: number;
  candidate_count?: number;
  activity?: Array<{ event?: string; actor?: string; time?: string | number; tool?: string; path?: string; message?: string }>;
}

async function readResponse<T>(response: Response): Promise<T> {
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : data.message || 'Research request failed');
  return data.data ?? data;
}
export async function startPatentResearch(patent: string): Promise<PatentRun> {
  return readResponse(await apiFetch('/patent-research/runs', {
    method: 'POST', headers: withRbacHeaders({ 'Content-Type': 'application/json' }), body: JSON.stringify({ patent }),
  }));
}
export async function getPatentRun(runId: string, signal?: AbortSignal): Promise<PatentRun> {
  return readResponse(await apiFetch(`/patent-research/runs/${encodeURIComponent(runId)}`, { signal, headers: withRbacHeaders() }));
}
export async function startPatentEvaluation(runId: string): Promise<PatentEvaluation> {
  return readResponse(await apiFetch(`/patent-research/runs/${encodeURIComponent(runId)}/evaluation`, {
    method: 'POST', headers: withRbacHeaders(),
  }));
}
export interface PatentRunPage {
  data: PatentRun[];
  total_count: number;
  page: number;
  page_size: number;
}
export async function listPatentRuns(page = 1, pageSize = 5, signal?: AbortSignal): Promise<PatentRunPage> {
  const response = await apiFetch(`/patent-research/runs?page=${page}&page_size=${pageSize}`, { signal, headers: withRbacHeaders() });
  const payload = await response.json();
  if (!response.ok) throw new Error(typeof payload.detail === 'string' ? payload.detail : 'Could not load previous investigations.');
  return Array.isArray(payload.data) ? payload : payload.data;
}
export async function downloadResearchExport(runId: string, name: 'products.csv' | 'evidence.csv'): Promise<void> {
  const response = await apiFetch(`/patent-research/runs/${encodeURIComponent(runId)}/exports/${name}`, { headers: withRbacHeaders() });
  if (!response.ok) throw new Error('The export is not available yet.');
  downloadBlob(await response.blob(), `${runId}-${name}`);
}
export function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url; anchor.download = filename; anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
