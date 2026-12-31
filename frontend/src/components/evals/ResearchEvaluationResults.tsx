import { Link } from 'react-router-dom';
import { JudgeDecisions } from './JudgeDecisions';
import { useEffect, useState } from 'react';
import { ExternalLink, Loader2, RefreshCcw } from 'lucide-react';
import { listResearchEvaluationSummaries, type ResearchEvaluationSummary } from '../../api/researchEvaluations';

const percent = (value: unknown) => typeof value === 'number' && Number.isFinite(value) ? `${(value * 100).toFixed(1)}%` : '—';
const text = (value: unknown) => value == null ? '' : typeof value === 'string' ? value : JSON.stringify(value, null, 2);
const timestamp = (value: string | number | undefined) => {
  if (value == null) return 0;
  const numeric = typeof value === 'number' ? value : /^\d+(\.\d+)?$/.test(value) ? Number(value) : NaN;
  const milliseconds = Number.isFinite(numeric) ? numeric < 1e12 ? numeric * 1000 : numeric : Date.parse(String(value));
  return Number.isFinite(milliseconds) ? milliseconds : 0;
};
const statusLabel = (value?: string) => ({ completed: 'Completed', running: 'Running', queued: 'Queued', failed: 'Failed', partial: 'Partial', pending: 'Pending' }[value || ''] || value?.replaceAll('_', ' ') || 'Not run / pending');
const button = 'inline-flex items-center gap-2 rounded-lg border border-[var(--alias-border-subtle)] px-3 py-2 text-sm hover:bg-[var(--alias-surface-subtle)]';

