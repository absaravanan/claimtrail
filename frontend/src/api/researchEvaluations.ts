import { apiFetch, withRbacHeaders } from './client';

export interface ResearchCutoffMetrics {
  macro_recall?: number; pooled_recall?: number; hits?: number; positive_count?: number;
  negative_hits?: number; negative_count?: number; known_negative_exposure?: number; returned?: number;
}
export interface ResearchEvaluationSummary {
  id: string; name: string; model?: string; updated_at?: string | number; evaluation_id?: string; run_ids?: Record<string, string>; judge_id?: string; status?: string; patents?: number; missing_outputs?: number;
  metrics?: Record<string, ResearchCutoffMetrics>; reviewed_metrics?: Record<string, ResearchCutoffMetrics> | null;
  review_policy?: string; pending_identity_reviews?: number; evidence_review?: unknown;
  report_url?: string; reviewed_report_url?: string; judge_report_url?: string | null;
  judge?: { status?: string; model?: string; identity_recall?: Record<string, number | ResearchCutoffMetrics>; supported_mapping_rate?: number; notes?: unknown } | null;
}
export async function listResearchEvaluationSummaries(signal?: AbortSignal): Promise<ResearchEvaluationSummary[]> {
  const response = await apiFetch('/research/evaluation-summaries', { signal, headers: withRbacHeaders() });
  if (!response.ok) throw new Error(`Could not load research metrics (${response.status}).`);
  const payload = await response.json();
  return Array.isArray(payload.data) ? payload.data : [];
}
