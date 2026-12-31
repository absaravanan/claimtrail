import { Loader2 } from 'lucide-react';
import type { PatentEvaluation } from '../../api/patentResearch';
import { JudgeDecisions } from '../evals/JudgeDecisions';

const percent = (value: unknown) => typeof value === 'number' && Number.isFinite(value) ? `${(value * 100).toFixed(1)}%` : 'Not applicable';
const labels = { queued: 'Queued', running: 'Evaluating automatically', completed: 'Completed', failed: 'Evaluation failed', not_applicable: 'Evaluation not applicable' };

export function PatentEvaluationStatus({ evaluation }: { evaluation: PatentEvaluation }) {
  const active = evaluation.status === 'queued' || evaluation.status === 'running';
  const metrics = evaluation.metrics;
  return <section aria-live="polite" className="rounded-xl border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] p-5">
    <h2 className="flex items-center gap-2 font-semibold">{active && <Loader2 size={17} className="animate-spin text-blue-600" />}Evaluation judge · {labels[evaluation.status] || evaluation.status}</h2>
    {active && <p className="mt-2 text-sm">Once started, scoring and judge review run automatically. Decisions and scores will appear here as they finish.</p>}
    {evaluation.status === 'completed' && <p className="mt-2 text-sm">The judge finished reviewing this publication. Uncertain evidence is a recorded outcome, not an unfinished review.</p>}
    {evaluation.status === 'not_applicable' && <p className="mt-2 text-sm">{evaluation.reason || evaluation.error || 'This patent has no ground-truth record in the evaluation dataset, so ground-truth recall cannot be calculated.'}</p>}
    {evaluation.status === 'failed' && <p role="alert" className="mt-2 text-sm text-red-700 dark:text-red-300">{evaluation.error || 'The automatic evaluation could not finish within its allowed attempts.'} The research report remains available; no successful judge score is claimed.</p>}
    <div className="mt-3 space-y-1 break-all text-xs text-[var(--alias-text---icons-secondary)]">
      {evaluation.evaluation_id && <p>Evaluation ID: <span className="font-mono">{evaluation.evaluation_id}</span></p>}
      {evaluation.judge_id && <p>Judge ID: <span className="font-mono">{evaluation.judge_id}</span></p>}
    </div>
    {evaluation.status === 'completed' && metrics && <>
      <div className="mt-3 overflow-x-auto"><table className="w-full text-left text-sm"><thead><tr className="border-b border-[var(--alias-border-subtle)]"><th className="p-2">Cutoff</th><th className="p-2">Judge identity recall</th></tr></thead><tbody>{['1', '5', '10'].map(k => {
        const value = metrics.identity_recall?.[k] ?? metrics.identity_recall_at_k?.[k];
        return <tr key={k} className="border-b border-[var(--alias-border-subtle)]"><td className="p-2">@{k}</td><td className="p-2">{percent(typeof value === 'object' && value !== null ? value.macro_recall : value)}</td></tr>;
      })}</tbody></table></div>
      <p className="mt-3 text-sm">Supported mapping rate: <strong>{percent(metrics.supported_mapping_rate)}</strong>{metrics.mapping_count != null ? ` across ${metrics.mapping_count} mapping groups` : ''}.</p>
      {metrics.notes && <p className="mt-2 whitespace-pre-wrap text-sm">{metrics.notes}</p>}
      <p className="mt-2 text-xs text-[var(--alias-text---icons-secondary)]">Automated identity and evidence assessments are separate from exact-name matching. A family match does not establish exact variant identity or legal infringement.</p>
    </>}
    {evaluation.judge_report_url && <JudgeDecisions url={evaluation.judge_report_url} />}
    {evaluation.report_url && <a className="mt-3 inline-block text-sm text-blue-600 underline" href={evaluation.report_url} target="_blank" rel="noreferrer">Open saved evaluation report</a>}
  </section>;
}