export function ResearchEvaluationResults({ onPlatform }: { onPlatform: () => void }) {
  const [items, setItems] = useState<ResearchEvaluationSummary[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    let disposed = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const controller = new AbortController();
    const poll = async () => {
      try {
        const data = await listResearchEvaluationSummaries(controller.signal);
        if (!disposed) { setItems([...data].sort((a, b) => timestamp(b.updated_at) - timestamp(a.updated_at) || a.id.localeCompare(b.id))); setError(null); }
      } catch (err) {
        if (!disposed) setError(err instanceof Error ? err.message : 'Could not load research metrics.');
      } finally {
        if (!disposed) { setLoading(false); timer = setTimeout(poll, 5000); }
      }
    };
    setLoading(true);
    void poll();
    return () => { disposed = true; controller.abort(); if (timer) clearTimeout(timer); };
  }, [refresh]);
  return <section className="h-full min-h-0 overflow-y-auto themed-scrollbar bg-[var(--alias-surface-canvas)] p-5 text-[var(--alias-text---icons-primary)]">
    <header className="mb-5 flex flex-wrap items-start justify-between gap-3">
      <div><h1 className="text-lg font-semibold">Research evaluation results</h1><p className="mt-1 max-w-3xl text-sm text-[var(--alias-text---icons-secondary)]">Saved patent benchmarks against ground truth. These file-based benchmark reports are separate from platform prompt runs. Newest first. Updates every 5 seconds.</p></div>
      <div className="flex gap-2"><button className={button} disabled={loading} aria-busy={loading} onClick={() => setRefresh(value => value + 1)}><RefreshCcw size={15} className={loading ? 'animate-spin' : ''} />Refresh</button><button className={button} onClick={onPlatform}>Platform evals</button></div>
    </header>
    {error && <p role="alert" className="mb-4 rounded-lg border border-red-300 p-3 text-sm text-red-600">{error} Use Refresh to retry.</p>}
    {loading && !items.length && <p className="flex gap-2 text-sm"><Loader2 size={16} className="animate-spin" />Loading benchmark metrics…</p>}
    {!loading && !error && !items.length && <p className="text-sm">No saved research benchmark reports yet.</p>}
    <div className="space-y-5">{items.map(item => <article key={item.id} className="rounded-xl border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] p-4">
      <h2 className="font-semibold">{item.name || item.id}</h2>
      <p className="mt-1 break-words text-xs text-[var(--alias-text---icons-secondary)]">{item.model || 'Model not recorded'}{item.updated_at ? ` · Updated ${new Date(timestamp(item.updated_at)).toLocaleString()}` : ''}</p>
      <div className="mt-2 space-y-1 break-all text-xs">
        <p>Evaluation ID: <span className="font-mono">{item.evaluation_id || item.id}</span>{item.status ? ` · ${statusLabel(item.status)}` : ''}</p>
        {Object.entries(item.run_ids || {}).sort(([a], [b]) => a.localeCompare(b)).map(([patent, id]) => <p key={patent}>{patent} · Run ID: <Link className="font-mono text-blue-600 underline" to={`/patents/${encodeURIComponent(id)}`}>{id}</Link></p>)}
        <p>Judge ID: <span className="font-mono">{item.judge_id || (item.judge ? `${item.id}/judge` : 'Not assigned')}</span></p>
      </div>
      <p className="mt-3 text-sm">Patents: <strong>{item.patents ?? '—'}</strong> · Missing outputs / failed research: <strong>{item.missing_outputs ?? '—'}</strong> · Identity pairs flagged by name baseline: <strong>{item.pending_identity_reviews ?? '—'}</strong></p>
      <p className="mt-1 text-xs text-[var(--alias-text---icons-secondary)]">Baseline flags are saved name mismatches, not unfinished judge tasks. Judge completion is shown separately below; a completed review can still leave exact product identity uncertain.</p>
      <div className="mt-3 overflow-x-auto"><table className="w-full text-left text-sm"><thead><tr className="border-b border-[var(--alias-border-subtle)]">{['Cutoff', 'Normalized-name recall', 'Frozen-alias recall', 'Name hits / GT positives', 'Known-negative hits / negatives', 'Known-negative exposure', 'Products returned'].map(label => <th key={label} className="p-2 font-medium">{label}</th>)}</tr></thead><tbody>{['1', '5', '10'].map(k => {
        const strict = item.metrics?.[k]; const reviewed = item.reviewed_metrics?.[k];
        return <tr key={k} className="border-b border-[var(--alias-border-subtle)]"><td className="p-2">@{k}</td><td className="p-2">{percent(strict?.macro_recall)}</td><td className="p-2">{percent(reviewed?.macro_recall)}</td><td className="p-2">{strict?.hits ?? '—'} / {strict?.positive_count ?? '—'}</td><td className="p-2">{strict?.negative_hits ?? '—'} / {strict?.negative_count ?? '—'}</td><td className="p-2">{percent(strict?.known_negative_exposure)}</td><td className="p-2">{strict?.returned ?? '—'}</td></tr>;
      })}</tbody></table></div>
      <p className="mt-2 text-xs text-[var(--alias-text---icons-secondary)]">Normalized-name recall requires matching company and product names after normalization. Frozen-alias recall also accepts previously approved identity mappings; it does not include the judge below. Recall is macro-averaged across patents. Known-negative exposure is not precision; unlabeled products are not assumed false positives.</p>
      {item.review_policy && <p className="mt-2 text-xs">Review policy: {item.review_policy}</p>}
      <div className="mt-4 rounded-lg bg-[var(--alias-surface-subtle)] p-3 text-sm"><h3 className="font-medium">Evaluation judge · {statusLabel(item.judge?.status)}</h3>{item.judge?.model && <p className="mt-1 text-xs">{item.judge.model}</p>}<p className="mt-2">Judge identity recall: {['1', '5', '10'].map(k => { const value = item.judge?.identity_recall?.[k]; return `@${k} ${percent(typeof value === 'object' ? value?.macro_recall : value)}`; }).join(' · ')} · Supported mapping rate: {percent(item.judge?.supported_mapping_rate)}</p>{item.judge?.notes != null && <pre className="mt-2 whitespace-pre-wrap break-words text-xs">{text(item.judge.notes)}</pre>}</div>
      {item.judge_report_url && <JudgeDecisions url={item.judge_report_url} />}
      {item.evidence_review != null && <details className="mt-3 text-sm"><summary className="cursor-pointer">Evidence review details</summary><pre className="mt-2 whitespace-pre-wrap break-words text-xs">{text(item.evidence_review)}</pre></details>}
      <div className="mt-3 flex flex-wrap gap-3 text-sm">{[[item.report_url, 'Per-patent strict report'], [item.reviewed_report_url, 'Per-patent reviewed report'], [item.judge_report_url, 'Judge report']].map(([url, label]) => url ? <a key={label} href={url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-blue-600 underline">{label}<ExternalLink size={13} /></a> : null)}</div>
    </article>)}</div>
  </section>;
}
